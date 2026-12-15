"""H-BASE: أرضية/سقف يُختبر 3 مرات ثم ارتداد. الشروط في CLAUDE.md (15/12/2026).

المستوى 1: السعر (SPY 5د، 2019→2026) بالـR مقابل دخول عشوائي. المستوى 2: عقود SPXW (2024-02→2026-12) بقواعد V9.1.
الاستعمال: python base_test.py <مجلد الإخراج>
"""
import os
import sys
from datetime import date, time as dtime, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import openrev_study as orv  # noqa: E402

WIN, BAND, MIN_TOUCH = 12, 0.0006, 3
MAX_RISK, BUF, CLOSE_UP, TGT_R = 0.0015, 0.0002, 0.0002, 2.0
T_FROM, T_TO = dtime(9, 45), dtime(15, 0)
P1_SPLIT = date(2024, 1, 1)
N_RAND = 20


def outcome(H, L, C, j, side, E, stop, tgt):
    """من الشمعة j+1 حتى نهاية اليوم: (R، السبب). الوقف أولاً داخل الشمعة (محافظ)."""
    risk = abs(E - stop)
    k = 1 if side == "CALL" else -1
    for x in range(j + 1, len(C)):
        if (side == "CALL" and L[x] <= stop) or (side == "PUT" and H[x] >= stop):
            return -1.0, "وقف"
        if (side == "CALL" and H[x] >= tgt) or (side == "PUT" and L[x] <= tgt):
            return TGT_R, "هدف"
    return k * (C[-1] - E) / risk, "إغلاق"


def signals(g):
    """إشارات E1 وE2 لليوم: قائمة قواميس."""
    H, L, C = g["h"].values, g["l"].values, g["c"].values
    tm = [(t + timedelta(minutes=5)).time() for t in g.index]
    out, used = [], set()
    for i in range(WIN, len(g)):
        if not (T_FROM <= tm[i] <= T_TO):
            continue
        for side in ("CALL", "PUT"):
            k = 1 if side == "CALL" else -1
            lo, hi = i - WIN, i          # نافذة القاعدة قبل الشمعة i
            for arm in ("E1", "E2"):
                if arm == "E2":
                    lo, hi = i - WIN + 1, i + 1
                seg_l, seg_h = L[lo:hi], H[lo:hi]
                lvl = seg_l.min() if side == "CALL" else seg_h.max()
                band = BAND * lvl
                touch = np.where(np.abs((seg_l if side == "CALL" else seg_h) - lvl) <= band)[0]
                if len(touch) < MIN_TOUCH:
                    continue
                key = (arm, side, round(lvl, 2))
                if key in used:
                    continue
                stop = lvl - BUF * lvl if side == "CALL" else lvl + BUF * lvl
                E = C[i]
                if arm == "E1":
                    top = seg_h[touch[0]:].max() if side == "CALL" else seg_l[touch[0]:].min()
                    if k * (E - top) <= 0 or k * (E - lvl) > MAX_RISK * lvl:
                        continue
                else:
                    if touch[-1] != hi - lo - 1 or k * (E - lvl) < CLOSE_UP * lvl:
                        continue
                    if k * (E - lvl) > MAX_RISK * lvl:
                        continue
                used.add(key)
                risk = abs(E - stop)
                R, why = outcome(H, L, C, i, side, E, stop, E + k * TGT_R * risk)
                out.append({"i": i, "t": g.index[i] + timedelta(minutes=5), "arm": arm, "side": side, "lvl": lvl,
                            "E": E, "risk_pct": risk / E, "R": R, "why": why, "touches": len(touch)})
    return out


def random_base(g, side, risk_pct, rng):
    """N_RAND دخولات عشوائية في نافذة الوقت بالمسافة نفسها."""
    H, L, C = g["h"].values, g["l"].values, g["c"].values
    tm = [(t + timedelta(minutes=5)).time() for t in g.index]
    ok = [i for i in range(WIN, len(g)) if T_FROM <= tm[i] <= T_TO]
    k = 1 if side == "CALL" else -1
    res = []
    for i in rng.choice(ok, size=min(N_RAND, len(ok)), replace=False):
        E = C[i]
        risk = risk_pct * E
        res.append(outcome(H, L, C, i, side, E, E - k * risk, E + k * TGT_R * risk)[0])
    return res


def level1(df, log=print):
    rng = np.random.default_rng(11)
    rows, rnd = [], []
    days = list(orv.rth_days(df))
    for n_, (d, g) in enumerate(days):
        for s in signals(g):
            s["day"] = d
            rows.append(s)
            rnd += [{"day": d, "arm": s["arm"], "side": s["side"], "R": r} for r in random_base(g, s["side"], s["risk_pct"], rng)]
        if n_ % 300 == 0:
            log(f"المستوى 1: {d} | {n_ + 1}/{len(days)} | إشارات {len(rows)}", flush=True)
    return pd.DataFrame(rows), pd.DataFrame(rnd)


def level2(S1, log=print):
    import v9_chop as vc
    import v9_trail as vt
    df = orv.load()
    first = df.groupby(df.index.date)["o"].first()
    out = []
    sig = S1[(S1.day >= vt.H_START) & (S1.day <= vt.H_END)]
    for n_, (d, g) in enumerate(sig.groupby("day")):
        try:
            B = vt.day_bars(d, float(first[d]) * vt.RATIO)
        except Exception as e:  # noqa: BLE001
            log(f"{d}: تعذر جلب العقود {e}")
            continue
        busy = []
        for r in g.sort_values("t").itertuples():
            m = r.t.to_pydatetime().replace(second=0, microsecond=0)
            if any(s != r.side and xt > m for s, xt in busy):       # القيد الشرعي
                continue
            tr = vc.trade(B, d, m, r.side)
            if tr is None:
                continue
            busy.append((r.side, tr["xt"]))
            out.append({"day": d, "arm": r.arm, "side": r.side, "t": m.strftime("%H:%M"), "E": tr["E"], "usd": tr["usd"], "why": tr["why"]})
        if n_ % 50 == 0:
            log(f"المستوى 2: {d} | صفقات {len(out)}", flush=True)
    return pd.DataFrame(out)


def pct(x):
    return f"{x:.0%}"


def main(out):
    import v9_trail as vt
    os.makedirs(out, exist_ok=True)
    df = orv.load()
    S1, RND = level1(df)
    S1.to_csv(os.path.join(out, "base_signals.csv"), index=False)
    L = ["# الأرضية/السقف المختبر 3 مرات ثم ارتداد (H-BASE)", "", "الشروط في CLAUDE.md (15/12/2026). R = مسافة الوقف؛ الهدف 2R.", "",
         "## المستوى 1: السعر (SPY 5د)", "",
         "| الفترة | الذراع | الجهة | إشارات | بلغت 2R | العشوائي 2R | الفرق | متوسط R | العشوائي R | وسيط الوقف (نقاط سباكس) |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    verdict1 = {}
    for name, a, b in (("اكتشاف 2019–2023", date(2019, 1, 1), P1_SPLIT), ("تأكيد 2024–2026", P1_SPLIT, date(2100, 1, 1))):
        for arm in ("E1", "E2"):
            for side in ("CALL", "PUT", "الكل"):
                x = S1[(S1.day >= a) & (S1.day < b) & (S1.arm == arm)]
                y = RND[(RND.day >= a) & (RND.day < b) & (RND.arm == arm)]
                if side != "الكل":
                    x, y = x[x.side == side], y[y.side == side]
                if not len(x):
                    continue
                w, wr = (x.R >= TGT_R).mean(), (y.R >= TGT_R).mean()
                pts = (x.risk_pct * x.E * vt.RATIO).median()
                L.append(f"| {name} | {arm} | {side} | {len(x)} | {pct(w)} | {pct(wr)} | {(w - wr) * 100:+.1f} | {x.R.mean():+.3f} | {y.R.mean():+.3f} | {pts:.1f} |")
                if side == "الكل":
                    verdict1.setdefault(arm, []).append((w - wr >= 0.05) and x.R.mean() > 0)
    L += ["", "## المستوى 2: عقود SPXW ~5$ بقواعد V9.1 (2024-02 → 2026-12)", ""]
    S2 = level2(S1)
    S2.to_csv(os.path.join(out, "base_trades.csv"), index=False)
    verdict2 = {}
    if len(S2):
        L += ["| الفترة | الذراع | صفقات | فوز | متوسط $ | مجموع $ | فاصل 90% للمجموع |", "|---|---|---|---|---|---|---|"]
        for name, a, b in (("اكتشاف", vt.H_START, vt.SPLIT), ("تأكيد", vt.SPLIT, date(2100, 1, 1))):
            for arm in ("E1", "E2"):
                x = S2[(S2.day >= a) & (S2.day < b) & (S2.arm == arm)]
                if not len(x):
                    continue
                lo, hi = vt.boot(x.usd)
                L.append(f"| {name} | {arm} | {len(x)} | {pct((x.usd > 0).mean())} | {x.usd.mean():+.1f} | {vt.money(x.usd.sum())} | {vt.money(lo)} … {vt.money(hi)} |")
                verdict2.setdefault(arm, []).append((x.usd.mean() > 0, lo > 0))
    L += ["", "## الحكم", ""]
    for arm in ("E1", "E2"):
        v1 = verdict1.get(arm, [])
        ok1 = len(v1) == 2 and all(v1)
        v2 = verdict2.get(arm, [])
        ok2 = len(v2) == 2 and v2[0][0] and v2[1][0] and v2[1][1]
        L.append(f"- {arm}: المستوى 1 (السعر) **{'نجح' if ok1 else 'لم ينجح'}**؛ المستوى 2 (العقود) **{'نجح' if ok2 else 'لم ينجح'}**")
    L += ["", "تحفظات: SPY لا SPX؛ الوقف أولاً داخل الشمعة؛ لا تكاليف في المستوى 1؛ تسعير c10 في المستوى 2."]
    open(os.path.join(out, "base_results.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1])
