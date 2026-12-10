"""H-V9FLIP: عكس توصية V9 (s0) في أيام التذبذب، بشموع عقود SPXW الحقيقية بالدقيقة. الشروط في CLAUDE.md. يعمل على الخادم.
التشغيل: python research/v9_flip_replay.py <مجلد الإخراج>"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo

import pandas as pd

NY, DATA = ZoneInfo("America/New_York"), os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
SLIP, TP, SL, PX, END = 0.10, 2.0, 0.40, 5.0, dtime(15, 55)
POLL = "--poll" in sys.argv      # تصحيح المحاكاة بعد فشل الصلاحية في التشغيل الأول (استكشافي)


def fetch(symbols, day):
    """شموع الدقيقة لعقود يوم واحد: {رمز: DataFrame}."""
    out, syms = {}, sorted(set(symbols))
    a, b = (datetime.combine(day, t, NY).isoformat() for t in (dtime(9, 30), dtime(16, 0)))
    for i in range(0, len(syms), 50):
        page = None
        while True:
            q = {"symbols": ",".join(syms[i:i + 50]), "timeframe": "1Min", "start": a, "end": b, "limit": 10000}
            if page:
                q["page_token"] = page
            req = urllib.request.Request("https://data.alpaca.markets/v1beta1/options/bars?" + urllib.parse.urlencode(q), headers={
                "APCA-API-KEY-ID": os.environ["ALPACA_KEY"].strip(), "APCA-API-SECRET-KEY": os.environ["ALPACA_SECRET"].strip()})
            j = json.loads(urllib.request.urlopen(req, timeout=60).read())
            for s, r in (j.get("bars") or {}).items():
                out.setdefault(s, []).extend(r)
            page = j.get("next_page_token")
            time.sleep(0.25)
            if not page:
                break
    res = {}
    for s, r in out.items():
        d = pd.DataFrame(r)
        d.index = pd.to_datetime(d["t"]).dt.tz_convert(NY)
        res[s] = d.sort_index()[["o", "h", "l", "c"]]
    return res


def occ(day, side, k):
    return f"SPXW{day:%y%m%d}{side[0]}{int(round(k * 1000)):08d}"


def entry_bar(b, t):
    """أول شمعة تُغلق بعد الإشارة وخلال 3 دقائق: (وقتها، إغلاقها)."""
    x = b[(b.index >= t) & (b.index <= t + timedelta(minutes=3))]
    return (x.index[0], float(x["c"].iloc[0])) if len(x) else None


def play(b, t):
    """(دولار لعقد واحد، وقت الخروج، السبب، سعر الدخول) بقواعد v9، أو None."""
    e = entry_bar(b, t)
    if e is None:
        return None
    E, rest, last = e[1] + SLIP, b[b.index > e[0]], None
    for ts, r in rest.iterrows():
        if ts.time() >= END:
            break
        if POLL:         # كالمختبر: يفحص السعر مرة كل دقيقة ويخرج بالسعر الموجود حينها
            bid = r.c - SLIP
            if bid <= E * SL or bid >= E * TP:
                return (bid - E) * 100, ts, "وقف" if bid < E else "هدف", E
            last = r.c
            continue
        if r.l - SLIP <= E * SL:
            return (min(E * SL, r.o - SLIP) - E) * 100, ts, "وقف", E
        if r.h - SLIP >= E * TP:
            return (max(E * TP, r.o - SLIP) - E) * 100, ts, "هدف", E
        last = r.c
    px = max((e[1] if last is None else last) - SLIP, 0)
    return (px - E) * 100, datetime.combine(t.date(), END, NY), "15:55", E


def book(T, flip):
    """نسخة: flip(صف) → اعكس؟. تترك الدخول المعارض لمركز مفتوح (الشرعي)."""
    rows, open_ = [], []
    for r in T.itertuples():
        f = bool(flip(r))
        side = ("PUT" if r.side == "CALL" else "CALL") if f else r.side
        usd, ex = (r.flip_usd, r.flip_exit) if f else (r.orig_usd, r.orig_exit)
        open_ = [(s, x) for s, x in open_ if x > r.t]
        if any(s != side for s, _ in open_):
            continue
        open_.append((side, ex))
        rows.append({"day": r.day, "flip": f, "usd": usd})
    return pd.DataFrame(rows)


def main(out):
    import yfinance as yf
    T = pd.read_csv(os.path.join(DATA, "mgt_lab", "trades.csv"))
    T = T[(T.vid == "s0") & (T.sess != "gth") & (T.tdate >= "2026-11-13") & (T.tdate <= "2026-12-09")].copy()
    T["t"] = pd.to_datetime(T["t"], utc=True).dt.tz_convert(NY)
    T = T[T.t.dt.time >= dtime(9, 30)].sort_values("t")
    T["day"] = T.t.dt.date
    res = []
    for day, g in T.groupby("day"):
        want = set()
        for r in g.itertuples():
            opp, base = ("PUT", -1) if r.side == "CALL" else ("CALL", 1), round(r.S / 5) * 5
            want |= {occ(day, opp[0], base + opp[1] * 5 * k) for k in range(0, 25)} | {occ(day, r.side, r.strike)}
        B = fetch(want, day)
        for r in g.itertuples():
            o = B.get(occ(day, r.side, r.strike))
            a = play(o, r.t) if o is not None else None
            side, sg, cand = ("PUT", -1, []) if r.side == "CALL" else ("CALL", 1, [])
            for k in range(0, 25):
                K = round(r.S / 5) * 5 + sg * 5 * k
                if (K - r.S) * sg <= 0 or occ(day, side, K) not in B:
                    continue
                e = entry_bar(B[occ(day, side, K)], r.t)
                if e:
                    cand.append((abs(e[1] + SLIP - PX), K))
            f = play(B[occ(day, side, min(cand)[1])], r.t) if cand else None
            if a is None or f is None:
                print("بلا شموع:", r.t, r.side, r.strike, a is None, f is None)
                continue
            res.append({"t": r.t, "day": str(day), "side": r.side, "strike": r.strike, "real_usd": r.usd, "real_entry": r.entry, "orig_entry": a[3], "orig_usd": a[0], "orig_exit": a[1], "orig_why": a[2],
                        "flip_strike": min(cand)[1], "flip_entry": f[3], "flip_usd": f[0], "flip_exit": f[1], "flip_why": f[2]})
    R = pd.DataFrame(res)
    D = yf.download("^GSPC", start="2026-09-01", end="2026-12-10", progress=False, auto_adjust=False)
    D.columns = [c[0] for c in D.columns]
    rng = D.High - D.Low
    nar = {str(i.date()): bool(rng.iloc[k - 3:k].mean() < rng.iloc[k - 20:k].median()) for k, i in enumerate(D.index) if k >= 20}
    eff = {str(i.date()): abs(x.Close - x.Open) / (x.High - x.Low) for i, x in D.iterrows()}
    L = pd.read_csv(os.path.join(DATA, "regime", "log.csv"), on_bad_lines="skip")
    L["time"] = pd.to_datetime(L["time"], utc=True).dt.tz_convert(NY)
    L = L.sort_values("time")

    def live(t):
        x = L[(L.time <= t) & (L.time >= t - timedelta(minutes=20))]
        return len(x) > 0 and x.regime.iloc[-1] == "تذبذب"
    R["live"], R["narrow"] = [live(t) for t in R.t], R.day.map(nar)
    R["after"] = R.day.map(eff) < 0.35
    R.to_csv(os.path.join(out, "v9_flip_trades.csv"), index=False)
    print(f"دخولات {len(T)} | لها شموع {len(R)} | أيام {R.day.nunique()}")
    print(f"s0 الحقيقي {R.real_usd.sum():+.0f} | s0 المعاد {R.orig_usd.sum():+.0f} | اتفاق الإشارة {((R.real_usd > 0) == (R.orig_usd > 0)).mean():.0%}")
    w = R.real_usd > 0
    print(f"دخول حقيقي {R.real_entry.mean():.2f} معاد {R.orig_entry.mean():.2f} | رابحة حقيقي {R.real_usd[w].mean():+.0f} معاد {R.orig_usd[w].mean():+.0f} | خاسرة {R.real_usd[~w].mean():+.0f} معاد {R.orig_usd[~w].mean():+.0f} | إشارة مختلفة {((R.orig_usd > 0) != w).sum()}")
    for n, f in (("s0 الأصل", lambda r: False), ("أ) كاشف البوت الحي", lambda r: r.live), ("ب) يوم ضيق", lambda r: r.narrow),
                 ("مرجع: عكس الكل", lambda r: True), ("مرجع: تذبذب معروف بعد الإغلاق", lambda r: r.after)):
        b = book(R, f)
        d, x = b.groupby("day").usd.sum(), b[b.flip]
        print(f"{n} | صفقات {len(b)} صافي {b.usd.sum():+.0f} أسوأ يوم {d.min():+.0f} | معكوسة {len(x)} صافي {x.usd.sum():+.0f} رابحة {(x.usd > 0).mean() if len(x) else 0:.0%}")
    for c in ("live", "narrow", "after"):
        for v, g in R.groupby(c):
            print(c, v, f"n={len(g)} أيام={g.day.nunique()} حقيقي {g.real_usd.sum():+.0f} أصل {g.orig_usd.sum():+.0f} عكس {g.flip_usd.sum():+.0f} رابحة أصل {(g.orig_usd > 0).mean():.0%} عكس {(g.flip_usd > 0).mean():.0%}")
    g = R.groupby("day").agg(n=("side", "size"), real=("real_usd", "sum"), orig=("orig_usd", "sum"), flip=("flip_usd", "sum"), live=("live", "sum"), narrow=("narrow", "first"), after=("after", "first"))
    print(g.round(0).to_string())


if __name__ == "__main__":
    main(sys.argv[1])
