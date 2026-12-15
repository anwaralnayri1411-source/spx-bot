"""H-V93: إدارة صفقات V9 بمستويات الخريطة (مضاعفات 25 نقطة كبديل تاريخي). الشروط في CLAUDE.md (15/12/2026).

الاستعمال: python v9_levels.py <مجلد الإخراج>
"""
import math
import os
import sys
from datetime import timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import v9_trail as vt  # noqa: E402
from v9_trail import orv  # noqa: E402

ARMS = ["V92", "LV", "LVTP"]
STEP, MIN_GAP, TOUCH, BREAK = 25.0, 5.0, 1.0, 2.0
CAP = 3
RULE, MODEL = "A", "c10"


def spx_series(B):
    """SPX بالدقيقة من التكافؤ: لكل دقيقة السترايك ذو أصغر |C − P|."""
    calls, puts = {}, {}
    for s, b in B.items():
        K = int(s[11:]) / 1000
        (calls if s[10] == "C" else puts)[K] = b["c"]
    ks = sorted(set(calls) & set(puts))
    if not ks:
        return pd.Series(dtype=float)
    C = pd.DataFrame({k: calls[k] for k in ks})
    P = pd.DataFrame({k: puts[k] for k in ks}).reindex(C.index)
    D = (C - P).dropna(how="all")
    if not len(D):
        return pd.Series(dtype=float)
    idx = D.abs().idxmin(axis=1)
    vals = [k + D.at[t, k] for t, k in idx.items()]
    return pd.Series(vals, index=idx.index).sort_index()


def first_level(S, k):
    L = (math.floor(S / STEP) + 1) * STEP if k > 0 else (math.ceil(S / STEP) - 1) * STEP
    if abs(L - S) < MIN_GAP:
        L += k * STEP
    return L


def play(b, t0, E, side, spx, arm):
    """(دولار، السبب، وقت الخروج) للذراع."""
    fn, stop, g, hi, last, lt, pf = vt.RULES[RULE], 0.4, 0.0, 1.0, None, t0, vt.PRICES[MODEL]
    k = 1 if side == "CALL" else -1
    S0 = spx.get(t0) if t0 in spx.index else (spx[spx.index <= t0].iloc[-1] if (spx.index <= t0).any() else None)
    lv = first_level(S0, k) if (S0 is not None and arm != "V92") else None
    floor, touched = None, False
    for ts, r in b[b.index > t0].iterrows():
        bid = float(pf(r))
        last, lt = bid, ts
        if ts.time() >= vt.END:
            return (bid - E) * 100, "وقت", ts
        if bid <= E * stop:
            return (bid - E) * 100, "وقف" if stop <= 0.4 else "وقف مرفوع", ts
        if arm in ("V92", "LVTP") and bid >= 2 * E:
            return (bid - E) * 100, "هدف", ts
        g, hi = max(g, bid / E - 1), max(hi, bid / E)
        stop = max(stop, fn(g, hi))
        if lv is None or ts not in spx.index:
            continue
        S = float(spx[ts])
        if k * (S - lv) >= -TOUCH:
            touched = True
        if ts.minute % 5 == 0:                    # إغلاق شمعة 5د
            if floor is not None and k * (S - floor) < 0:
                return (bid - E) * 100, "عودة خلف المستوى", ts
            if touched:
                if k * (S - lv) >= BREAK:
                    floor, lv, touched = lv, lv + k * STEP, False
                else:
                    return (bid - E) * 100, "رفض عند المستوى", ts
    return ((last if last is not None else E - 2 * vt.SLIP) - E) * 100, "نهاية البيانات", lt


def sim(g, B, d, spx, arm):
    """دخولات V9.2 (سقف 3 لكل جهة، توقف بعد أول خسارة، جهة واحدة) بخروج الذراع."""
    out, cnt, last = [], {"CALL": 0, "PUT": 0}, {"CALL": None, "PUT": None}
    for t, kk in vt.entries(g):
        side = "CALL" if kk > 0 else "PUT"
        m = t.replace(second=0, microsecond=0)
        if any(x["usd"] < 0 and x["xt"] <= m for x in out):
            break
        if any(x["side"] != side and x["xt"] > m for x in out):
            continue
        if cnt[side] >= CAP:
            continue
        S = vt.spot_at(B, d, m)
        pk = vt.pick(B, d, m, side, S) if S else None
        if not pk:
            continue
        usd, why, xt = play(B[pk[0]], m, pk[1], side, spx, arm)
        cnt[side] += 1
        out.append({"t": m, "side": side, "E": pk[1], "usd": usd, "why": why, "xt": xt})
    return out


def run(log=print):
    df = orv.features(orv.load())
    days = [(d, g) for d, g in orv.rth_days(df) if vt.H_START <= d <= vt.H_END]
    rows, trades = [], []
    for n_, (d, g) in enumerate(days):
        g = orv.day_frame(g)
        if not vt.entries(g):
            continue
        try:
            B = vt.day_bars(d, float(g["o"].iloc[0]) * vt.RATIO)
        except Exception as e:  # noqa: BLE001
            log(f"{d}: تعذر جلب العقود {e}")
            continue
        spx = spx_series(B)
        arms = {a: sim(g, B, d, spx, a) for a in ARMS}
        if not any(arms.values()):
            continue
        typ = "اتجاه" if abs(g["c"].iloc[-1] - g["o"].iloc[0]) >= 0.5 * (g["h"].max() - g["l"].min()) else "تذبذب"
        row = {"day": d, "type": typ}
        for a, xs in arms.items():
            row[a], row["n_" + a] = sum(x["usd"] for x in xs), len(xs)
            trades += [{"day": d, "arm": a, "type": typ, "t": x["t"].strftime("%H:%M"), "side": x["side"], "E": x["E"],
                        "usd": x["usd"], "why": x["why"]} for x in xs]
        rows.append(row)
        if n_ % 50 == 0:
            log(f"{d} | أيام {n_ + 1}/{len(days)} | أيام بصفقات {len(rows)}", flush=True)
    return pd.DataFrame(rows), pd.DataFrame(trades)


def block(D, title, L):
    L += [f"### {title} ({len(D)} يوماً بصفقات)", "",
          "| الذراع | صافي | أسوأ يوم | فرق عن V92 | فاصل 90% للفرق | تذبذب: فرق | اتجاه: فرق | صفقات |", "|---|---|---|---|---|---|---|---|"]
    for a in ARMS:
        diff = D[a] - D["V92"]
        lo, hi = vt.boot(diff) if a != "V92" else (0, 0)
        L.append(f"| {a} | {vt.money(D[a].sum())} | {vt.money(D[a].min())} | {vt.money(diff.sum())} | {vt.money(lo)} … {vt.money(hi)} | "
                 f"{vt.money(diff[D.type == 'تذبذب'].sum())} | {vt.money(diff[D.type == 'اتجاه'].sum())} | {int(D['n_' + a].sum())} |")
    L.append("")


def main(out):
    os.makedirs(out, exist_ok=True)
    D, T = run()
    D.to_csv(os.path.join(out, "v9_levels_days.csv"), index=False)
    T.to_csv(os.path.join(out, "v9_levels_trades.csv"), index=False)
    disc, conf = D[D.day < vt.SPLIT], D[D.day >= vt.SPLIT]
    L = ["# إدارة صفقات V9 بمستويات الخريطة (H-V93)", "",
         "الشروط في CLAUDE.md (15/12/2026). المستويات: مضاعفات 25 نقطة SPX (بديل تاريخي لخريطة الجاما). دخول V9.2، خروج V9.1 صيغة أ، c10.", ""]
    block(disc, f"الاكتشاف {vt.H_START} → {vt.SPLIT - timedelta(days=1)}", L)
    block(conf, f"التأكيد {vt.SPLIT} → {D.day.max()}", L)
    L += ["## الحكم", ""]
    for a in ARMS[1:]:
        dd, cd = (disc[a] - disc["V92"]).sum(), conf[a] - conf["V92"]
        lo, hi = vt.boot(cd)
        ok = dd > 0 and cd.sum() > 0 and lo > 0
        L.append(f"- {a}: الاكتشاف {vt.money(dd)}، التأكيد {vt.money(cd.sum())} (فاصل 90% {vt.money(lo)} … {vt.money(hi)}) → **{'نجحت' if ok else 'لم تنجح'}**")
    L += ["", "## أسباب الخروج", "", "| الذراع | السبب | صفقات | متوسط $ |", "|---|---|---|---|"]
    for (a, w), x in T.groupby(["arm", "why"]):
        L.append(f"| {a} | {w} | {len(x)} | {x.usd.mean():+.1f} |")
    L += ["", "تحفظات: المستويات بديل (مضاعفات 25) لا الجاما الحقيقية؛ SPX من التكافؤ؛ إشارات المحاكي من SPY؛ نوع اليوم بعد الإغلاق."]
    open(os.path.join(out, "v9_levels_results.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1])
