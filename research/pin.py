#!/usr/bin/env python3
"""H-PIN (مسجّل مسبقاً في CLAUDE.md 3/12/2026): انجذاب SPY للدولار الصحيح في آخر ساعة. لا يستدعي Alpaca."""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402

OUT = os.path.join(HERE, "pin_results.md")


def main():
    D = cat.load_days()
    rows = []
    for d, a in D.items():
        p15, c = a[65, 3], a[77, 3]
        L1 = round(p15)
        L2 = np.floor(p15) + 0.5
        rows.append({"day": d, "int": abs(c - L1) - abs(p15 - L1), "half": abs(c - L2) - abs(p15 - L2),
                     "fi": abs(c - round(c)) <= 0.10, "fh": abs(c - (np.floor(c) + 0.5)) <= 0.10})
    R = pd.DataFrame(rows)
    R["diff"] = R["int"] - R["half"]
    L = ["# H-PIN: التثبيت عند الدولار الصحيح في آخر ساعة — نتائج آلية", "",
         "| الفترة | أيام | تغير المسافة للصحيح | للوهمي .50 | الفرق | t | إغلاق ±0.10 من صحيح | من .50 |", "|---|---|---|---|---|---|---|---|"]
    res = {}
    for nm, x in (("2019–23", R[R.day < "2024"]), ("2024–26", R[R.day >= "2024"])) + tuple((y, g) for y, g in R.groupby(R.day.str[:4])):
        t = x["diff"].mean() / (x["diff"].std() / np.sqrt(len(x)))
        res[nm] = t
        L.append(f"| {nm} | {len(x)} | {x['int'].mean():+.3f}$ | {x['half'].mean():+.3f}$ | {x['diff'].mean():+.3f}$ | {t:+.2f} | {x.fi.mean():.1%} | {x.fh.mean():.1%} |")
    a, b = res["2019–23"], res["2024–26"]
    v = "موجود في الفترتين ✅" if a <= -2 and b <= -2 else "موجود في عصر 0DTE فقط ✅" if b <= -2 and a > -2 else "غير موجود ❌"
    L += ["", f"- الحكم: {v} (t سالب = انجذاب للصحيح)."]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
