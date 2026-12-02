#!/usr/bin/env python3
"""H-LATE (مسجّل مسبقاً في CLAUDE.md 3/12/2026): زخم آخر نصف ساعة (Baltussen وآخرون 2021). لا يستدعي Alpaca."""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402

OUT = os.path.join(HERE, "late_results.md")
K30, K55, K00 = 71, 76, 77


def main():
    D = cat.load_days()
    V = cat.vix_prev()
    days = sorted(D)
    T = []
    for i in range(1, len(days)):
        d, a, p = days[i], D[days[i]], D[days[i - 1]]
        r1 = a[K30, 3] / p[K00, 3] - 1
        r2 = a[K30, 3] / a[0, 0] - 1
        last = a[K00, 3] / a[K30, 3] - 1
        last55 = a[K55, 3] / a[K30, 3] - 1
        s1, s2 = np.sign(r1), np.sign(r2)
        T.append(("L1", d, s1 * last - cat.COST))
        T.append(("L2", d, s2 * last - cat.COST))
        if abs(r1) >= 0.01:
            T.append(("L3", d, s1 * last - cat.COST))
        if V.get(d, 0) >= 20:
            T.append(("L4", d, s1 * last - cat.COST))
        T.append(("L5", d, s1 * last55 - cat.COST))
    R = pd.DataFrame(T, columns=["s", "day", "ret"])
    names = {"L1": "إغلاق أمس←15:30", "L2": "افتتاح←15:30", "L3": "L1 حين |عائد|≥1%", "L4": "L1 حين VIX≥20", "L5": "L1 خروج 15:55"}
    L = ["# H-LATE: زخم آخر نصف ساعة — نتائج آلية", "",
         "| القاعدة | 2019–23: صفقات / فوز / عامل / نقاط | 2024–26: صفقات / فوز / عامل / نقاط | الحكم |", "|---|---|---|---|"]
    for s in names:
        x = R[R.s == s]
        a, b = cat.st(x[x.day < "2024"].ret), cat.st(x[x.day >= "2024"].ret)
        ok = min(a["n"], b["n"]) >= 30 and a["pf"] >= 1.2 and b["pf"] >= 1.2
        L.append(f"| {s} {names[s]} | {a['n']} / {a['win']:.0%} / {a['pf']:.2f} / {a['avg'] * 6800:+.2f} | "
                 f"{b['n']} / {b['win']:.0%} / {b['pf']:.2f} / {b['avg'] * 6800:+.2f} | {'تصمد ✅' if ok else '—'} |")
        L.append("| ↳ حسب السنة | " + " ".join(f"{y}:{cat.st(g.ret)['pf']:.2f}" for y, g in x.groupby(x.day.str[:4])) + " | | |")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
