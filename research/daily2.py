#!/usr/bin/env python3
"""H-DAILY2 (مسجّل مسبقاً في CLAUDE.md 2/12/2026): صباح ما بعد إشارة D1/D2. لا يستدعي Alpaca."""
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import daily as dl  # noqa: E402

OUT = os.path.join(HERE, "daily2_results.md")


def main():
    D = cat.load_days()
    days = sorted(D)
    cal = dl.calendar()
    nxt = {cal[i]: cal[i + 1] for i in range(len(cal) - 1)}
    c = {d: D[d][77, 3] for d in days}
    T = []
    for i in range(4, len(days)):
        d, p = days[i], days[i - 1]
        if nxt.get(p) != d:
            continue
        a = D[p]
        hi, lo = a[:, 1].max(), a[:, 2].min()
        ibs = (c[p] - lo) / (hi - lo) if hi > lo else 0.5
        p3 = days[i - 4:i]
        d2 = all(nxt.get(p3[j]) == p3[j + 1] for j in range(3)) and all(c[p3[j + 1]] < c[p3[j]] for j in range(3))
        x, o = D[d], D[d][0, 0]
        g = o / c[p] - 1
        gk = "فجوة صعود" if g >= 0.002 else "فجوة هبوط" if g <= -0.002 else "بلا فجوة"
        sg = "إشارة" if (ibs < 0.2 or d2) else "بلا إشارة"
        for v, r in (("أ شراء افتتاح←إغلاق", x[77, 3] / o - 1), ("ب بيع افتتاح←10:30", -(x[11, 3] / o - 1)),
                     ("ج شراء 10:00←إغلاق", x[77, 3] / x[5, 3] - 1)):
            T.append((sg, gk, v, d, r - cat.COST))
    R = pd.DataFrame(T, columns=["sg", "gk", "v", "day", "ret"])
    L = ["# H-DAILY2: صباح ما بعد إشارة D1/D2 — نتائج آلية", "",
         "| الفجوة | القياس | إشارة 2019–23 (n/عامل/نقاط) | إشارة 2024–26 | بلا إشارة 2019–23 | بلا إشارة 2024–26 | الحكم |", "|---|---|---|---|---|---|---|"]
    for (gk, v), x in R.groupby(["gk", "v"]):
        s = {(sg, per): cat.st(x[(x.sg == sg) & ((x.day < "2024") if per == 0 else (x.day >= "2024"))].ret)
             for sg in ("إشارة", "بلا إشارة") for per in (0, 1)}
        f = lambda q: f"{q['n']} / {q['pf']:.2f} / {q['avg'] * 6800:+.1f}"  # noqa: E731
        ok = all(s[("إشارة", p)]["n"] >= 30 and s[("إشارة", p)]["pf"] >= 1.2 and s[("إشارة", p)]["avg"] > s[("بلا إشارة", p)]["avg"] for p in (0, 1))
        L.append(f"| {gk} | {v} | {f(s[('إشارة', 0)])} | {f(s[('إشارة', 1)])} | {f(s[('بلا إشارة', 0)])} | {f(s[('بلا إشارة', 1)])} | {'تصمد ✅' if ok else '—'} |")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
