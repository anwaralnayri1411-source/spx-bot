#!/usr/bin/env python3
"""H-RANGEBOX (مسجّل في CLAUDE.md 8/12/2026 قبل الحساب): صندوق آخر الجلسات ومستوياته الصغيرة.

س1: هل يبقى مدى اليوم داخل صندوق آخر N جلسات أكثر من صندوق عشوائي بالعرض نفسه؟
س2: هل ترتد المستويات الصغيرة داخل الصندوق (≥1.0$ قبل اختراق 0.5$ خلال 60د) أكثر من مستويات عشوائية؟
س3: كسر الصندوق بإغلاق 15د: استمرار أم عودة؟
س4: صفقات س2 بعقد ATM لليوم (بلاك-شولز): هل متوسط العائد موجب؟
تشغيل على الخادم: python research/range_box.py [--out مسار]
"""
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OUT = os.path.join(HERE, "range_box_results.md")
NS, KINDS = (2, 3, 5), ("hl", "cl")
R_UP, S_DN, HOLD = 1.0, 0.5, 12          # ارتداد 1$ قبل اختراق 0.5$ خلال 12 شمعة (60د)
ROUND = 2.5                              # أرقام دائرية كل 2.5$ (25 نقطة SPX)
FROM_BAR = 6                             # بعد 10:00
H_SPREAD, MIN_PRICE, SESSION_MIN = 0.015, 0.02, 390
YEAR_MIN = 252 * SESSION_MIN
SEED = 7


def box(prev, n, kind):
    """(أدنى، أعلى) الصندوق من قائمة مصفوفات آخر n جلسات (o,h,l,c,v)."""
    if kind == "hl":
        return min(a[:, 2].min() for a in prev), max(a[:, 1].max() for a in prev)
    cl = [a[-1, 3] for a in prev]
    return min(cl), max(cl)


def inside_all_day(a, lo, hi):
    return a[:, 2].min() >= lo and a[:, 1].max() <= hi


def minor_levels(a, prev1, lo, hi):
    """المستويات الصغيرة داخل الصندوق (بلا تكرار متقارب < 0.2$)."""
    lv = [prev1[-1, 3], prev1[:, 1].max(), prev1[:, 2].min(), a[:6, 1].max(), a[:6, 2].min()]
    k = math.ceil(lo / ROUND)
    while k * ROUND < hi:
        lv.append(k * ROUND)
        k += 1
    out = []
    for x in sorted(lv):
        if lo < x < hi and all(abs(x - y) >= 0.2 for y in out):
            out.append(float(x))
    return out


def touches(a, levels):
    """أول لمس لكل مستوى بعد 10:00 قادماً من جهته: [(فهرس الشمعة، المستوى، 1 دعم / -1 مقاومة)]."""
    ev = []
    for L in levels:
        for i in range(FROM_BAR, len(a) - 1):
            pc = a[i - 1, 3]
            if pc > L and a[i, 2] <= L:
                ev.append((i, L, 1))
                break
            if pc < L and a[i, 1] >= L:
                ev.append((i, L, -1))
                break
    return ev


def outcome(a, i, L, d):
    """(نجح؟، فهرس الخروج، سعر الخروج). نجح = ارتداد R_UP قبل اختراق S_DN خلال HOLD شمعة."""
    if (d == 1 and a[i, 2] <= L - S_DN) or (d == -1 and a[i, 1] >= L + S_DN):
        return False, i, L - d * S_DN
    for j in range(i + 1, min(i + 1 + HOLD, len(a))):
        if (d == 1 and a[j, 2] <= L - S_DN) or (d == -1 and a[j, 1] >= L + S_DN):
            return False, j, L - d * S_DN
        if (d == 1 and a[j, 1] >= L + R_UP) or (d == -1 and a[j, 2] <= L - R_UP):
            return True, j, L + d * R_UP
    j = min(i + HOLD, len(a) - 1)
    return None, j, a[j, 3]


def ncdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs(S, K, T, sig, call):
    T = max(T, 1e-9)
    d1 = (math.log(S / K) + 0.5 * sig * sig * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    c = S * ncdf(d1) - K * ncdf(d2)
    return c if call else c - S + K


def opt_ret(L, d, i, j, px, sig):
    """عائد عقد ATM لليوم: دخول عند إغلاق شمعة اللمس بسعر المستوى، خروج عند الشمعة j بسعر px."""
    call = d == 1
    K = round(L)
    t0 = (SESSION_MIN - 5 * (i + 1)) / YEAR_MIN
    t1 = (SESSION_MIN - 5 * (j + 1)) / YEAR_MIN
    p0 = max(bs(L, K, t0, sig, call), MIN_PRICE)
    p1 = max(bs(px, K, max(t1, 1e-7), sig, call), 0.0)
    return p1 * (1 - H_SPREAD) / (p0 * (1 + H_SPREAD)) - 1


def run(days, D, vix):
    rng = np.random.default_rng(SEED)
    res = {}
    for n in NS:
        for kind in KINDS:
            q1 = []          # (سنة، داخل حقيقي، داخل عشوائي)
            q2 = []          # (سنة، حقيقي/عشوائي، نجح، عائد×0.8، عائد×1.0)
            q3 = []
            for t in range(n, len(days)):
                a = D[days[t]]
                prev = [D[days[t - k]] for k in range(n, 0, -1)]
                lo, hi = box(prev, n, kind)
                o = a[0, 0]
                if not (lo < o < hi) or hi - lo < 0.5:
                    continue
                y = days[t][:4]
                W = hi - lo
                u = rng.uniform()
                rlo = o - u * W
                q1.append((y, inside_all_day(a, lo, hi), inside_all_day(a, rlo, rlo + W)))
                sig = vix.get(days[t])
                lv = minor_levels(a, prev[-1], lo, hi)
                rnd = sorted(rng.uniform(lo, hi, size=len(lv))) if lv else []
                for tag, levels in (("real", lv), ("rand", rnd)):
                    for i, L, d in touches(a, levels):
                        ok, j, px = outcome(a, i, L, d)
                        r8 = r10 = np.nan
                        if sig and sig > 0:
                            r8 = opt_ret(L, d, i, j, px, sig / 100 * 0.8)
                            r10 = opt_ret(L, d, i, j, px, sig / 100)
                        q2.append((y, tag, ok is True, r8, r10))
                for i in range(FROM_BAR + 2, len(a) - 3, 3):        # شموع 15د: كل 3 شموع 5د
                    c15 = a[i, 3]
                    if c15 > hi or c15 < lo:
                        d = 1 if c15 > hi else -1
                        edge = hi if d == 1 else lo
                        ok = None
                        for j in range(i + 1, min(i + 1 + HOLD, len(a))):
                            if (d == 1 and a[j, 3] < edge) or (d == -1 and a[j, 3] > edge):
                                ok = False
                                break
                            if (d == 1 and a[j, 1] >= c15 + R_UP) or (d == -1 and a[j, 2] <= c15 - R_UP):
                                ok = True
                                break
                        q3.append((y, ok))
                        break
            res[(n, kind)] = (pd.DataFrame(q1, columns=["y", "real", "rand"]),
                              pd.DataFrame(q2, columns=["y", "tag", "ok", "r8", "r10"]),
                              pd.DataFrame(q3, columns=["y", "ok"]))
    return res


def report(res, days):
    L = ["# صندوق التذبذب (H-RANGEBOX) — نتائج آلية", "",
         f"- البيانات: {len(days)} يوماً SPY 5د ({days[0]} … {days[-1]}). النقاط بمقياس SPY (×10 ≈ SPX).",
         f"- س2: ارتداد ≥ {R_UP}$ قبل اختراق {S_DN}$ خلال 60د، أول لمس لكل مستوى بعد 10:00. س4: عقد ATM لليوم، فرق {H_SPREAD:.1%}.", ""]
    L += ["## س1: هل يبقى اليوم داخل الصندوق؟ (أيام الافتتاح داخله)", "",
          "| الصندوق | الأيام | داخله كل اليوم | عشوائي بالعرض نفسه | الفرق | النصف الأول | النصف الثاني |", "|---|---|---|---|---|---|---|"]
    for (n, kind), (q1, q2, q3) in res.items():
        if q1.empty:
            continue
        h = len(q1) // 2
        f = lambda x: (x["real"].mean() - x["rand"].mean()) * 100  # noqa: E731
        L.append(f"| {n} جلسات {kind} | {len(q1)} | {q1.real.mean():.1%} | {q1.rand.mean():.1%} | {f(q1):+.1f} | {f(q1.iloc[:h]):+.1f} | {f(q1.iloc[h:]):+.1f} |")
    L += ["", "## س2 وس4: المستويات الصغيرة داخل الصندوق", "",
          "| الصندوق | لمسات حقيقية | ارتداد حقيقي | ارتداد عشوائي | الفرق | سنوات متفوقة | عائد العقد ×0.8 حقيقي | عشوائي | ×1.0 حقيقي |",
          "|---|---|---|---|---|---|---|---|---|"]
    for (n, kind), (q1, q2, q3) in res.items():
        r, x = q2[q2.tag == "real"], q2[q2.tag == "rand"]
        if r.empty or x.empty:
            continue
        yrs = [(y, r[r.y == y].ok.mean() - x[x.y == y].ok.mean()) for y in sorted(r.y.unique()) if len(x[x.y == y])]
        win = sum(1 for _, v in yrs if v > 0)
        L.append(f"| {n} جلسات {kind} | {len(r)} | {r.ok.mean():.1%} | {x.ok.mean():.1%} | {(r.ok.mean() - x.ok.mean()) * 100:+.1f} | "
                 f"{win}/{len(yrs)} | {r.r8.mean():+.1%} | {x.r8.mean():+.1%} | {r.r10.mean():+.1%} |")
    L += ["", "## س3: كسر الصندوق بإغلاق 15د (للمعلومة)", "", "| الصندوق | كسور | استمر 1$ | عاد للداخل | لا هذا ولا ذاك |", "|---|---|---|---|---|"]
    for (n, kind), (q1, q2, q3) in res.items():
        if q3.empty:
            continue
        L.append(f"| {n} جلسات {kind} | {len(q3)} | {(q3.ok == True).mean():.1%} | {(q3.ok == False).mean():.1%} | {q3.ok.isna().mean():.1%} |")  # noqa: E712
    return "\n".join(L) + "\n"


def main(argv):
    import catalog as cat
    D = cat.load_days()
    days = sorted(D)
    try:
        from option_buyer_cost import load_vix
        v = load_vix()
        vix = {d.strftime("%Y-%m-%d"): float(x) for d, x in v.items() if np.isfinite(x)}
    except Exception as e:  # noqa: BLE001
        print("VIX:", e)
        vix = {}
    res = run(days, D, vix)
    txt = report(res, days)
    out = argv[argv.index("--out") + 1] if "--out" in argv else OUT
    open(out, "w", encoding="utf-8").write(txt)
    print(txt)


if __name__ == "__main__":
    main(sys.argv[1:])
