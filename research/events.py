#!/usr/bin/env python3
"""H-EVENT (مسجّل مسبقاً في CLAUDE.md 2/12/2026): أيام الأحداث وتأثيرات التقويم على SPY. لا يستدعي Alpaca.
يحتاج catalog_trades.csv وcatalog2_trades.csv.
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/events.py
"""
import os
import sys
from datetime import date

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import levels_study as ls  # noqa: E402
from fomc_study import FOMC  # noqa: E402

OUT = os.path.join(HERE, "events_results.md")


def tags(days):
    F = set(FOMC)
    T = {}
    for i, d in enumerate(days):
        z = date.fromisoformat(d)
        t = set()
        if d in F:
            t.add("يوم الفيدرالي")
        if i and days[i - 1] in F:
            t.add("بعد الفيدرالي")
        if z.weekday() == 4 and z.day <= 7:
            t.add("يوم الوظائف")
        if z.weekday() == 4 and 15 <= z.day <= 21:
            t.add("جمعة انتهاء العقود")
        if i + 1 < len(days) and days[i + 1][:7] != d[:7]:
            t.add("آخر يوم في الشهر")
        if i and days[i - 1][:7] != d[:7]:
            t.add("أول يوم في الشهر")
        t.add({0: "الاثنين", 4: "الجمعة"}.get(z.weekday(), ""))
        t.discard("")
        T[d] = t
    return T


def main():
    D = cat.load_days()
    days = sorted(D)
    st = cat.st
    E = {"E1": [], "E2": [], "E3": [], "E3b": []}
    for i in range(1, len(days)):
        d, p = days[i], days[i - 1]
        E["E3"].append((d, D[d][0, 0] / D[p][77, 3] - 1 - cat.COST))
        E["E3b"].append((d, D[d][77, 3] / D[d][0, 0] - 1 - cat.COST))
        if d in FOMC:
            E["E1"].append((d, D[d][53, 3] / D[p][77, 3] - 1 - cat.COST))
        if i + 3 < len(days) and days[i + 1][:7] != d[:7]:
            E["E2"].append((d, D[days[i + 3]][77, 3] / D[d][77, 3] - 1 - cat.COST))
    names = {"E1": "انجراف ما قبل الفيدرالي (Lucca–Moench)", "E2": "بداية الشهر (Lakonishok–Smidt)", "E3": "العائد الليلي (إغلاق ← افتتاح)",
             "E3b": "مقارنة: العائد النهاري (افتتاح ← إغلاق)"}
    L = ["# H-EVENT: أيام الأحداث وتأثيرات التقويم — نتائج آلية", "", "## أ) تأثيرات التقويم المنشورة", "",
         "| التأثير | 2019–23: صفقات / فوز / عامل / المجموع | 2024–26: صفقات / فوز / عامل / المجموع | الحكم |", "|---|---|---|---|"]
    for k, v in E.items():
        x = pd.DataFrame(v, columns=["day", "ret"])
        a, b = st(x[x.day < "2024"].ret), st(x[x.day >= "2024"].ret)
        ok = k != "E3b" and a["pf"] >= 1.2 and b["pf"] >= 1.2
        L.append(f"| {k} {names[k]} | {a['n']} / {a['win']:.0%} / {a['pf']:.2f} / {a['tot'] * 100:+.1f}% | "
                 f"{b['n']} / {b['win']:.0%} / {b['pf']:.2f} / {b['tot'] * 100:+.1f}% | {'تصمد ✅' if ok else '—'} |")
    T = tags(days)
    base = os.path.dirname(ls.DATA)
    A = pd.concat([pd.read_csv(os.path.join(base, f)) for f in ("catalog_trades.csv", "catalog2_trades.csv")], ignore_index=True)
    A["yr"] = A.day.str[:4]
    bs = [f"S{i}" for i in range(1, 21)]
    inv = A[A.s.isin(bs)].copy()
    inv["ret"] = -inv.ret - 2 * cat.COST
    inv["s"] = inv.s + "م"
    A = pd.concat([A, inv], ignore_index=True)
    kinds = ["يوم الفيدرالي", "بعد الفيدرالي", "يوم الوظائف", "جمعة انتهاء العقود", "آخر يوم في الشهر", "أول يوم في الشهر", "الاثنين", "الجمعة"]
    L += ["", "## ب) أزواج (استراتيجية × نوع يوم) تصمد بالشروط", "",
          "| نوع اليوم | الاستراتيجية | 2019–21 عامل (n) | 2022–23 عامل (n) | 2024–26 عامل (n) | فوز 2024–26 | نقاط SPX 2024–26 |", "|---|---|---|---|---|---|---|"]
    found = 0
    for kd in kinds:
        sel = A[A.day.map(lambda d: kd in T.get(d, ()))]
        for s, x in sel.groupby("s"):
            p1, p2, p3 = st(x[x.yr <= "2021"].ret), st(x[(x.yr >= "2022") & (x.yr <= "2023")].ret), st(x[x.yr >= "2024"].ret)
            if min(p1["n"], p2["n"], p3["n"]) >= 15 and min(p1["pf"], p2["pf"], p3["pf"]) >= 1.2:
                found += 1
                L.append(f"| {kd} | {s} | {p1['pf']:.2f} ({p1['n']}) | {p2['pf']:.2f} ({p2['n']}) | {p3['pf']:.2f} ({p3['n']}) | {p3['win']:.0%} | {p3['avg'] * 6800:+.1f} |")
    n_tests = sum(A[A.day.map(lambda d: kd in T.get(d, ()))].s.nunique() for kd in kinds)
    L += ["", f"- أزواج صامدة: {found} من {n_tests} اختباراً (بالصدفة وحدها يُتوقع بعضها)."]
    L += ["", "## ج) وصفي: حركة SPY في كل نوع يوم (متوسط المدى % ومتوسط |افتتاح←إغلاق| %)", "", "| نوع اليوم | أيام | المدى | الحركة | نسبة الأيام الصاعدة |", "|---|---|---|---|---|"]
    for kd in kinds + ["كل الأيام"]:
        ds = [d for d in days if kd == "كل الأيام" or kd in T[d]]
        rg = [(D[d][:, 1].max() - D[d][:, 2].min()) / D[d][0, 0] for d in ds]
        mv = [D[d][77, 3] / D[d][0, 0] - 1 for d in ds]
        L.append(f"| {kd} | {len(ds)} | {sum(rg) / len(rg) * 100:.2f}% | {sum(map(abs, mv)) / len(mv) * 100:.2f}% | {sum(m > 0 for m in mv) / len(mv):.0%} |")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
