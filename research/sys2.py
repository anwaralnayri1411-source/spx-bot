#!/usr/bin/env python3
"""H-SYS2 (مسجّل مسبقاً في CLAUDE.md 3/12/2026): طبقة ليلية (إغلاق←افتتاح) على SPY في الأيام خارج نوافذ H-SYS1."""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sys1  # noqa: E402

OUT = os.path.join(HERE, "sys2_results.md")
COST = 0.0001


def main():
    d = pd.read_pickle(sys1.PKL)
    c, o = d["Close"]["SPY"], d["Open"]["SPY"]
    m0 = c.notna() & o.notna()
    c, o = c[m0], o[m0]
    idx = c.index
    ret = c.pct_change().fillna(0.0)
    on = (o / c.shift(1) - 1).fillna(0.0)
    F = sys1.flags(idx)
    dn = c.diff() < 0
    F["C3"] = dn.shift(1, fill_value=False) & dn.shift(2, fill_value=False) & dn.shift(3, fill_value=False)
    yr = idx.year
    L = ["# H-SYS2: الطبقة الليلية فوق التقويم — نتائج آلية", ""]

    def build(lo, hi, c4):
        m = (yr >= lo) & (yr <= hi)
        cols = ["C1", "C2", "C3"] + (["C4"] if c4 else [])
        hold = F[cols].any(axis=1)
        entry = hold & ~hold.shift(1, fill_value=False)
        s1 = ret * hold - COST * entry
        night = (on - COST) * (~hold)
        return s1[m], night[m], (~hold)[m]

    shp = lambda x: x.mean() / x.std() * np.sqrt(252)  # noqa: E731
    mdd = lambda x: ((1 + x).cumprod() / (1 + x).cumprod().cummax() - 1).min()  # noqa: E731
    L += ["| الفترة | ليالٍ | عامل الليلي | متوسط الليلة ن.أساس | سنوي الليلي | شارب H-SYS1 | شارب المدموج | تراجع H-SYS1 | تراجع المدموج | سنوي المدموج | سنوي الاحتفاظ |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    res = {}
    for lo, hi in [(1993, 2018), (1993, 2000), (2001, 2008), (2009, 2018), (2019, 2026)]:
        s1, nt, nm = build(lo, hi, lo >= 2019)
        x = nt[nm.values]
        pf = x[x > 0].sum() / -x[x < 0].sum()
        both = s1 + nt
        m = (yr >= lo) & (yr <= hi)
        res[(lo, hi)] = (pf, shp(s1), shp(both), mdd(s1), mdd(both), x.sum())
        L.append(f"| {lo}–{hi} | {nm.sum()} | {pf:.2f} | {x.mean() * 1e4:+.1f} | {nt.mean() * 252:.1%} | {shp(s1):.2f} | {shp(both):.2f} | "
                 f"{mdd(s1):.1%} | {mdd(both):.1%} | {both.mean() * 252:.1%} | {ret[m].mean() * 252:.1%} |")
    k1 = all(res[p][0] >= 1.1 for p in [(1993, 2000), (2001, 2008), (2009, 2018)]) and res[(2019, 2026)][5] > 0
    a = res[(1993, 2018)]
    k2 = a[2] > a[1] and abs(a[4]) <= 1.5 * abs(a[3])
    L += ["", f"- (1) الليلي عامل ≥ 1.1 في كل فترة وموجب 2019–26: {'✅' if k1 else '❌'}",
          f"- (2) المدموج شارب {a[2]:.2f} > {a[1]:.2f} وتراجع {a[4]:.1%} ≤ 1.5× {a[3]:.1%}: {'✅' if k2 else '❌'}",
          f"- **النتيجة: {'تُضاف الطبقة ✅' if k1 and k2 else 'تُرفض ❌'}**", ""]
    s1, nt, _ = build(1993, 2026, True)
    both = s1 + nt
    by = pd.DataFrame({"H-SYS1": s1, "الليلي": nt, "المدموج": both, "الاحتفاظ": ret}).groupby(idx.year).sum()
    L += ["| السنة | H-SYS1 | الليلي | المدموج | الاحتفاظ |", "|---|---|---|---|---|"]
    L += [f"| {y} | {r['H-SYS1']:+.1%} | {r['الليلي']:+.1%} | {r['المدموج']:+.1%} | {r['الاحتفاظ']:+.1%} |" for y, r in by.iterrows()]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
