#!/usr/bin/env python3
"""ظل سبريد PUT للأمام (H-PCSFWD، مسجّل في CLAUDE.md 3/12/2026). تسجيل فقط، لا رسائل ولا تغيير في البوت ولا مال.

أول جلسة من كل أسبوع لكل من QQQ وIWM وDIA وSPY وSPXW (H-PCS2): S = افتتاح شمعة 10:00؛ بيع PUT أقرب سترايك إلى 0.95×S وشراء PUT
أقرب إلى 0.90×S (أقل منه)، الانتهاء الشهري (الجمعة الثالثة) بين 30 و50 يوماً؛ السعر vw اليومي من Alpaca.
الإغلاق في أول جلسة يبقى فيها < 21 يوماً بسعر vw ذلك اليوم. $ لكل سبريد بنصف فرق 2.5% (الحكم) و1% (وصفي).
تشغيل: python pcs_shadow.py   (ALPACA_KEY/ALPACA_SECRET)
"""
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
NY = ZoneInfo("America/New_York")
LOG = os.path.join(ROOT, "pcs_shadow_log.csv")
START = "2026-11-30"             # أول أسبوع بعد نهاية بيانات البحث (25/11)
SYMS = ("QQQ", "IWM", "DIA", "SPY", "SPXW")
YF = {"SPXW": "^GSPC"}
STEP = {"SPXW": 5}
Q_SHORT, Q_LONG, MIN_LEFT = 0.95, 0.90, 21
COMM = 0.0065
COLS = ["id", "sym", "d_in", "S", "exp", "k_short", "k_long", "occ_short", "occ_long", "in_short", "in_long",
        "status", "d_out", "out_short", "out_long", "usd", "usd1"]


def third_friday(y, m):
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def expiry(d):
    for n in range(4):
        y, m = d.year + (d.month - 1 + n) // 12, (d.month - 1 + n) % 12 + 1
        f = third_friday(y, m)
        if 30 <= (f - d).days <= 50:
            return f
    return None


def occ(sym, exp, K):
    return f"{sym}{exp.strftime('%y%m%d')}P{int(round(float(K) * 1000)):08d}"


def week_starts(days):
    """أول جلسة في كل أسبوع ISO من قائمة أيام مرتبة (الأول في القائمة لا يُعد إلا إن سبقه أسبوع آخر)."""
    out = []
    for a, b in zip(days, days[1:]):
        if date.fromisoformat(a).isocalendar()[:2] != date.fromisoformat(b).isocalendar()[:2]:
            out.append(b)
    return out


def pick(prices, sym, exp, S):
    """(K قصير، K طويل) من {رمز: سعر} المتاحة يوم الدخول، أو None."""
    ks = {int(s[-8:]) / 1000: p for s, p in prices.items() if s.startswith(f"{sym}{exp.strftime('%y%m%d')}P") and p and p > 0}
    if not ks:
        return None
    k1 = min(ks, key=lambda k: abs(k - Q_SHORT * S))
    low = [k for k in ks if k < k1]
    if not low:
        return None
    k2 = min(low, key=lambda k: abs(k - Q_LONG * S))
    return k1, k2


def pnl(in_s, in_l, out_s, out_l, hs):
    credit = in_s * (1 - hs) - in_l * (1 + hs) - 2 * COMM
    debit = out_s * (1 + hs) - out_l * (1 - hs) + 2 * COMM
    return round((credit - debit) * 100, 2)


def daily_vw(symbols, day):
    syms, out = list(dict.fromkeys(symbols)), {}
    for i in range(0, len(syms), 90):
        out.update(_daily_vw(syms[i:i + 90], day))
    return out


def _daily_vw(symbols, day):
    q = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": day, "end": day + "T23:59:00Z", "limit": 10000}
    req = urllib.request.Request("https://data.alpaca.markets/v1beta1/options/bars?" + urllib.parse.urlencode(q),
                                 headers={"APCA-API-KEY-ID": os.getenv("ALPACA_KEY", "").strip(),
                                          "APCA-API-SECRET-KEY": os.getenv("ALPACA_SECRET", "").strip()})
    for a in range(4):
        try:
            j = json.loads(urllib.request.urlopen(req, timeout=30).read())
            break
        except Exception:  # noqa: BLE001
            time.sleep(5 * (a + 1))
    else:
        return {}
    return {s: float(b[0].get("vw") or b[0]["c"]) for s, b in (j.get("bars") or {}).items() if b}


def etf_p10():
    """{رمز: {يوم: افتتاح شمعة 10:00}} من yfinance 5د (آخر 30 يوماً)."""
    import yfinance as yf
    out = {}
    for s in SYMS:
        h = yf.Ticker(YF.get(s, s)).history(period="30d", interval="5m", auto_adjust=False)
        h.index = h.index.tz_convert(NY)
        x = h[(h.index.hour == 10) & (h.index.minute == 0)]["Open"]
        out[s] = {t.date().isoformat(): float(v) for t, v in x.items()}
    return out


def main():
    log = pd.read_csv(LOG, dtype={"d_in": str, "d_out": str}) if os.path.exists(LOG) else pd.DataFrame(columns=COLS)
    now = datetime.now(NY)
    P10 = etf_p10()
    days = sorted(set().union(*[set(v) for v in P10.values()]))
    days = [d for d in days if not (d == now.date().isoformat() and now.time() < dtime(16, 20))]
    rows = log.to_dict("records")
    have = {r["id"] for r in rows}
    for d in week_starts(days):
        if d < START:
            continue
        for sym in SYMS:
            rid = f"{sym}:{d}"
            S = P10[sym].get(d)
            e = expiry(date.fromisoformat(d))
            if rid in have or not S or e is None:
                continue
            st = STEP.get(sym, 1)
            cands = [occ(sym, e, k * st) for k in range(int(Q_LONG * S / st) - 3, int(Q_SHORT * S / st) + 4)]
            pr = daily_vw(cands, d)
            kk = pick(pr, sym, e, S)
            if not kk:
                print("لا عقود", rid)
                continue
            o1, o2 = occ(sym, e, kk[0]), occ(sym, e, kk[1])
            rows.append({"id": rid, "sym": sym, "d_in": d, "S": round(S, 2), "exp": e.isoformat(), "k_short": kk[0], "k_long": kk[1],
                         "occ_short": o1, "occ_long": o2, "in_short": pr[o1], "in_long": pr[o2], "status": "open",
                         "d_out": "", "out_short": "", "out_long": "", "usd": "", "usd1": ""})
            have.add(rid)
    for r in rows:
        if r["status"] != "open":
            continue
        e = date.fromisoformat(r["exp"])
        for d in days:
            if d <= r["d_in"] or (e - date.fromisoformat(d)).days >= MIN_LEFT:
                continue
            pr = daily_vw([r["occ_short"], r["occ_long"]], d)
            if r["occ_short"] in pr and r["occ_long"] in pr:
                a, b = pr[r["occ_short"]], pr[r["occ_long"]]
                r.update(status="closed", d_out=d, out_short=a, out_long=b,
                         usd=pnl(r["in_short"], r["in_long"], a, b, 0.025), usd1=pnl(r["in_short"], r["in_long"], a, b, 0.01))
                break
    out = pd.DataFrame(rows, columns=COLS)
    out.to_csv(LOG, index=False)
    c = out[out.status == "closed"]
    print(f"مفتوحة {int((out.status == 'open').sum())}، مغلقة {len(c)}، الصافي {pd.to_numeric(c.usd).sum():+,.0f}$ (1%: {pd.to_numeric(c.usd1).sum():+,.0f}$)")


if __name__ == "__main__":
    main()
