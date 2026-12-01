#!/usr/bin/env python3
"""H-RSI (مسجّل مسبقاً في CLAUDE.md 1/12/2026): شرط التشبع RSI على صفقات s0 (v9) الحقيقية. قراءة فقط.

لا CALL إذا RSI(14) على SPX 5د ≥70، ولا PUT إذا ≤30. المحجوبة = 0$، بلا إعادة تشغيل السلّم.
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/rsi_check.py
"""
import json
import os
import sys
from datetime import datetime

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import mgt_shadow as ms  # noqa: E402

DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
OUT = os.path.join(HERE, "rsi_results.md")
START, MID, END = "2026-11-13", "2026-11-20", "2026-11-30"


def load_bars():
    import yfinance as yf
    d = yf.download("^GSPC", period="60d", interval="5m", progress=False, auto_adjust=False)
    c = d["Close"].iloc[:, 0] if isinstance(d.columns, pd.MultiIndex) else d["Close"]
    c.index = c.index.tz_convert("America/New_York")
    return c.dropna()


def rsi_at(closes, t, S):
    """RSI بصيغة البوت: إغلاقات 5د قبل شمعة الدخول + S إغلاقاً للشمعة الجارية."""
    bar = t.floor("5min")
    past = closes[closes.index < bar]
    ser = pd.concat([past, pd.Series([S], index=[bar])])
    return ms.rsi(ser)


def blocked(c, hi, lo):
    return (c["side"] == "CALL" and c["rsi"] >= hi) or (c["side"] == "PUT" and c["rsi"] <= lo)


def main():
    st = json.load(open(os.path.join(DATA, "mgt_lab", "state.json"), encoding="utf-8"))
    s0 = [v for v in st["strat"] if v["vid"] == "s0"][0]
    tr = [c for c in s0["closed"] if c.get("exit_t") and c.get("sess") == "rth"]
    closes = load_bars()
    for c in tr:
        c["rsi"] = rsi_at(closes, pd.Timestamp(datetime.fromisoformat(c["t"])).tz_convert("America/New_York"), c["S"])
        c["drsi"] = c["rsi"] if c["side"] == "CALL" else 100 - c["rsi"]
    main_ = [c for c in tr if START <= c["tdate"] <= END]
    today = [c for c in tr if c["tdate"] > END]
    base = sum(c["usd"] for c in main_)
    L = ["# H-RSI: شرط التشبع على صفقات v9 الحقيقية — نتائج آلية", "",
         f"- {len(main_)} صفقة s0 في الجلسة الرسمية ({START}…{END}). المحجوبة = 0$ بلا إعادة تشغيل السلّم.",
         f"- v9 كما هي: {base:+,.0f}$.", "",
         "| العتبة | محجوبة | صافي المحجوبة | النصف الأول | النصف الثاني | v9 بعد الشرط |", "|---|---|---|---|---|---|"]
    res = {}
    for hi, lo in ((70, 30), (65, 35), (75, 25)):
        b = [c for c in main_ if blocked(c, hi, lo)]
        h1 = sum(c["usd"] for c in b if c["tdate"] <= MID)
        h2 = sum(c["usd"] for c in b if c["tdate"] > MID)
        bn = sum(c["usd"] for c in b)
        res[hi] = (b, bn, h1, h2)
        L.append(f"| {hi}/{lo}{' (الرئيسية)' if hi == 70 else ''} | {len(b)} | {bn:+,.0f}$ | {h1:+,.0f}$ | {h2:+,.0f}$ | {base - bn:+,.0f}$ |")
    L += ["", "## الصافي حسب RSI في جهة الصفقة (CALL = RSI، PUT = 100 − RSI)", "",
          "| الشريحة | صفقات | الصافي | رابحة |", "|---|---|---|---|"]
    for a, z in ((0, 40), (40, 50), (50, 60), (60, 70), (70, 101)):
        g = [c for c in main_ if a <= c["drsi"] < z]
        if g:
            L.append(f"| {a}–{min(z, 100)} | {len(g)} | {sum(c['usd'] for c in g):+,.0f}$ | {sum(c['usd'] > 0 for c in g)} |")
    if today:
        L += ["", "## صفقات 1/12 (منفصلة)", "", "| الوقت | الجهة | RSI | النتيجة |", "|---|---|---|---|"]
        for c in today:
            L.append(f"| {c['t'][11:16]} | {c['side']} | {c['rsi']:.0f} | {c['usd']:+,.0f}$ |")
    b, bn, h1, h2 = res[70]
    ok = len(b) >= 8 and bn < 0 and h1 < 0 and h2 < 0
    L += ["", "## الحكم المسجّل مسبقاً", "",
          f"70/30: {len(b)} محجوبة (الحد 8)، صافيها {bn:+,.0f}$، النصفان {h1:+,.0f}$/{h2:+,.0f}$ → "
          + ("**مدعوم** ✅" if ok else "**غير مدعوم** ❌")]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
