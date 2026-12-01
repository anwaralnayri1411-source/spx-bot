#!/usr/bin/env python3
"""ظل «كسر الافتتاح» S2V1 للأمام (H-VEHICLE/H-ORSYS، مسجّل في CLAUDE.md 1/12/2026). تسجيل فقط، لا رسائل ولا تغيير في البوت.

بعد كل إغلاق، لكل يوم تداول منذ START لم يُسجَّل: نطاق أول 30 دقيقة من شموع SPX 5د؛ أول إغلاق 5د فوق أعلاه (CALL)
أو تحت أدناه (PUT) بين 10:00 و15:00، مرة لكل جهة وصفقة واحدة مفتوحة (لا CALL وPUT معاً). شراء SPXW 0DTE عند السعر
بسعر افتتاح الشمعة التالية +1.5%؛ الوقف حركة SPX 14 نقطة ضد الصفقة، وإلا البيع 15:55؛ −1.5% وعمولة 0.65$.
العمود m30 = هل الكسر موافق لصوت EMA20 على 30د (نسخة E الوصفية، لاحقة للبيانات).
تشغيل: python orb_shadow.py   (ALPACA_KEY/ALPACA_SECRET)
"""
import os
import sys
from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
NY = ZoneInfo("America/New_York")
LOG = os.path.join(ROOT, "orb_shadow_log.csv")
START = "2026-11-26"            # أول يوم بعد نهاية بيانات البحث (25/11)
SL, HS, COMM = 14.0, 0.015, 0.0065
COLS = ["day", "side", "t_in", "S", "strike", "sym", "entry", "t_out", "exit", "why", "usd", "m30"]


def m(t):
    return t.hour * 60 + t.minute


def m30_votes(b5):
    """{نهاية شمعة 30د: صوت EMA20} من شموع 5د متعددة الأيام (الجلسة الرسمية)."""
    s = b5["c"].resample("30min", label="left", closed="left").last().dropna()
    e = s.ewm(span=20, adjust=False).mean()
    v = ((s > e) & (e > e.shift(3))).astype(int) - ((s < e) & (e < e.shift(3))).astype(int)
    v.index = v.index + pd.Timedelta("30min")
    return v


def plan(day_bars, votes):
    """صفقات اليوم على المؤشر: [(جهة، وقت الدخول، S، وقت الخروج، السبب، m30)]."""
    b = day_bars
    if len(b) < 12:
        return []
    hi, lo = float(b["h"].iloc[:6].max()), float(b["l"].iloc[:6].min())
    out, pos, used = [], None, set()
    ends = [t + pd.Timedelta(minutes=5) for t in b.index]
    for i in range(6, len(b)):
        e = ends[i]
        c, h, l = float(b["c"].iloc[i]), float(b["h"].iloc[i]), float(b["l"].iloc[i])
        if pos is not None:
            d, te, S, mv = pos
            if (d > 0 and l <= S - SL) or (d < 0 and h >= S + SL):
                out.append((d, te, S, e, "وقف", mv))
                pos = None
            elif m(e) >= 15 * 60 + 55:
                out.append((d, te, S, e, "إغلاق", mv))
                pos = None
                break
        if pos is None and 10 * 60 < m(e) <= 15 * 60:
            pc = float(b["c"].iloc[i - 1])
            d = 1 if (c > hi and pc <= hi) else (-1 if (c < lo and pc >= lo) else 0)
            if d and d not in used:
                used.add(d)
                vv = votes[votes.index <= e] if len(votes) else votes
                mv = int(vv.iloc[-1] == d) if len(vv) else 0
                pos = (d, e, c, mv)
    if pos is not None:
        d, te, S, mv = pos
        out.append((d, te, S, ends[-1], "إغلاق", mv))
    return out


def px(b, t, entry):
    if b is None or b.empty:
        return None
    if entry:
        x = b[(b.index >= t) & (b.index <= t + pd.Timedelta(minutes=10))]
        return float(x["o"].iloc[0]) if len(x) else None
    x = b[(b.index >= t) & (b.index <= t + pd.Timedelta(minutes=5))]
    if len(x):
        return float(x["o"].iloc[0])
    x = b[(b.index < t) & (b.index >= t - pd.Timedelta(minutes=15))]
    return float(x["c"].iloc[-1]) if len(x) else None


def usd(entry, exit_):
    return round(((exit_ * (1 - HS) - COMM) - (entry * (1 + HS) + COMM)) * 100, 2)


def spx_bars():
    import yfinance as yf
    h = yf.Ticker("^GSPC").history(period="30d", interval="5m", auto_adjust=False)
    h.index = h.index.tz_convert(NY)
    h = h.rename(columns={"Open": "o", "High": "h", "Low": "l", "Close": "c"})[["o", "h", "l", "c"]]
    t = h.index.time
    return h[(t >= dtime(9, 30)) & (t < dtime(16, 0))]


def main(argv=()):
    import rule_c_shadow as rc
    log = pd.read_csv(LOG, dtype={"day": str}) if os.path.exists(LOG) else pd.DataFrame(columns=COLS)
    done = set(log["day"].astype(str)) | set(pd.read_csv(LOG + ".days", dtype=str)["day"]) if os.path.exists(LOG + ".days") else set(log["day"].astype(str))
    now = datetime.now(NY)
    allb = spx_bars()
    votes = m30_votes(allb)
    rows, checked = [], []
    for d, g in allb.groupby(allb.index.date):
        ds = d.isoformat()
        if ds < START or ds in done or (d == now.date() and now.time() < dtime(16, 20)):
            continue
        for side, te, S, tx, why, mv in plan(g, votes):
            K = round(S / 5) * 5
            sym = rc.occ("SPXW", d, "CALL" if side > 0 else "PUT", K)
            try:
                ob = rc.option_bars([sym], d).get(sym)
            except Exception as e:  # noqa: BLE001
                print("تعذر جلب", sym, type(e).__name__)
                ob = None
            a, b = px(ob, te, True), px(ob, tx, False)
            rows.append({"day": ds, "side": "CALL" if side > 0 else "PUT", "t_in": te.strftime("%H:%M"), "S": round(S, 2),
                         "strike": K, "sym": sym, "entry": a, "t_out": tx.strftime("%H:%M"), "exit": b, "why": why,
                         "usd": usd(a, b) if a is not None and b is not None else None, "m30": mv})
        checked.append(ds)
    if rows:
        log = pd.concat([log, pd.DataFrame(rows, columns=COLS)], ignore_index=True)
    log[COLS].to_csv(LOG, index=False)
    days = sorted(done | set(checked))
    pd.DataFrame({"day": days}).to_csv(LOG + ".days", index=False)
    for r in rows:
        print(r)
    print(f"أيام جديدة {len(checked)}، صفقات {len(rows)}، المجموع {pd.to_numeric(log['usd'], errors='coerce').sum():+,.0f}$")


if __name__ == "__main__":
    main(sys.argv[1:])
