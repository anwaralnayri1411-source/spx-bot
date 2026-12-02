#!/usr/bin/env python3
"""H-DAILY (مسجّل مسبقاً في CLAUDE.md 2/12/2026): تأثيرات يومية منشورة على SPY. لا يستدعي Alpaca.
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/daily.py
"""
import os
import sys
from datetime import date

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import levels_study as ls  # noqa: E402

OUT = os.path.join(HERE, "daily_results.md")
NAMES = {"D1": "IBS<0.2 شراء", "D1s": "IBS>0.8 بيع", "D2": "3 إغلاقات هابطة شراء", "D3": "ما قبل العطلة شراء",
         "D4": "أسبوع انتهاء العقود شراء", "D4b": "الأسبوع بعده بيع", "D5": "ليلي بعد يوم هبوط >1%",
         "D6": "استمرار نفس نصف الساعة", "D7": "الاثنين بعد جمعة هابطة بيع"}


def calendar():
    t = ls.load(ls.DATA).t
    return sorted(set(t.dt.strftime("%Y-%m-%d")))


def main():
    D = cat.load_days()
    days = sorted(D)
    cal = calendar()
    nxt = {cal[i]: cal[i + 1] for i in range(len(cal) - 1)}
    C = cat.COST
    o = {d: D[d][0, 0] for d in days}
    c = {d: D[d][77, 3] for d in days}
    T = []  # (sig, variant, day, ret)

    def add(s, d, prev, side):
        T.append((s, "cc", d, side * (c[d] / c[prev] - 1) - C))
        T.append((s, "oc", d, side * (c[d] / o[d] - 1) - C))

    for i in range(4, len(days)):
        d, p = days[i], days[i - 1]
        if nxt.get(p) != d:  # يوم ناقص بينهما (نصف جلسة) — تُتجاهل الإشارات اليومية
            continue
        a = D[p]
        hi, lo = a[:, 1].max(), a[:, 2].min()
        ibs = (c[p] - lo) / (hi - lo) if hi > lo else 0.5
        if ibs < 0.2:
            add("D1", d, p, 1)
        if ibs > 0.8:
            add("D1s", d, p, -1)
        p3 = days[i - 4:i]
        if all(nxt.get(p3[j]) == p3[j + 1] for j in range(3)) and all(c[p3[j + 1]] < c[p3[j]] for j in range(3)):
            add("D2", d, p, 1)
        z = date.fromisoformat(d)
        nd = nxt.get(d)
        if nd and np.busday_offset(d, 1, roll="forward") < np.datetime64(nd):
            add("D3", d, p, 1)
        fri = z + pd.Timedelta(days=4 - z.weekday())
        if fri.weekday() == 4 and 15 <= fri.day <= 21:
            add("D4", d, p, 1)
        lf = z - pd.Timedelta(days=z.weekday() + 3)
        if 15 <= lf.day <= 21:
            add("D4b", d, p, -1)
        if c[p] / o[p] - 1 < -0.01:
            T.append(("D5", "on", d, o[d] / c[p] - 1 - C))
        if z.weekday() == 0 and i >= 2 and date.fromisoformat(p).weekday() == 4 and c[p] < c[days[i - 2]]:
            add("D7", d, p, -1)
    for i in range(5, len(days)):
        d = days[i]
        for j in range(13):
            k0, k1 = 6 * j, 6 * j + 5
            past = [D[z][k1, 3] / (D[z][k0 - 1, 3] if k0 else D[z][0, 0]) - 1 for z in days[i - 5:i]]
            s = np.sign(np.mean(past))
            if s:
                b = D[d][k0 - 1, 3] if k0 else D[d][0, 0]
                T.append(("D6", "30m", d, s * (D[d][k1, 3] / b - 1) - C))
    R = pd.DataFrame(T, columns=["s", "v", "day", "ret"])
    R.to_csv(os.path.join(os.path.dirname(ls.DATA), "daily_trades.csv"), index=False)
    L = ["# H-DAILY: تأثيرات يومية منشورة على SPY — نتائج آلية", "",
         "- cc = إغلاق أمس←إغلاق اليوم، oc = افتتاح←إغلاق اليوم (الأهم لعقود اليوم)، on = ليلي، 30m = نصف ساعة. النقاط = متوسط × 6800.", "",
         "| الإشارة | النسخة | 2019–23: صفقات / فوز / عامل / متوسط نقاط | 2024–26: صفقات / فوز / عامل / متوسط نقاط | الحكم |", "|---|---|---|---|---|"]
    for (s, v), x in R.groupby(["s", "v"], sort=False):
        a, b = cat.st(x[x.day < "2024"].ret), cat.st(x[x.day >= "2024"].ret)
        ok = min(a["n"], b["n"]) >= 30 and a["pf"] >= 1.2 and b["pf"] >= 1.2
        L.append(f"| {s} {NAMES[s]} | {v} | {a['n']} / {a['win']:.0%} / {a['pf']:.2f} / {a['avg'] * 6800:+.1f} | "
                 f"{b['n']} / {b['win']:.0%} / {b['pf']:.2f} / {b['avg'] * 6800:+.1f} | {'تصمد ✅' if ok else '—'} |")
    base = [c[days[i]] / o[days[i]] - 1 for i in range(len(days))]
    L += ["", f"- مرجع: متوسط افتتاح←إغلاق لكل الأيام {np.mean(base) * 6800:+.1f} نقطة، صاعدة {np.mean(np.array(base) > 0):.0%}."]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
