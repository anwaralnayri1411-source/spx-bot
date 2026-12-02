#!/usr/bin/env python3
"""H-ROBUST (مسجّل مسبقاً في CLAUDE.md 2/12/2026): مكوّنات ثابتة في نصفي فترة التطوير، تُحكم على 2024–26.
يحتاج catalog_trades.csv وcatalog2_trades.csv. لا يستدعي Alpaca.
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/robust.py
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import catalog2 as c2  # noqa: E402
import levels_study as ls  # noqa: E402

OUT = os.path.join(HERE, "robust_results.md")


def main():
    base = os.path.dirname(ls.DATA)
    D = cat.load_days()
    days = sorted(D)
    r30 = {d: (D[d][:6, 1].max() - D[d][:6, 2].min()) / D[d][0, 0] for d in days}
    feat = {days[i]: c2.rbucket(r30[days[i]] / np.median([r30[z] for z in days[i - 20:i]])) for i in range(20, len(days))}
    A = pd.concat([pd.read_csv(os.path.join(base, f), dtype={"yr": str}) for f in ("catalog_trades.csv", "catalog2_trades.csv")], ignore_index=True)
    A["yr"] = A.day.str[:4]
    A["rb"] = A.day.map(feat)
    base_s = [f"S{i}" for i in range(1, 21)]
    inv = A[A.s.isin(base_s)].copy()
    inv["ret"] = -inv.ret - 2 * cat.COST
    inv["s"] = inv.s + "م"
    A = pd.concat([A, inv], ignore_index=True)
    st = cat.st
    cells = [("كل الأيام", None, None)] + [(f"VIX {b}", "b", b) for b in ("<15", "15–20", "20–25", "≥25")] + \
            [(f"افتتاح {r}", "rb", r) for r in ("هادئ", "عادي", "متذبذب")]
    L = ["# H-ROBUST: مكوّنات ثابتة في نصفي التطوير — نتائج آلية", "",
         "| المكوّن | الخانة | 2019–21 عامل (صفقات) | 2022–23 عامل (صفقات) | تأكيد 2024–26: صفقات / فوز / عامل | نقاط SPX | 2024 | 2025 | 2026 | يصمد؟ |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    picked = []
    for s in sorted(A.s.unique()):
        for lab, col, val in cells:
            if col == "rb" and s.rstrip("م") in c2.PRE10:
                continue
            x = A[A.s == s] if col is None else A[(A.s == s) & (A[col] == val)]
            h1, h2 = st(x[x.yr <= "2021"].ret), st(x[(x.yr >= "2022") & (x.yr <= "2023")].ret)
            if not (h1["n"] >= 40 and h2["n"] >= 40 and h1["pf"] >= 1.15 and h2["pf"] >= 1.15):
                continue
            y = x[x.yr >= "2024"]
            q = st(y.ret)
            yrs = [y[y.yr == k].ret.sum() for k in ("2024", "2025", "2026")]
            ok = q["pf"] >= 1.1 and sum(v >= 0 for v in yrs) >= 2
            picked.append(y.assign(comp=f"{s} | {lab}"))
            L.append(f"| {s} | {lab} | {h1['pf']:.2f} ({h1['n']}) | {h2['pf']:.2f} ({h2['n']}) | {q['n']} / {q['win']:.0%} / {q['pf']:.2f} | "
                     f"{q['avg'] * 6800:+.1f} | " + " | ".join(f"{v * 100:+.1f}%" for v in yrs) + f" | {'✅' if ok else '❌'} |")
    M = pd.concat(picked) if picked else A.iloc[:0]
    m = st(M.ret)
    yrs = {k: M[M.yr == k].ret.sum() for k in ("2024", "2025", "2026")}
    ok = m["pf"] >= 1.1 and all(v > 0 for v in yrs.values())
    L += ["", f"- مكوّنات مختارة: {len(picked)}", f"- **المحفظة 2024–26:** {m['n']} صفقة، فوز {m['win']:.0%}، عامل {m['pf']:.2f}، "
          + "، ".join(f"{k} {v * 100:+.1f}%" for k, v in yrs.items()) + " → " + ("**تصمد** ✅" if ok else "**لا تصمد** ❌")]
    L += ["", "## وصفي: العائد السنوي % لأبرز المرشحين", "", "| المكوّن | " + " | ".join(str(y) for y in range(2019, 2027)) + " |", "|---|" + "---|" * 8]
    for s, col, val, lab in (("S12", None, None, "كل الأيام"), ("C5", "b", "15–20", "VIX 15–20"), ("S3", "b", "<15", "VIX <15"), ("S4", "b", "15–20", "VIX 15–20")):
        x = A[A.s == s] if col is None else A[(A.s == s) & (A[col] == val)]
        g = x.groupby("yr").ret.sum()
        L.append(f"| {s} {lab} | " + " | ".join(f"{g.get(str(y), 0) * 100:+.1f}" for y in range(2019, 2027)) + " |")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
