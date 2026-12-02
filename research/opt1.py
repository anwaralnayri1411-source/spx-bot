#!/usr/bin/env python3
"""H-OPT1 (مسجّل مسبقاً في CLAUDE.md 3/12/2026): متانة سبريد S3 في الافتتاح العادي. تشغيل بعد الإغلاق (ALPACA)."""
import math
import os
import sys
from datetime import date

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import opt0  # noqa: E402
import orsys as ors  # noqa: E402
import vehicle as vh  # noqa: E402

OUT = os.path.join(HERE, "opt1_results.md")
MULTS, WIDTHS = (0.35, 0.52, 0.70), (10, 20, 30)


def legs(put, S, h, w):
    if put:
        ks = math.floor((S - h) / 5) * 5
        return ks, ks - w
    ks = math.ceil((S + h) / 5) * 5
    return ks, ks + w


def main():
    T = opt0.signals()
    T = T[T.sig == "D"]
    ratio, spx = ors.spx_daily()
    rd = sorted(ratio)
    prev = {rd[i]: ratio[rd[i - 1]] for i in range(1, len(rd))}
    T = T[T.day.isin(prev.keys()) & T.day.isin(spx.keys())].reset_index(drop=True)
    plans, need = [], []
    for t in T.itertuples():
        S = t.spy * prev[t.day]
        rem = (16 * 60 - opt0.tmin(t.k0)) / (390 * 252)
        base = t.vix / 100 * math.sqrt(rem) * S
        put = t.d == 1
        for m in MULTS:
            for w in WIDTHS:
                for side, p_ in (("SELL", put), ("OPP", not put)):
                    ks, kl = legs(p_, S, m * base, w)
                    plans.append((t.day, t.k0, side, m, w, p_, ks, kl))
                    need += [ors.sym(t.day, p_, ks), ors.sym(t.day, p_, kl)]
    by = {}
    for (day, *_), s in zip([p for p in plans for _ in (0, 1)], need):
        by.setdefault(day, set()).add(s)
    cache = opt0.fetch(list(by.items()))
    rows = []
    for day, k0, side, m, w, p_, ks, kl in plans:
        ors.W = w
        r = ors.spread_trade(cache, day, p_, ks, kl, vh.ny(day, opt0.tmin(k0)), None, None, spx[day])
        if r:
            rows.append({"day": day, "side": side, "m": m, "w": w, "r1k": r[0] / ((w - r[1]) * 100) * 1000})
    R = pd.DataFrame(rows)
    R.to_csv(os.path.join(vh.DATA, "opt1_trades.csv"), index=False)
    L = ["# H-OPT1: متانة سبريد لون الساعة الأولى (الافتتاح العادي) — نتائج آلية", "",
         "| البُعد × العرض | صفقات | عامل البيع | الصافي لكل 1,000$ | 6/2024–2025 | 2026 | عامل المعاكس | ✓ |", "|---|---|---|---|---|---|---|---|"]
    good = 0
    for m in MULTS:
        for w in WIDTHS:
            x = R[(R.side == "SELL") & (R.m == m) & (R.w == w)]
            o = R[(R.side == "OPP") & (R.m == m) & (R.w == w)]
            n, tot, _, pf, _ = opt0.pst(x.r1k)
            _, tot_o, _, pf_o, _ = opt0.pst(o.r1k)
            h1, h2 = x[x.day < "2026"].r1k.sum(), x[x.day >= "2026"].r1k.sum()
            ok = pf >= 1.2 and h1 > 0 and h2 > 0 and tot > tot_o
            good += ok
            L.append(f"| {m} × {w} | {n} | {pf:.2f} | {tot:+,.0f} | {h1:+,.0f} | {h2:+,.0f} | {pf_o:.2f} | {'✅' if ok else '❌'} |")
    L += ["", f"- تنويعات ناجحة: {good} من 9 ← {'متينة ✅' if good >= 6 else 'غير متينة ❌'}"]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))
    print("DONE")


if __name__ == "__main__":
    main()
