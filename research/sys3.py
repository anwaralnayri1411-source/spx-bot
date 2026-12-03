#!/usr/bin/env python3
"""H-SYS3 (مسجّل مسبقاً في CLAUDE.md 3/12/2026): نوافذ H-SYS1 + امتلاك خارجها فوق متوسط 200 يوم."""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sys1  # noqa: E402

OUT = os.path.join(HERE, "sys3_results.md")
COST = 0.0001


def main():
    d = pd.read_pickle(sys1.PKL)
    c = d["Close"]["SPY"].dropna()
    idx, yr = c.index, c.index.year
    ret = c.pct_change().fillna(0.0)
    F = sys1.flags(idx)
    dn = c.diff() < 0
    F["C3"] = dn.shift(1, fill_value=False) & dn.shift(2, fill_value=False) & dn.shift(3, fill_value=False)
    trend = (c > c.rolling(200).mean()).shift(1, fill_value=False)
    shp = lambda x: x.mean() / x.std() * np.sqrt(252)  # noqa: E731
    mdd = lambda x: ((1 + x).cumprod() / (1 + x).cumprod().cummax() - 1).min()  # noqa: E731

    def strat(hold):
        entry = hold & ~hold.shift(1, fill_value=False)
        return ret * hold - COST * entry

    L = ["# H-SYS3: التقويم + فلتر متوسط 200 — نتائج آلية", "",
         "| الفترة | النسخة | السنوي | شارب | أقصى تراجع | % أيام الامتلاك |", "|---|---|---|---|---|---|"]
    R = {}
    for lo, hi in [(1993, 2018), (2019, 2026)]:
        m = (yr >= lo) & (yr <= hi)
        cols = ["C1", "C2", "C3"] + (["C4"] if lo >= 2019 else [])
        w = F[cols].any(axis=1)
        for name, h in [("H-SYS1", w), ("SMA200 وحده", trend), ("H-SYS3", w | trend), ("الاحتفاظ", pd.Series(True, index=idx))]:
            s = strat(h)[m] if name != "الاحتفاظ" else ret[m]
            R[(lo, name)] = (s.mean() * 252, shp(s), mdd(s))
            L.append(f"| {lo}–{hi} | {name} | {s.mean() * 252:.1%} | {shp(s):.2f} | {mdd(s):.1%} | {h[m].mean():.0%} |")
    a, b, h = R[(1993, "H-SYS3")], R[(1993, "H-SYS1")], R[(1993, "الاحتفاظ")]
    a2, h2 = R[(2019, "H-SYS3")], R[(2019, "الاحتفاظ")]
    k = [a[0] >= h[0], a[1] > b[1] and a[1] > h[1], abs(a[2]) <= abs(h[2]) / 2, a2[0] > 0 and a2[1] > h2[1]]
    L += ["", f"- (1) السنوي {a[0]:.1%} ≥ الاحتفاظ {h[0]:.1%}: {'✅' if k[0] else '❌'}",
          f"- (2) شارب {a[1]:.2f} > H-SYS1 {b[1]:.2f} و> الاحتفاظ {h[1]:.2f}: {'✅' if k[1] else '❌'}",
          f"- (3) تراجع {a[2]:.1%} ≤ نصف {h[2]:.1%}: {'✅' if k[2] else '❌'}",
          f"- (4) 2019–26 شارب {a2[1]:.2f} > الاحتفاظ {h2[1]:.2f}: {'✅' if k[3] else '❌'}",
          f"- **النتيجة: {'يُعتمد ✅' if all(k) else 'يُرفض ❌'}**", ""]
    w = F.any(axis=1)
    s3, s1 = strat(w | trend), strat(w)
    by = pd.DataFrame({"H-SYS1": s1, "H-SYS3": s3, "الاحتفاظ": ret}).groupby(yr).sum()
    L += ["| السنة | H-SYS1 | H-SYS3 | الاحتفاظ |", "|---|---|---|---|"]
    L += [f"| {y} | {r['H-SYS1']:+.1%} | {r['H-SYS3']:+.1%} | {r['الاحتفاظ']:+.1%} |" for y, r in by.iterrows()]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
