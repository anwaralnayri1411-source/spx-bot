"""H-V9CHOP: وضع التذبذب لـV9 بعد أول صفقة خاسرة (فكرة المستخدم). الشروط في CLAUDE.md (14/12/2026).

الأذرع: base = V9.1 طوال اليوم؛ SIT = تتوقف عن الدخول بعد أول خسارة؛
CHOP = بعد أول خسارة تدخل بعد حركة 10 نقاط SPX من آخر قاع/قمة مع عتبة ≥2؛ CHOP15 = نفسها بـ15 نقطة.
الاستعمال: python v9_chop.py <مجلد الإخراج>
"""
import os
import sys
from datetime import timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import v9_trail as vt  # noqa: E402
from v9_trail import orv  # noqa: E402

RULE, MODEL, CHOP_SCORE = "A", "c10", 2
ARMS = ["base", "SIT", "CHOP", "CHOP15"]


def play_t(b, t0, E):
    """V9.1 (صيغة أ مع هدف +100%) بالدقيقة: (دولار، السبب، وقت الخروج)."""
    fn, stop, g, hi, last, lt, pf = vt.RULES[RULE], 0.4, 0.0, 1.0, None, t0, vt.PRICES[MODEL]
    for ts, r in b[b.index > t0].iterrows():
        bid = float(pf(r))
        last, lt = bid, ts
        if ts.time() >= vt.END:
            return (bid - E) * 100, "وقت", ts
        if bid <= E * stop:
            return (bid - E) * 100, "وقف" if stop <= 0.4 else "وقف مرفوع", ts
        if bid >= 2 * E:
            return (bid - E) * 100, "هدف", ts
        g, hi = max(g, bid / E - 1), max(hi, bid / E)
        stop = max(stop, fn(g, hi))
    return ((last if last is not None else E - 2 * vt.SLIP) - E) * 100, "نهاية البيانات", lt


def trade(B, d, m, side):
    S = vt.spot_at(B, d, m)
    pk = vt.pick(B, d, m, side, S) if S else None
    if not pk:
        return None
    usd, why, xt = play_t(B[pk[0]], m, pk[1])
    return {"t": m, "side": side, "E": pk[1], "usd": usd, "why": why, "xt": xt}


def chop_trades(g, B, d, start, held, pts):
    """دخولات وضع التذبذب بعد اللحظة start. held = صفقات مفتوحة سابقة (تمنع الدخول حتى تخرج)."""
    thr, out, busy = pts / vt.RATIO, [], [x["xt"] for x in held]
    C, H, L, SC = g["c"].values, g["h"].values, g["l"].values, g["score"].values
    ref = None
    for i in range(len(g)):
        ct = g.index[i] + timedelta(minutes=5)
        if ct <= start:
            continue
        if ct.time() > orv.LAST_ENTRY:
            break
        ref = i if ref is None else ref
        lo, hi = L[ref:i + 1].min(), H[ref:i + 1].max()
        up, dn = C[i] - lo, hi - C[i]
        side = None
        if up >= thr and SC[i] >= CHOP_SCORE and up >= dn:
            side = "CALL"
        elif dn >= thr and SC[i] <= -CHOP_SCORE:
            side = "PUT"
        if side is None:
            continue
        m = ct.replace(second=0, microsecond=0)
        if any(x > m for x in busy):          # صفقة واحدة فقط وبلا أي مركز آخر مفتوح
            continue
        tr = trade(B, d, m, side)
        if tr is None:
            continue
        out.append(tr)
        busy.append(tr["xt"])
        ref = i + 1
    return out


def run(log=print):
    df = orv.features(orv.load())
    days = [(d, g) for d, g in orv.rth_days(df) if vt.H_START <= d <= vt.H_END]
    rows, chops = [], []
    for n_, (d, g) in enumerate(days):
        g = orv.day_frame(g)
        E_ = vt.entries(g)
        if not E_:
            continue
        try:
            B = vt.day_bars(d, float(g["o"].iloc[0]) * vt.RATIO)
        except Exception as e:  # noqa: BLE001
            log(f"{d}: تعذر جلب العقود {e}")
            continue
        base = [x for x in (trade(B, d, t.replace(second=0, microsecond=0), "CALL" if k > 0 else "PUT") for t, k in E_) if x]
        if not base:
            continue
        losses = [x["xt"] for x in base if x["usd"] < 0]
        fl = min(losses) if losses else None
        sit = [x for x in base if fl is None or x["t"] < fl]
        held = [x for x in sit if fl is not None and x["xt"] > fl]
        c10 = chop_trades(g, B, d, fl, held, 10) if fl else []
        c15 = chop_trades(g, B, d, fl, held, 15) if fl else []
        typ = "اتجاه" if abs(g["c"].iloc[-1] - g["o"].iloc[0]) >= 0.5 * (g["h"].max() - g["l"].min()) else "تذبذب"
        s = lambda xs: sum(x["usd"] for x in xs)  # noqa: E731
        rows.append({"day": d, "type": typ, "loss_at": fl.strftime("%H:%M") if fl else "",
                     "base": s(base), "SIT": s(sit), "CHOP": s(sit) + s(c10), "CHOP15": s(sit) + s(c15),
                     "n_base": len(base), "n_sit": len(sit), "n_chop": len(c10), "n_chop15": len(c15)})
        chops += [{"day": d, "arm": a, "t": x["t"].strftime("%H:%M"), "side": x["side"], "E": x["E"], "usd": x["usd"], "why": x["why"]}
                  for a, xs in (("CHOP", c10), ("CHOP15", c15)) for x in xs]
        if n_ % 25 == 0:
            log(f"{d} | أيام {n_ + 1}/{len(days)} | أيام بصفقات {len(rows)}")
    return pd.DataFrame(rows), pd.DataFrame(chops)


def block(D, title, L):
    L += [f"### {title} ({len(D)} يوماً بصفقات)", "", "| الذراع | صافي | أسوأ يوم | فرق عن base | فاصل 90% للفرق | صفقات |", "|---|---|---|---|---|---|"]
    n = {"base": "n_base", "SIT": "n_sit", "CHOP": "n_chop", "CHOP15": "n_chop15"}
    for a in ARMS:
        diff = D[a] - D["base"]
        lo, hi = vt.boot(diff) if a != "base" else (0, 0)
        cnt = int(D[n[a]].sum()) + (int(D["n_sit"].sum()) if a.startswith("CHOP") else 0)
        L.append(f"| {a} | {vt.money(D[a].sum())} | {vt.money(D[a].min())} | {vt.money(diff.sum())} | {vt.money(lo)} … {vt.money(hi)} | {cnt} |")
    L.append("")


def main(out):
    os.makedirs(out, exist_ok=True)
    D, T = run()
    D.to_csv(os.path.join(out, "v9_chop_days.csv"), index=False)
    T.to_csv(os.path.join(out, "v9_chop_trades.csv"), index=False)
    disc, conf = D[D.day < vt.SPLIT], D[D.day >= vt.SPLIT]
    L = ["# وضع التذبذب لـV9 بعد أول خسارة (H-V9CHOP)", "",
         "الشروط في CLAUDE.md (14/12/2026). V9.1 (صيغة أ + هدف +100%)، عقد واحد لكل دخول، العرض = إغلاق الدقيقة − 0.10$.", ""]
    block(disc, f"الاكتشاف {vt.H_START} → {vt.SPLIT - timedelta(days=1)}", L)
    block(conf, f"التأكيد {vt.SPLIT} → {D.day.max()}", L)
    dd, cd = (disc["CHOP"] - disc["base"]).sum(), conf["CHOP"] - conf["base"]
    lo, hi = vt.boot(cd)
    ok = dd > 0 and cd.sum() > 0 and lo > 0 and conf["CHOP"].min() >= conf["base"].min()
    L += ["## الحكم", "", f"CHOP مقابل base: الاكتشاف {vt.money(dd)}، التأكيد {vt.money(cd.sum())} (فاصل 90% {vt.money(lo)} … {vt.money(hi)})، "
          f"أسوأ يوم في التأكيد {vt.money(conf['CHOP'].min())} مقابل {vt.money(conf['base'].min())} → **{'نجحت' if ok else 'لم تنجح'}**.", ""]
    lossd = D[D.loss_at != ""]
    L.append(f"- أيام فيها خسارة أولى: {len(lossd)} من {len(D)}؛ صفقات التذبذب وحدها: CHOP {vt.money((lossd.CHOP - lossd.SIT).sum())}، CHOP15 {vt.money((lossd.CHOP15 - lossd.SIT).sum())}؛ "
             f"ما تركته V9 بعد الخسارة الأولى (base − SIT): {vt.money((lossd.base - lossd.SIT).sum())}")
    if len(T):
        for a in ("CHOP", "CHOP15"):
            x = T[T.arm == a]
            if len(x):
                L.append(f"- صفقات {a}: {len(x)}، فوز {(x.usd > 0).mean():.0%}، هدف {(x.why == 'هدف').sum()}، وقف {(x.why == 'وقف').sum()}، وقف مرفوع {(x.why == 'وقف مرفوع').sum()}")
    for typ in ("اتجاه", "تذبذب"):
        x = D[D.type == typ]
        L.append(f"- أيام {typ} ({len(x)}): " + "، ".join(f"{a} {vt.money(x[a].sum())}" for a in ARMS))
    L += ["", "تحفظات: إشارات المحاكي تقريبية (SPY لا SPX)؛ الفحص بالدقيقة؛ تسعير c10 يقلّل ربح V9 الحقيقي (تعديل 1 في H-V9TRAIL)."]
    open(os.path.join(out, "v9_chop_results.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1])
