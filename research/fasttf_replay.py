#!/usr/bin/env python3
"""إعادة تشغيل s0 (v9) وs0q (H-FASTTF) دقيقة بدقيقة على أسعار ES المحفوظة (es_ticks.csv منذ 5/11/2026). قراءة فقط.

المحرك نفسه (mgt_shadow.decide) على شموع الدقيقة من العيّنات اللحظية كما في المختبر (بلا حجم، فلا VWAP كما في الحي).
ضغط الحجم من شموع SPY 5د (Alpaca IEX) حتى اللحظة فقط، والتدفق من spx_flow_log.csv حتى اللحظة فقط (بلا نظر للمستقبل).
العقد تقريبي بالنقاط من معايرة 86 صفقة s0 حقيقية: هدف +34 نقطة = +500$، وقف −14 نقطة = −300$، وإغلاق 15:55 خطي.
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/fasttf_replay.py
"""
import json
import os
import sys
import urllib.parse
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import mgt_shadow as ms  # noqa: E402

NY = ZoneInfo("America/New_York")
DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
OUT = os.path.join(HERE, "fasttf_replay_results.md")
TP_PTS, SL_PTS, WIN, LOSS = 34.0, 14.0, 500.0, -300.0
LADDER, CAP, ADX_MIN = 10.0, 12, 15.0
VARIANTS = {"s0": {"fast": False, "score": 4}, "s0q": {"fast": True, "score": 3}}


def close_value(mv):
    return float(np.clip(mv / TP_PTS * WIN if mv > 0 else mv / SL_PTS * -LOSS, LOSS, WIN))


def load_m1():
    t = pd.read_csv(os.path.join(DATA, "mgt_shadow", "es_ticks.csv"))
    t.index = pd.to_datetime(t["time"], utc=True).dt.tz_convert(NY)
    return ms.live_m1(None, t[["mark"]].sort_index())


def spy_bars(day):
    import live_quotes as lq
    a = datetime.combine(day, dtime(8, 0), NY).astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z")
    b = datetime.combine(day, dtime(16, 30), NY).astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z")
    q = urllib.parse.urlencode({"timeframe": "5Min", "start": a, "end": b, "feed": "iex", "limit": 1000, "adjustment": "raw"})
    rows = lq._get(f"{lq.DATA}/v2/stocks/SPY/bars?{q}").get("bars") or []
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df.index = pd.to_datetime(df["t"], utc=True).dt.tz_convert(NY)
    return df[["o", "c", "v"]].astype(float)


def pressure_at(spy, now):
    if spy is None:
        return 0.0
    r = spy[(spy.index >= now - timedelta(minutes=40)) & (spy.index < now)].iloc[-6:]
    return float((np.sign(r["c"] - r["o"]) * r["v"]).sum())


def flow_at(fl, now):
    if fl is None or not len(fl):
        return 0.0
    hm, lo = now.strftime("%H:%M"), (now - timedelta(minutes=30)).strftime("%H:%M")
    w = fl[(fl["time"] <= hm) & (fl["time"] > lo)]
    return float(w["call_prem"].fillna(0).sum() - w["put_prem"].fillna(0).sum())


def fast_total(det):
    return sum(int(det.get(k) or 0) for k in ("M1", "M5", "session", "pressure", "flow"))


def replay_day(m1, day, spy, fl):
    t0 = datetime.combine(day, dtime(9, 30), NY)
    hist = m1[(m1.index >= t0 - timedelta(days=3)) & (m1.index < datetime.combine(day, dtime(16, 0), NY))]
    rth = hist[hist.index >= t0]
    if len(rth) < 300:
        return None
    so = float(rth["o"].iloc[0])
    st = {k: {"open": [], "ent": {"CALL": [], "PUT": []}, "done": []} for k in VARIANTS}
    for now in rth.index[1:]:
        if now.time() > dtime(15, 55):
            break
        bar = rth.loc[now]
        past = hist[hist.index < now]
        S = float(past["c"].iloc[-1])
        # الخروج داخل شمعة الدقيقة الحالية
        for k, v in st.items():
            keep = []
            for e in v["open"]:
                d = 1 if e["side"] == "CALL" else -1
                adv = (bar["l"] if d > 0 else bar["h"]) - e["px"]
                fav = (bar["h"] if d > 0 else bar["l"]) - e["px"]
                if d * adv <= -SL_PTS:
                    v["done"].append((e, LOSS, now))
                elif d * fav >= TP_PTS:
                    v["done"].append((e, WIN, now))
                else:
                    keep.append(e)
            v["open"] = keep
        if now.time() >= dtime(15, 55):
            for v in st.values():
                for e in v["open"]:
                    d = 1 if e["side"] == "CALL" else -1
                    v["done"].append((e, close_value(d * (S - e["px"])), now))
                v["open"] = []
            break
        if now.time() > dtime(15, 30):
            continue
        _side, total, det = ms.decide(past, so, None, pressure_at(spy, now), flow_at(fl, now))
        adx = det["adx"]
        new_bar = now.minute % 5 == 0
        for k, p in VARIANTS.items():
            v = st[k]
            tv = fast_total(det) if p["fast"] else total
            if adx != adx or adx < ADX_MIN:
                continue
            sd = "CALL" if tv >= p["score"] else ("PUT" if tv <= -p["score"] else None)
            if not sd:
                continue
            d = 1 if sd == "CALL" else -1
            if p["fast"] and not (det.get("M1") == d and det.get("M5") == d):
                continue
            if any(e["side"] != sd for e in v["open"]):                  # الشرعي
                continue
            mine = v["ent"][sd]
            if len(mine) >= CAP or (not mine and not new_bar) or (mine and d * (S - mine[-1]) < LADDER):
                continue
            mine.append(S)
            v["open"].append({"side": sd, "px": S, "t": now, "score": tv})
    return {k: v["done"] for k, v in st.items()}


def real_s0():
    t = pd.read_csv(os.path.join(DATA, "mgt_lab", "trades.csv"))
    t = t[(t["vid"] == "s0") & (t["sess"] == "rth")]
    return t.groupby("tdate")["usd"].sum().to_dict(), t.groupby("tdate").size().to_dict()


def main():
    m1 = load_m1()
    try:
        fl_all = pd.read_csv(os.path.join(ROOT, "spx_flow_log.csv"), dtype={"time": str})
    except Exception:  # noqa: BLE001
        fl_all = None
    days = sorted({d for d in m1.index.date if d.weekday() < 5 and d > m1.index[0].date()})
    real, real_n = real_s0()
    rows, trades = [], []
    for day in days:
        try:
            spy = spy_bars(day)
        except Exception as e:  # noqa: BLE001
            print("SPY", day, type(e).__name__)
            spy = None
        fl = fl_all[fl_all["date"] == day.isoformat()] if fl_all is not None else None
        r = replay_day(m1, day, spy, fl)
        if r is None:
            continue
        row = {"day": day.isoformat(), "real": real.get(day.isoformat()), "real_n": real_n.get(day.isoformat(), 0)}
        for k, done in r.items():
            row[k] = sum(x[1] for x in done)
            row[k + "_n"] = len(done)
            trades += [{"v": k, "day": day.isoformat(), "t": e["t"].strftime("%H:%M"), "side": e["side"], "usd": u} for e, u, _ in done]
        rows.append(row)
        print(row)
    df = pd.DataFrame(rows)
    tr = pd.DataFrame(trades)
    L = ["# إعادة تشغيل s0 وs0q (H-FASTTF) — نتائج آلية", "",
         "- دقيقة بدقيقة على عيّنات ES اللحظية المحفوظة، بالمحرك نفسه. العقد تقريبي بالنقاط (هدف +34 = +500$، وقف −14 = −300$).",
         "- عمود «s0 الحقيقية» من صفقات المختبر الفعلية لتقدير صدق التقريب.", "",
         "| اليوم | s0 الحقيقية | s0 تقريب | s0q تقريب | صفقات (حقيقي/s0/s0q) |", "|---|---|---|---|---|"]
    for _, r in df.iterrows():
        rl = f"{r['real']:+,.0f}$" if r["real"] == r["real"] and r["real"] is not None else "—"
        L.append(f"| {r['day']} | {rl} | {r['s0']:+,.0f}$ | {r['s0q']:+,.0f}$ | {r['real_n']}/{r['s0_n']}/{r['s0q_n']} |")
    both = df[df["real"].notna()]
    agree = int((np.sign(both["real"]) == np.sign(both["s0"])).sum())
    L += ["", f"- اتفاق إشارة يوم s0 الحقيقية مع تقريبها: {agree} من {len(both)} يوماً.", ""]
    for k in ("s0", "s0q"):
        s = df[k]
        cum = s.cumsum()
        x = tr[tr["v"] == k] if len(tr) else tr
        L.append(f"- **{k}:** صافي {s.sum():+,.0f}$ · أسوأ يوم {s.min():+,.0f}$ · تراجع أقصى {(cum - cum.cummax()).min():+,.0f}$ · "
                 f"أيام رابحة {(s > 0).sum()} من {len(s)} · صفقات {len(x)} · رابحة {(x['usd'] > 0).mean():.0%}" if len(x) else f"- {k}: لا صفقات")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
