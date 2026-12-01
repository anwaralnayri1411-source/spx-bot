#!/usr/bin/env python3
"""H-NARROW (مسجّل مسبقاً في CLAUDE.md 1/12/2026، فكرة المستخدم): وضع النطاق الضيق + الدمج مع اتجاه v9. قراءة فقط.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/narrow.py
"""
import itertools
import os
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import forge as fg  # noqa: E402

OUT = os.path.join(HERE, "narrow_results.md")
M = fg.M


def fN(W, x, a, tgtk, b, fam="N"):
    def r(D, i, ctx):
        e = D["end"][i]
        if e < M(10, 0) or e > M(15, 15) or i < W or ctx["n"].get(fam, 0) >= 3 or not (D["adx"][i] < a):
            return None
        hi, lo = D["h"][i - W:i].max(), D["l"][i - W:i].min()
        R = hi - lo
        c = D["c"][i]
        if R <= 0 or R / c * 100 > x:
            return None
        if D["l"][i] <= lo + 0.15 * R and c > lo and c > D["o"][i]:
            d, stop, tgt = 1, lo - b, ((hi + lo) / 2 if tgtk == "mid" else hi)
        elif D["h"][i] >= hi - 0.15 * R and c < hi and c < D["o"][i]:
            d, stop, tgt = -1, hi + b, ((hi + lo) / 2 if tgtk == "mid" else lo)
        else:
            return None
        if d * (tgt - c) < 2 or d * (c - stop) <= 0:
            return None
        return fg.Pos(d, c, i, stop, tgt, None, e + 45, fam)
    return r


S1 = (4, 25, (M(9, 45), M(15, 0)), 2, (14, 34, None))
GRID = [(f"N W{w * 5} x{x} adx<{a} tgt-{t} b{b}", (w, x, a, t, b))
        for w, x, a, t, b in itertools.product((6, 12), (0.25, 0.35, 0.5), (20, 25), ("mid", "far"), (2, 4))]
DAYS = None


def init(days):
    global DAYS
    DAYS = days


def evaluate(job):
    name, kind, args = job
    if kind == "S1":
        rules = [fg.f1(*S1)]
    elif kind == "N":
        rules = [fN(*args)]
    else:
        rules = [fg.f1(*S1), fN(*args, fam="CN")]
    rows = []
    for D in DAYS:
        for pts, fam in fg.run_day(D, rules):
            rows.append((D["day"], pts))
    return name, rows


def line(s):
    return f"{s['n']} | {s['net']:+,.0f} | {s['avg']:+.2f} | {s['pf']:.2f} | {s['win']:.0%} | {s['dd']:,.0f} | {s['worst']:+,.0f}"


def daily(rows):
    return pd.Series([r[1] for r in rows], index=[r[0] for r in rows]).groupby(level=0).sum()


def main():
    days = fg.build_days()
    jobs = [("S1", "S1", None)] + [(n, "N", a) for n, a in GRID]
    with Pool(2, initializer=init, initargs=(days,)) as pool:
        res = dict(pool.map(evaluate, jobs, chunksize=2))
    S = {n: [fg.stats(x) for x in fg.split(rows)] for n, rows in res.items()}
    ok = sorted([n for n, _ in GRID if S[n][0]["n"] >= fg.MIN_TRADES], key=lambda n: S[n][0]["avg"], reverse=True)
    pick = next((n for n in ok if S[n][1]["net"] > 0), None)
    L = ["# H-NARROW: وضع النطاق الضيق — نتائج آلية", "",
         f"- {len(days)} يوماً. نقاط SPX بعد خصم {fg.COST:g} + {fg.THETA:g}/ساعة. {len(GRID)} تركيبة N.", "",
         "## أفضل 8 في التدريب", "", "| التركيبة | المرحلة | صفقات | الصافي | متوسط | عامل الربح | رابحة | أقصى تراجع | أسوأ يوم |",
         "|---|---|---|---|---|---|---|---|---|"]
    for n in ["S1"] + ok[:8]:
        L.append(f"| {n} | تدريب | {line(S[n][0])} |")
        L.append(f"| ↳ | تحقق 2024 | {line(S[n][1])} |")
    pos = sum(S[n][0]["avg"] > 0 for n in ok)
    L += ["", f"- {pos} من {len(ok)} تركيبة N (≥{fg.MIN_TRADES} صفقة) موجبة المتوسط في التدريب."]
    # المتوسط الخام (بلا تكلفة) وصفاً
    L += ["", "## الحكم المسجّل مسبقاً", ""]
    if not pick:
        L.append("لا تركيبة N موجبة في التحقق بين المرتبة في التدريب → **N ليس قوياً** ❌")
        best = ok[0] if ok else None
    else:
        best = pick
        te = fg.split(res[pick])[2]
        s = fg.stats(te)
        y25, y26 = sum(r[1] for r in te if r[0] < "2026"), sum(r[1] for r in te if r[0] >= "2026")
        strong = s["net"] > 0 and s["pf"] >= 1.2 and y25 > 0 and y26 > 0
        L.append(f"المختار: **{pick}**؛ الاختبار: {line(s)}؛ 2025 {y25:+,.0f}، 2026 {y26:+,.0f} → " + ("**قوي** ✅" if strong else "**ليس قوياً** ❌"))
    if best:
        args = dict(GRID)[best]
        with Pool(1, initializer=init, initargs=(days,)) as pool:
            name, rows = pool.apply(evaluate, (("C " + best, "C", args),))
        sc = [fg.stats(x) for x in fg.split(rows)]
        L += ["", f"## الدمج C = S1 + [{best}]", "", "| المرحلة | صفقات | الصافي | متوسط | عامل الربح | رابحة | أقصى تراجع | أسوأ يوم |",
              "|---|---|---|---|---|---|---|---|"]
        for lab, s in zip(("تدريب", "تحقق", "اختبار"), sc):
            L.append(f"| {lab} | {line(s)} |")
        a, n = daily(res["S1"]), daily(res[best])
        j = pd.concat([a, n], axis=1).fillna(0)
        j.columns = ["S1", "N"]
        lose = j[j.S1 < 0]
        L += ["", "## هل يعوّض النطاق أيام خسارة الاتجاه؟ (وصفي، كل السنوات)", "",
              f"- الارتباط اليومي بين S1 وN: {j.S1.corr(j.N):+.2f}.",
              f"- في {len(lose)} يوماً خسر فيها S1 ({lose.S1.sum():+,.0f} نقطة): N {lose.N.sum():+,.0f} نقطة "
              f"(ربح في {(lose.N > 0).sum()} وخسر في {(lose.N < 0).sum()}).",
              f"- في أيام ربح S1: N {j[j.S1 > 0].N.sum():+,.0f} نقطة."]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
