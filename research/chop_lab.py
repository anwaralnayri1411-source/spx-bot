#!/usr/bin/env python3
"""مختبر نسخ التذبذب (H-CHOPLAB، مسجّل مسبقاً في CLAUDE.md 1/12/2026). قراءة فقط.

1) قراءات المحرك دقيقة بدقيقة لكل يوم (كما في fasttf_replay) تُحسب مرة وتُحفظ في SPXBOT_DATA/chop_lab_readings.pkl.
2) تُشغَّل v9 والمرشحون A..J على القراءات نفسها، بالعقد التقريبي بالنقاط.
3) الاختيار على التدريب (6–20/11) والتأكيد على الاختبار (23–30/11) وفق المعيار المسجّل.
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/chop_lab.py
"""
import os
import pickle
import sys
from datetime import datetime, time as dtime, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import fasttf_replay as fr  # noqa: E402
import mgt_shadow as ms  # noqa: E402

NY = fr.NY
CACHE = os.path.join(fr.DATA, "chop_lab_readings.pkl")
OUT = os.path.join(HERE, "chop_lab_results.md")
TRAIN_END, TEST_START = "2026-11-20", "2026-11-23"
HOLIDAYS = {"2026-11-26"}
BASE = {"adx": 15.0, "adx_up": False, "orb": False, "side_stops": 0, "day_stops": 0, "rng60": 0.0}
CANDS = {
    "v9": {},
    "A ADX≥20": {"adx": 20.0},
    "B ADX≥25": {"adx": 25.0},
    "C ADX≥20 وصاعد": {"adx": 20.0, "adx_up": True},
    "D خارج نطاق 30د": {"orb": True},
    "E وقفان للجهة": {"side_stops": 2},
    "F 3 وقوف لليوم": {"day_stops": 3},
    "G مدى 60د ≥25": {"rng60": 25.0},
    "H A+E": {"adx": 20.0, "side_stops": 2},
    "I A+D": {"adx": 20.0, "orb": True},
    "J C+F": {"adx": 20.0, "adx_up": True, "day_stops": 3},
}


def readings(m1, day, spy, fl):
    """قائمة قراءات الدقيقة: (الوقت، S، h، l، المجموع، ADX، شمعة جديدة)."""
    t0 = datetime.combine(day, dtime(9, 30), NY)
    hist = m1[(m1.index >= t0 - timedelta(days=3)) & (m1.index < datetime.combine(day, dtime(16, 0), NY))]
    rth = hist[hist.index >= t0]
    if len(rth) < 300:
        return None
    so = float(rth["o"].iloc[0])
    out = []
    for now in rth.index[1:]:
        if now.time() > dtime(15, 55):
            break
        past = hist[hist.index < now]
        S = float(past["c"].iloc[-1])
        bar = rth.loc[now]
        tot, adx = None, float("nan")
        if now.time() <= dtime(15, 30):
            _s, tot, det = ms.decide(past, so, None, fr.pressure_at(spy, now), fr.flow_at(fl, now))
            adx = det["adx"]
        out.append((now, S, float(bar["h"]), float(bar["l"]), tot, adx))
    return {"so": so, "rows": out}


def build_cache():
    if os.path.exists(CACHE):
        with open(CACHE, "rb") as f:
            return pickle.load(f)
    m1 = fr.load_m1()
    try:
        fl_all = pd.read_csv(os.path.join(fr.ROOT, "spx_flow_log.csv"), dtype={"time": str})
    except Exception:  # noqa: BLE001
        fl_all = None
    days = sorted({d for d in m1.index.date if d.weekday() < 5 and d > m1.index[0].date()})
    cache = {}
    for day in days:
        if day.isoformat() in HOLIDAYS:
            continue
        try:
            spy = fr.spy_bars(day)
        except Exception:  # noqa: BLE001
            spy = None
        fl = fl_all[fl_all["date"] == day.isoformat()] if fl_all is not None else None
        r = readings(m1, day, spy, fl)
        if r:
            cache[day.isoformat()] = r
            print("قراءات", day, len(r["rows"]))
    with open(CACHE, "wb") as f:
        pickle.dump(cache, f)
    return cache


def simulate(day, p):
    """يرجع قائمة نتائج الصفقات بالدولار ليوم واحد بنسخة p."""
    p = {**BASE, **p}
    rows = day["rows"]
    open_, done, ent = [], [], {1: [], -1: []}
    stops = {1: 0, -1: 0}
    orb_hi = max(r[2] for r in rows if r[0].time() < dtime(10, 0))
    orb_lo = min(r[3] for r in rows if r[0].time() < dtime(10, 0))
    adx_hist = []
    for i, (now, S, h, l, tot, adx) in enumerate(rows):
        keep = []
        for e in open_:
            d = e["d"]
            if d * ((l if d > 0 else h) - e["px"]) <= -fr.SL_PTS:
                done.append(fr.LOSS); stops[d] += 1
            elif d * ((h if d > 0 else l) - e["px"]) >= fr.TP_PTS:
                done.append(fr.WIN)
            else:
                keep.append(e)
        open_ = keep
        if now.time() >= dtime(15, 55):
            done += [fr.close_value(e["d"] * (S - e["px"])) for e in open_]
            open_ = []
            break
        adx_hist.append((now, adx))
        if tot is None or adx != adx or adx < p["adx"]:
            continue
        if p["adx_up"]:
            prev = [a for t, a in adx_hist if t <= now - timedelta(minutes=5)]
            if not prev or adx <= prev[-1]:
                continue
        d = 1 if tot >= 4 else (-1 if tot <= -4 else 0)
        if not d:
            continue
        if any(e["d"] != d for e in open_):
            continue
        if p["orb"] and now.time() >= dtime(10, 0) and orb_lo <= S <= orb_hi:
            continue
        if p["orb"] and now.time() < dtime(10, 0):
            continue
        if p["side_stops"] and stops[d] >= p["side_stops"]:
            continue
        if p["day_stops"] and stops[1] + stops[-1] >= p["day_stops"]:
            continue
        if p["rng60"]:
            w = [r for r in rows[:i + 1] if r[0] >= now - timedelta(minutes=60)]
            if max(r[2] for r in w) - min(r[3] for r in w) < p["rng60"]:
                continue
        mine = ent[d]
        new_bar = now.minute % 5 == 0
        if len(mine) >= fr.CAP or (not mine and not new_bar) or (mine and d * (S - mine[-1]) < fr.LADDER):
            continue
        mine.append(S)
        open_.append({"d": d, "px": S})
    return done


def stats(vals):
    s = pd.Series(vals, dtype=float)
    cum = s.cumsum()
    return {"net": s.sum(), "worst": s.min(), "mdd": float((cum - cum.cummax()).min()), "win_days": int((s > 0).sum()), "n": len(s)}


def main():
    cache = build_cache()
    days = sorted(cache)
    train = [d for d in days if d <= TRAIN_END]
    test = [d for d in days if d >= TEST_START]
    res = {}
    for name, p in CANDS.items():
        daily = {d: simulate(cache[d], p) for d in days}
        res[name] = {"daily": {d: sum(v) for d, v in daily.items()}, "n": {d: len(v) for d, v in daily.items()}}
    base_tr = stats([res["v9"]["daily"][d] for d in train])
    base_te = stats([res["v9"]["daily"][d] for d in test])
    ok_train = {}
    for name in CANDS:
        if name == "v9":
            continue
        s = stats([res[name]["daily"][d] for d in train])
        floor = 0.9 * base_tr["net"] if base_tr["net"] > 0 else base_tr["net"]
        ok_train[name] = s["net"] >= floor and s["worst"] > base_tr["worst"]
    passed = [n for n, ok in ok_train.items() if ok]
    pick = max(passed, key=lambda n: sum(res[n]["daily"][d] for d in train)) if passed else None
    L = ["# مختبر نسخ التذبذب (H-CHOPLAB) — نتائج آلية", "",
         f"- إعادة تشغيل دقيقة بدقيقة على عيّنات ES، العقد تقريبي بالنقاط. تدريب {train[0]}…{train[-1]} ({len(train)} يوماً)، "
         f"اختبار {test[0]}…{test[-1]} ({len(test)} أيام).", "",
         "| النسخة | صافي التدريب | أسوأ يوم تدريب | صافي الاختبار | أسوأ يوم اختبار | صفقات | يجتاز التدريب |", "|---|---|---|---|---|---|---|"]
    for name in CANDS:
        a = stats([res[name]["daily"][d] for d in train])
        b = stats([res[name]["daily"][d] for d in test])
        n = sum(res[name]["n"].values())
        flag = "—" if name == "v9" else ("✅" if ok_train[name] else "❌")
        L.append(f"| {name} | {a['net']:+,.0f}$ | {a['worst']:+,.0f}$ | {b['net']:+,.0f}$ | {b['worst']:+,.0f}$ | {n} | {flag} |")
    L += ["", "## يوماً بيوم (v9 والمختار)", "", "| اليوم | v9 | " + (pick or "—") + " |", "|---|---|---|"]
    for d in days:
        L.append(f"| {d} | {res['v9']['daily'][d]:+,.0f}$ | " + (f"{res[pick]['daily'][d]:+,.0f}$" if pick else "—") + " |")
    L += ["", "## الحكم المسجّل مسبقاً", ""]
    if not pick:
        L.append("لا مرشح اجتاز التدريب. تُكتب جولة ثانية مسجّلة مسبقاً.")
    else:
        b = stats([res[pick]["daily"][d] for d in test])
        conf = b["net"] >= base_te["net"] + 500 and b["worst"] > base_te["worst"]
        L.append(f"المختار على التدريب: **{pick}**. الاختبار: {b['net']:+,.0f}$ مقابل v9 {base_te['net']:+,.0f}$، "
                 f"أسوأ يوم {b['worst']:+,.0f}$ مقابل {base_te['worst']:+,.0f}$ → " + ("**تأكّد** ✅" if conf else "**لم يتأكد** ❌"))
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
