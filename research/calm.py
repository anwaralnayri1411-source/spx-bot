#!/usr/bin/env python3
"""H-CALM (مسجّل مسبقاً في CLAUDE.md 3/12/2026): بيع PUT بعيد في الافتتاح الهادئ، تسعير نظري 2019–2023. لا Alpaca."""
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402

OUT = os.path.join(HERE, "calm_results.md")
K0, M, WP = 11, 0.70, 0.0033


def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_put(S, K, T, sig):
    d1 = (math.log(S / K) + 0.5 * sig * sig * T) / (sig * math.sqrt(T))
    return K * ncdf(-(d1 - sig * math.sqrt(T))) - S * ncdf(-d1)


def main():
    D = cat.load_days()
    V = cat.vix_prev()
    days = sorted(D)
    r30 = {d: (D[d][:6, 1].max() - D[d][:6, 2].min()) / D[d][0, 0] for d in days}
    rows = []
    for i in range(20, len(days)):
        d = days[i]
        if d not in V:
            continue
        a = D[d]
        S, sig = a[K0, 3], V[d] / 100
        T = (16 * 60 - (9 * 60 + 35 + 5 * K0)) / (390 * 252)
        ks = S - M * sig * math.sqrt(T) * S
        kl = ks - WP * S
        credit = bs_put(S, ks, T, sig) - bs_put(S, kl, T, sig)
        close = a[77, 3]
        loss = max(ks - close, 0) - max(kl - close, 0)
        calm = r30[d] / np.median([r30[z] for z in days[i - 20:i]]) < 0.8
        rows.append({"day": d, "pnl": (credit - loss) / (WP * S - credit) * 1000, "calm": calm})
    R = pd.DataFrame(rows)
    pf = lambda p: p[p > 0].sum() / -p[p < 0].sum() if (p < 0).any() else 99.0  # noqa: E731
    L = ["# H-CALM: بيع PUT بعيد في الافتتاح الهادئ (تسعير نظري) — نتائج آلية", "",
         "| الفترة | كل الأيام: صفقات / عامل | الهادئ: صفقات / عامل / فوز | غير الهادئ: صفقات / عامل | ✓ |", "|---|---|---|---|---|"]
    ok_all = True
    for lo, hi in [("2019", "2020"), ("2021", "2022"), ("2023", "2023"), ("2024", "2026")]:
        x = R[(R.day >= lo) & (R.day < str(int(hi) + 1))]
        c, n = x[x.calm], x[~x.calm]
        ok = pf(c.pnl) > pf(x.pnl) and pf(c.pnl) > pf(n.pnl)
        if hi <= "2023":
            ok_all &= ok
        L.append(f"| {lo}–{hi} | {len(x)} / {pf(x.pnl):.2f} | {len(c)} / {pf(c.pnl):.2f} / {(c.pnl > 0).mean():.0%} | {len(n)} / {pf(n.pnl):.2f} | {'✅' if ok else '❌'} |")
    L += ["", f"- **النتيجة (2019–2023): {'مثبتة ✅' if ok_all else 'غير مثبتة ❌'}**", "- 2024–26 للمقارنة فقط (نظري)."]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
