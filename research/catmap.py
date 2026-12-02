#!/usr/bin/env python3
"""H-CATMAP (مسجّل مسبقاً في CLAUDE.md 3/12/2026): اختيار استراتيجية لكل نوع يوم من 2019–2023 واختبار الخريطة على 2024–26.
يقرأ catalog_trades.csv من research/catalog.py. تشغيل: SPXBOT_DATA=/opt/spxbot/data python research/catmap.py
"""
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import levels_study as ls  # noqa: E402

OUT = os.path.join(HERE, "catmap_results.md")
BK = ("<15", "15–20", "20–25", "≥25")


def main():
    R = pd.read_csv(os.path.join(os.path.dirname(ls.DATA), "catalog_trades.csv"))
    R = R[R.s.str.startswith("S")].copy()
    R["yr"] = R.day.str[:4]
    I = R.copy()
    I["ret"] = -R.ret - 2 * cat.COST  # المعكوس يدفع الكلفة أيضاً
    I["s"] = R.s + "معكوس"
    A = pd.concat([R, I])
    dev, conf = A[A.yr < "2024"], A[A.yr >= "2024"]
    L = ["# H-CATMAP: خريطة الاستراتيجية حسب نوع اليوم — نتائج آلية", "",
         "| نوع اليوم | المختارة (من 2019–23) | تطوير: صفقات / عامل | تأكيد 2024–26: صفقات / فوز / عامل | متوسط (نقاط SPX) |", "|---|---|---|---|---|"]
    pick, parts = {}, []
    for b in BK:
        g = dev[dev.b == b].groupby("s").ret
        cand = {s: cat.st(x) for s, x in g}
        cand = {s: v for s, v in cand.items() if v["n"] >= 60}
        s = max(cand, key=lambda z: cand[z]["pf"])
        pick[b] = s
        y = conf[(conf.b == b) & (conf.s == s)]
        c = cat.st(y.ret)
        parts.append(y)
        L.append(f"| {b} | {s} | {cand[s]['n']} / {cand[s]['pf']:.2f} | {c['n']} / {c['win']:.0%} / {c['pf']:.2f} | {c['avg'] * 6800:+.1f} |")
    M = pd.concat(parts)
    s = cat.st(M.ret)
    yrs = M.groupby("yr").ret.sum()
    ok = s["pf"] >= 1.1 and all(yrs.get(y, -1) > 0 for y in ("2024", "2025", "2026"))
    L += ["", f"**الخريطة كاملة 2024–26:** {s['n']} صفقة، فوز {s['win']:.0%}، عامل {s['pf']:.2f}، متوسط {s['avg'] * 6800:+.1f} نقطة SPX؛ "
          + "، ".join(f"{y} {v * 100:+.1f}%" for y, v in yrs.items()) + " → " + ("**تصمد** ✅" if ok else "**لا تصمد** ❌"), "",
          "## أفضل 3 في كل نوع يوم (تطوير ثم تأكيد) — وصفي", ""]
    for b in BK:
        g = {k: cat.st(x.ret) for k, x in dev[dev.b == b].groupby("s")}
        top = sorted((k for k in g if g[k]["n"] >= 60), key=lambda k: -g[k]["pf"])[:3]
        L.append(f"- {b}: " + "؛ ".join(f"{k} {g[k]['pf']:.2f} ← {cat.st(conf[(conf.b == b) & (conf.s == k)].ret)['pf']:.2f}" for k in top))
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
