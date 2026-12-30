#!/usr/bin/env python3
"""H-PIVOT (30/12/2026، طلب المستخدم «اختبر»): هل تصمد نقاط الارتكاز الكلاسيكية (P، R1/S1، R2/S2) أكثر من مستويات عشوائية؟

الدافع: شارت ICMR (بوت MGT) يرسم الارتكاز من أعلى/أدنى/إغلاق اليوم السابق؛ يوم 29/12 افتتح عند الارتكاز وتوقف تحت مقاومته.
البيانات: شموع SPY 5د (SIP) من 2019 (SPXBOT_DATA/spy_5m.csv.gz)، الجلسة النظامية 9:30–16:00 نيويورك، بديلاً عن SPX (النسبة ~10).
القياس بمنطق سكربت مطر (research/matar_levels_test.py) مع تحويل النقاط إلى نسب لأن SPX كان ~2,500 في 2019:
  - الجهة من سعر الافتتاح؛ أول لمس = ±1 نقطة SPX (0.014%)؛ «صمد» = 10 نقاط بعيداً (0.14%) قبل 10 نقاط اختراقاً، وإلا «اختُرق».
  - الضابط: كل مستوى يُزاح عشوائياً 8–30 نقطة (0.11%–0.43%) لأعلى أو أسفل؛ 200 تكرار للعينة كلها؛ نقارن بالمتوسط والمئين 95.
الحكم المسجّل قبل التشغيل: «ميزة» إن صمود المستويات فوق المئين 95 للعشوائي في النصفين (2019–2022 و2023–2026)؛ وإلا لا ميزة.
تشغيل: python research/pivot_levels_test.py [path]
"""
import os
import sys

import numpy as np
import pandas as pd

DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
TOL, R = 1 / 7000, 10 / 7000
SHIFT = (8 / 7000, 30 / 7000)
SIMS = 200


def load(path):
    d = pd.read_csv(path)
    d["t"] = pd.to_datetime(d.t, utc=True).dt.tz_convert("America/New_York")
    d = d.set_index("t").between_time("09:30", "15:55")
    d["day"] = d.index.date
    return d


def react(o, hi, lo, lv):
    """أول لمس لمستوى lv: 1 صمد، 0 اختُرق، None لم يُلمس/لم يُحسم (منطق مطر بالنسب)."""
    tol, r = lv * TOL, lv * R
    side = "a" if o > lv else ("b" if o < lv else None)
    n = len(hi)
    for i in range(n):
        if side is None:
            continue
        touched = lo[i] <= lv + tol if side == "a" else hi[i] >= lv - tol
        if not touched:
            continue
        for j in range(i, n):
            if side == "a":
                if lo[j] < lv - r: return 0
                if hi[j] > lv + r and j > i: return 1
            else:
                if hi[j] > lv + r: return 0
                if lo[j] < lv - r and j > i: return 1
        return None
    return None


def pivots(h, l, c):
    p = (h + l + c) / 3
    return {"P": p, "R1": 2 * p - l, "S1": 2 * p - h, "R2": p + (h - l), "S2": p - (h - l)}


def main(path):
    d = load(path)
    days = []
    prev = None
    for day, g in d.groupby("day"):
        if len(g) < 60:                       # أيام ناقصة (نصف جلسة) تُستبعد كيوم مرجعي وكيوم قياس
            prev = None
            continue
        if prev is not None:
            days.append((day, g.o.iloc[0], g.h.values, g.l.values, pivots(*prev)))
        prev = (g.h.max(), g.l.min(), g.c.iloc[-1])
    rows = []
    for day, o, hi, lo, pv in days:
        for k, lv in pv.items():
            rows.append((day, k, react(o, hi, lo, lv)))
    res = pd.DataFrame(rows, columns=["day", "lv", "r"])
    res["half"] = np.where(pd.to_datetime(res.day) < "2023-01-01", "2019–2022", "2023–2026")
    rng = np.random.default_rng(1)
    sims = {h: [] for h in ("2019–2022", "2023–2026", "الكل")}
    sims_lv = {k: [] for k in ("P", "R1", "S1", "R2", "S2")}
    for _ in range(SIMS):
        acc = {h: [0, 0] for h in sims}
        acc_lv = {k: [0, 0] for k in sims_lv}
        for day, o, hi, lo, pv in days:
            half = "2019–2022" if str(day) < "2023-01-01" else "2023–2026"
            for k, lv in pv.items():
                s = lv * rng.uniform(*SHIFT) * rng.choice([-1, 1])
                r = react(o, hi, lo, lv + s)
                if r is None:
                    continue
                for h in (half, "الكل"):
                    acc[h][0] += r; acc[h][1] += 1
                acc_lv[k][0] += r; acc_lv[k][1] += 1
        for h, (a, b) in acc.items():
            sims[h].append(a / b)
        for k, (a, b) in acc_lv.items():
            sims_lv[k].append(a / b)
    print(f"الأيام: {len(days)} ({days[0][0]} → {days[-1][0]})")
    t = res.dropna()
    for h in ("2019–2022", "2023–2026", "الكل"):
        x = t if h == "الكل" else t[t.half == h]
        s = np.array(sims[h])
        print(f"{h}: صمد {int(x.r.sum())}/{len(x)} = {x.r.mean():.1%} | العشوائي متوسط {s.mean():.1%}، "
              f"المئين 95 {np.percentile(s, 95):.1%} → {'فوقه' if x.r.mean() > np.percentile(s, 95) else 'ليس فوقه'}")
    print("حسب المستوى (العينة كلها):")
    for k in ("R2", "R1", "P", "S1", "S2"):
        x = t[t.lv == k]
        s = np.array(sims_lv[k])
        lt = res[res.lv == k]
        print(f"  {k}: لُمس وحُسم {len(x)}/{len(lt)} يوماً ({len(x) / len(lt):.0%})، صمد {x.r.mean():.1%} | "
              f"عشوائي {s.mean():.1%}، المئين 95 {np.percentile(s, 95):.1%}")
    by_year = t.assign(y=pd.to_datetime(t.day).dt.year).groupby("y").r.agg(["mean", "size"])
    print("حسب السنة:", ", ".join(f"{y}: {m:.0%} ({n})" for y, (m, n) in by_year.iterrows()))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(DATA, "spy_5m.csv.gz"))
