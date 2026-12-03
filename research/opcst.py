#!/usr/bin/env python3
"""H-0PCS-T (مسجّل مسبقاً في CLAUDE.md 3/12/2026): سبريد PUT 0DTE يومي بدخول 13:00 و14:30. ALPACA."""
import math
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import opt0  # noqa: E402
import orsys as ors  # noqa: E402
import vehicle as vh  # noqa: E402
from opcs import legs  # noqa: E402

OUT = os.path.join(HERE, "opcst_results.md")
FROM, KS, MS, W = "2024-06-01", (41, 59), (0.52, 0.70), 20


def main():
    D = cat.load_days()
    V = cat.vix_prev()
    ratio, spx = ors.spx_daily()
    rd = sorted(ratio)
    prev_ratio = {rd[i]: ratio[rd[i - 1]] for i in range(1, len(rd))}
    P, need = [], {}
    for day in sorted(D):
        if day < FROM or day not in V or day not in prev_ratio or day not in spx:
            continue
        for k in KS:
            S = D[day][k, 3] * prev_ratio[day]
            rem = (16 * 60 - opt0.tmin(k)) / (390 * 252)
            for m in MS:
                ks, kl = legs(True, S, m * V[day] / 100 * math.sqrt(rem) * S, W)
                P.append((day, k, m, ks, kl))
                need.setdefault(day, set()).update({ors.sym(day, True, ks), ors.sym(day, True, kl)})
    cache = opt0.fetch(list(need.items()))
    ors.W = W
    rows = []
    for day, k, m, ks, kl in P:
        r = ors.spread_trade(cache, day, True, ks, kl, vh.ny(day, opt0.tmin(k)), None, None, spx[day])
        if r:
            risk = (W - r[1]) * 100
            rows.append({"day": day, "k": k, "m": m, "usd": r[0], "risk": risk, "r1k": r[0] / risk * 1000, "credit": r[1]})
    R = pd.DataFrame(rows)
    R.to_csv(os.path.join(vh.DATA, "opcst_trades.csv"), index=False)
    L = ["# H-0PCS-T: وقت دخول سبريد PUT 0DTE — نتائج آلية", "",
         "| الدخول | m | صفقات | عامل | الصافي لكل 1,000$ | رابحة | متوسط القسط | 2024 | 2025 | 2026 | بالإجهاد |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k in KS:
        oks = []
        for m in MS:
            x = R[(R.k == k) & (R.m == m)]
            n, tot, _, pf, win = opt0.pst(x.r1k)
            y = [x[x.day.str[:4] == z].r1k.sum() for z in ("2024", "2025", "2026")]
            st = ((x.usd - 10) / x.risk * 1000).sum()
            oks.append(pf >= 1.2 and min(y) > 0 and st > 0)
            L.append(f"| {opt0.tmin(k) // 60}:{opt0.tmin(k) % 60:02d} | {m} | {n} | {pf:.2f} | {tot:+,.0f} | {win:.0%} | {x.credit.mean():.2f} | "
                     + " | ".join(f"{v:+,.0f}" for v in y) + f" | {st:+,.0f} |")
        L.append(f"| **{opt0.tmin(k) // 60}:{opt0.tmin(k) % 60:02d}** | **الحكم** | {'مثبت ✅' if all(oks) else 'غير مثبت ❌'} | | | | | | | | |")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))
    print("DONE")


if __name__ == "__main__":
    main()
