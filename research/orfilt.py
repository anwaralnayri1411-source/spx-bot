#!/usr/bin/env python3
"""H-ORFILT (مسجّل مسبقاً في CLAUDE.md 1/12/2026): فلاتر كسر الافتتاح؛ اختيار بالنقاط 2019–2024 وتأكيد بعقود حقيقية. قراءة فقط.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/orfilt.py
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import forge as fg  # noqa: E402
import vehicle as vh  # noqa: E402

OUT = os.path.join(HERE, "orfilt_results.md")
M = fg.M
NAMES = {"W": "انضغاط نطاق 30د", "G": "في جهة الفجوة", "T": "قبل 11:00", "V": "حجم الكسر ≥1.5×", "E": "موافق لـM30", "P": "PUT فقط"}


def features(days):
    s2 = fg.f2(0, M(15, 0), "fix", "eod")
    rng = [D["h"].max() - D["l"].min() for D in days]
    rows = []
    for k, D in enumerate(days):
        if k < 20:
            continue
        atr = np.mean(rng[k - 20:k])
        prev = days[k - 1]
        pc = prev["c"][-1] / prev["f"] * D["f"]
        hi, lo = D["h"][:6].max(), D["l"][:6].min()
        for d, a, b, pts in vh.rec_run(D, [s2]):
            ia = int(np.where(D["end"] == a)[0][0])
            gross = pts + fg.COST + fg.THETA * (b - a) / 60
            rows.append({"day": D["day"], "d": d, "gross": gross, "w": (hi - lo) / atr,
                         "G": int(np.sign(D["O"] - pc) == d), "T": int(a <= M(11, 0)),
                         "V": int(D["v"][ia] >= 1.5 * D["v"][:6].mean()), "E": int(D["m30"][ia] == d), "P": int(d < 0)})
    X = pd.DataFrame(rows)
    med = X[X.day <= fg.TRAIN_END].w.median()
    X["W"] = (X.w <= med).astype(int)
    return X


def real_stats(x):
    p = x.usd.to_numpy()
    if not len(p):
        return None
    g, b = p[p > 0].sum(), -p[p < 0].sum()
    eq = x.groupby("day").usd.sum().sort_index().cumsum()
    return {"n": len(p), "net": p.sum(), "avg": p.mean(), "pf": g / b if b else 9.99, "win": (p > 0).mean(),
            "dd": (eq.cummax() - eq).max(), "y26": x[x.day >= "2026"].usd.sum(), "h1": x[x.day < "2026"].usd.sum()}


def main():
    X = features(fg.build_days())
    tr, va = X[X.day <= fg.TRAIN_END], X[(X.day > fg.TRAIN_END) & (X.day <= fg.VAL_END)]
    L = ["# H-ORFILT: فلاتر كسر الافتتاح — نتائج آلية", "",
         f"- صفقات S2 بالنقاط الخام: تدريب {len(tr)} (متوسط {tr.gross.mean():+.2f})، تحقق 2024 {len(va)} (متوسط {va.gross.mean():+.2f}).", "",
         "## الاختيار بالنقاط (2019–2024)", "", "| الفلتر | تدريب: نسبة الصفقات | تدريب: المتوسط | تحقق: المتوسط | مقبول؟ |", "|---|---|---|---|---|"]
    acc = []
    for f in "WGTVEP":
        a, b = tr[tr[f] == 1], va[va[f] == 1]
        ok = f != "P" and a.gross.mean() > tr.gross.mean() and b.gross.mean() > va.gross.mean() and len(a) >= 0.4 * len(tr)
        if ok:
            acc.append(f)
        L.append(f"| {f} {NAMES[f]} | {len(a) / len(tr):.0%} | {a.gross.mean():+.2f} | {b.gross.mean():+.2f} | {'✅' if ok else ('وصفي' if f == 'P' else '❌')} |")
    # التأكيد بالعقود الحقيقية
    V = pd.read_csv(os.path.join(vh.DATA, "vehicle_trades.csv"))
    V = V[(V.sig == "S2") & (V.veh == "V1")].copy()
    V["usd"] = ((V.exit * (1 - vh.HS) - vh.COMM) - (V.entry * (1 + vh.HS) + vh.COMM)) * 100
    R = V.merge(X, on=["day", "d"], how="left")
    base = real_stats(R)
    L += ["", f"المقبولة: {', '.join(acc) or 'لا شيء'}", "", "## التأكيد بالعقود الحقيقية (S2V1، 6/2024 → 11/2026)", "",
          "| النسخة | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | أقصى تراجع $ | 6/2024–2025 | 2026 | أفضل؟ |", "|---|---|---|---|---|---|---|---|---|---|"]

    def row(name, s, judge=True):
        ok = judge and s["pf"] >= 1.3 and s["dd"] < base["dd"] and s["y26"] > 0
        return (f"| {name} | {s['n']} | {s['net']:+,.0f} | {s['avg']:+,.0f} | {s['pf']:.2f} | {s['win']:.0%} | {s['dd']:,.0f} | "
                f"{s['h1']:+,.0f} | {s['y26']:+,.0f} | {'✅' if ok else ('—' if not judge else '❌')} |")
    L.append(row("S2V1 كما هي", base, judge=False))
    sets = ([("كل المقبولة " + "+".join(acc), acc)] if len(acc) > 1 else []) + [(f"{f} {NAMES[f]}", [f]) for f in acc]
    for name, fs in sets:
        m = np.ones(len(R), bool)
        for f in fs:
            m &= R[f].fillna(0).to_numpy() == 1
        s = real_stats(R[m])
        if s:
            L.append(row(name, s))
    L += ["", "### وصفي (لا يُحكم)", ""]
    for f in "WGTVEP":
        if f in acc:
            continue
        s = real_stats(R[R[f].fillna(0) == 1])
        if s:
            L.append(row(f"{f} {NAMES[f]}", s, judge=False))
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
