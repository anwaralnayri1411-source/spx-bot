#!/usr/bin/env python3
"""H-QIMA (مسجّل مسبقاً في CLAUDE.md 3/12/2026): قواعد قناة @qimatrade.01 على SPY 5د. لا يستدعي Alpaca.
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/qima.py
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402

OUT = os.path.join(HERE, "qima_results.md")
LAST_IN, LAST = 65, 76  # آخر دخول 15:00، خروج إغلاق شمعة 15:50–15:55
NAMES = {"Q1": "الشمعة اليومية + 50%", "Q2": "شمعة الـ15 الأولى + FVG", "Q3": "CRT ساعة", "Q5": "سحب + IFVG", "Q7": "بين بار كاذب الكسر"}


def sim(a, s, e, d, stop, tg):
    """من الشمعة s بعد الدخول بسعر e. tg = [(نسبة، سعر)]. يعيد (عائد %, R)."""
    risk = abs(e - stop)
    if risk <= 0:
        return None
    left, ret = 1.0, 0.0
    tg = list(tg)
    for k in range(s, LAST + 1):
        h, lo = a[k, 1], a[k, 2]
        if (d > 0 and lo <= stop) or (d < 0 and h >= stop):
            ret += left * d * (stop - e)
            left = 0
            break
        while tg and ((d > 0 and h >= tg[0][1]) or (d < 0 and lo <= tg[0][1])):
            f, p = tg.pop(0)
            ret += f * d * (p - e)
            left -= f
        if left <= 1e-9:
            break
    if left > 1e-9:
        ret += left * d * (a[LAST, 3] - e)
    return ret / e - cat.COST, ret / risk


def limit_fill(a, s, px, d):
    for k in range(s, min(s + 12, LAST_IN + 1)):
        if (d > 0 and a[k, 2] <= px) or (d < 0 and a[k, 1] >= px):
            return k
    return None


def q1(a, P):
    ph, pl = P[:, 1].max(), P[:, 2].min()
    mid = (ph + pl) / 2
    cross, side = 0, None
    for i in range(LAST_IN // 3):
        b = a[3 * i:3 * i + 3]
        o, h, lo, c = b[0, 0], b[:, 1].max(), b[:, 2].min(), b[-1, 3]
        s = 1 if c > mid else -1
        cross += side is not None and s != side
        side = s
        if cross >= 2:
            return None
        k = 3 * i + 2
        if o > mid and h > ph and mid < c < ph:
            return -1, k, c, a[:k + 1, 1].max(), [(0.5, mid), (0.5, pl)]
        if o < mid and lo < pl and pl < c < mid:
            return 1, k, c, a[:k + 1, 2].min(), [(0.5, mid), (0.5, ph)]
    return None


def q2(a, P):
    hi, lo = a[:3, 1].max(), a[:3, 2].min()
    for k in range(4, LAST_IN):
        if a[k - 1, 3] > hi and a[k, 2] > a[k - 2, 1]:
            e, st = a[k, 2], a[k - 2, 2]
            f = limit_fill(a, k + 1, e, 1)
            return (1, f, e, st, [(1, e + 2 * (e - st))]) if f is not None else None
        if a[k - 1, 3] < lo and a[k, 1] < a[k - 2, 2]:
            e, st = a[k, 1], a[k - 2, 1]
            f = limit_fill(a, k + 1, e, -1)
            return (-1, f, e, st, [(1, e - 2 * (st - e))]) if f is not None else None
    return None


def q3(a, P):
    H = [a[12 * i:12 * i + 12] for i in range(6)]
    H = [(x[:, 1].max(), x[:, 2].min(), x[-1, 3]) for x in H]
    for t in range(1, 6):
        k = 12 * t + 11
        if k > LAST_IN:
            break
        (ph, pl, _), (h, lo, c) = H[t - 1], H[t]
        if h > ph and pl < c < ph and lo >= pl:
            return -1, k, c, h, [(1, pl)]
        if lo < pl and pl < c < ph and h <= ph:
            return 1, k, c, lo, [(1, ph)]
    return None


def q5(a, P):
    for k in range(8, LAST_IN):
        for d in (1, -1):
            run = a[:k - 5, 2].min() if d > 0 else a[:k - 5, 1].max()
            sw = a[k - 5:k + 1, 2].min() if d > 0 else a[k - 5:k + 1, 1].max()
            if (d > 0 and sw >= run) or (d < 0 and sw <= run):
                continue
            for j in range(k - 4, k):
                if d > 0 and a[j, 1] < a[j - 2, 2] and a[k, 3] > a[j - 2, 2] and a[k - 1, 3] <= a[j - 2, 2]:
                    e = a[j - 2, 2]
                    f = limit_fill(a, k + 1, e, 1)
                    return (1, f, e, sw, [(1, e + 3 * (e - sw))]) if f is not None else None
                if d < 0 and a[j, 2] > a[j - 2, 1] and a[k, 3] < a[j - 2, 1] and a[k - 1, 3] >= a[j - 2, 1]:
                    e = a[j - 2, 1]
                    f = limit_fill(a, k + 1, e, -1)
                    return (-1, f, e, sw, [(1, e - 3 * (sw - e))]) if f is not None else None
    return None


def q7(a, P):
    for k in range(12, LAST_IN):
        o, h, lo, c = a[k, :4]
        body = abs(c - o)
        rg = h - lo
        if rg <= 0:
            continue
        L, Hh = a[k - 12:k, 2].min(), a[k - 12:k, 1].max()
        if min(o, c) - lo >= 2 * max(body, 1e-9) and min(o, c) >= lo + 2 * rg / 3 and lo < L < c:
            e = a[k + 1, 0]
            return 1, k + 1, e, lo, [(1, e + 2 * (e - lo))]
        if h - max(o, c) >= 2 * max(body, 1e-9) and max(o, c) <= h - 2 * rg / 3 and c < Hh < h:
            e = a[k + 1, 0]
            return -1, k + 1, e, h, [(1, e - 2 * (h - e))]
    return None


RULES = {"Q1": q1, "Q2": q2, "Q3": q3, "Q5": q5, "Q7": q7}


def main():
    D = cat.load_days()
    days = sorted(D)
    T = []
    for i in range(1, len(days)):
        d, a, P = days[i], D[days[i]], D[days[i - 1]]
        for q, fn in RULES.items():
            v = fn(a, P)
            if not v:
                continue
            dr, k, e, st, tg = v
            s = k + 1 if fn in (q1, q3) else k  # دخول بإغلاق k ← الفحص من التالية؛ المحدد/الافتتاح ← نفس الشمعة
            r = sim(a, s, e, dr, st, tg)
            # العكس: نفس الدخول بالجهة المعاكسة، وقف وهدف بنفس المسافة
            risk = abs(e - st)
            ri = sim(a, s, e, -dr, e + dr * risk, [(1, e - dr * risk * 2)])
            if r:
                T.append({"q": q, "day": d, "ret": r[0], "R": r[1], "inv": ri[0] if ri else np.nan})
    R = pd.DataFrame(T)
    L = ["# H-QIMA: قواعد قناة @qimatrade.01 على SPY 5د — نتائج آلية", "",
         "| القاعدة | 2019–23: صفقات / فوز / عامل / متوسط R / نقاط | 2024–26: صفقات / فوز / عامل / متوسط R / نقاط | العكس عامل 19–23 / 24–26 | الحكم |",
         "|---|---|---|---|---|"]
    for q in RULES:
        x = R[R.q == q]
        a, b = x[x.day < "2024"], x[x.day >= "2024"]
        sa, sb = cat.st(a.ret), cat.st(b.ret)
        ia, ib = cat.st(a.inv.dropna()), cat.st(b.inv.dropna())
        ok = min(sa["n"], sb["n"]) >= 30 and sa["pf"] >= 1.2 and sb["pf"] >= 1.2 and sa["pf"] > ia["pf"] and sb["pf"] > ib["pf"]
        f = lambda s, y: f"{s['n']} / {s['win']:.0%} / {s['pf']:.2f} / {y.R.mean():+.2f} / {s['avg'] * 6800:+.1f}"  # noqa: E731
        L.append(f"| {q} {NAMES[q]} | {f(sa, a)} | {f(sb, b)} | {ia['pf']:.2f} / {ib['pf']:.2f} | {'تصمد ✅' if ok else '❌'} |")
    L += ["", "- النقاط = متوسط العائد × 6800 (تقريب نقاط SPX). العكس: نفس لحظة الدخول بالجهة المعاكسة، وقف 1R وهدف 2R."]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
