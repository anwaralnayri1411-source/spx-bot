#!/usr/bin/env python3
"""H-TREND (قمة السهم + وقف ATR بعقود CALL عميقة مع تدوير) وH-TOM (بداية الشهر على SPY/QQQ). مسجّلتان مسبقاً في CLAUDE.md 3/12/2026. قراءة فقط.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/trend.py
"""
import os
import pickle
import sys
from datetime import date, timedelta
from multiprocessing import Pool

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sip  # noqa: E402
from swing import third_friday  # noqa: E402

OUT = os.path.join(HERE, "trend_results.md")
CACHE = os.path.join(sip.DATA, "trend_cache.pkl")
KS = (3, 5, 8)
HS, COMM, PREM = sip.HS, sip.COMM, 1000.0
NY = "America/New_York"
TOM_SYMS = ("SPY", "QQQ")


def daily(sym):
    df = sip.load(sym)
    g = df.groupby(df.index.date)
    D = g.agg(h=("h", "max"), l=("l", "min"), c=("c", "last"))
    m = df.index.hour * 60 + df.index.minute
    for col, mm in (("p10", 600), ("p1550", 950)):
        x = df[m == mm].o
        D[col] = x.groupby(x.index.date).first()
    D.index = [d.isoformat() for d in D.index]
    pc = D.c.shift(1)
    D["atr"] = pd.concat([D.h - D.l, (D.h - pc).abs(), (D.l - pc).abs()], axis=1).max(axis=1).rolling(14).mean()
    return sym, D


def trend_trades(sym, D, k):
    c, atr, days = D.c.to_numpy(), D.atr.to_numpy(), list(D.index)
    prior = np.maximum.accumulate(np.r_[-np.inf, c[:-1]])           # أعلى إغلاق قبل اليوم
    out, i = [], 252
    while i < len(c) - 2:
        if not (c[i] >= prior[i] and np.isfinite(atr[i])):
            i += 1
            continue
        j0, hc, j = i + 1, -np.inf, i + 1
        while j < len(c) - 1:
            hc = max(hc, c[j])
            if c[j] < hc - k * atr[j]:
                break
            j += 1
        jx = min(j + 1, len(c) - 1)
        out.append({"sym": sym, "k": k, "d_in": days[j0], "d_out": days[jx], "j0": j0, "jx": jx})
        i = jx
    return out


def monthly_far(d):
    for n in range(2, 6):
        y, m = d.year + (d.month - 1 + n) // 12, (d.month - 1 + n) % 12 + 1
        f = third_friday(y, m)
        if 60 <= (f - d).days <= 120:
            return f
    return None


def legs(days, j0, jx):
    """[(يوم البداية، يوم النهاية، الانتهاء)] مع التدوير عند < 21 يوماً."""
    out, a = [], j0
    while a < jx:
        e = monthly_far(date.fromisoformat(days[a]))
        if e is None:
            return None
        b = a + 1
        while b < jx and (e - date.fromisoformat(days[b])).days >= 21:
            b += 1
        out.append((days[a], days[b], e))
        a = b
    return out


def opx(b, day, hh, mm, span=60):
    t = pd.Timestamp(f"{day} {hh:02d}:{mm:02d}", tz=NY)
    x = b[(b.index >= t) & (b.index < t + pd.Timedelta(minutes=span))]
    if len(x):
        return float(x.o.iloc[0])
    x = b[(b.index < t) & (b.index >= t - pd.Timedelta(minutes=span))]
    return float(x.c.iloc[-1]) if len(x) else None


def leg_ret(C, sym, d0, d1, e, S, frac, hh, mm, hs):
    ks = sip.cands(S * frac)
    syms = [sip.occ(sym, f, False, k) for f in (e, e - timedelta(days=1)) for k in ks]
    for d in (d0, d1):
        key = (sym, e, d0, d)
        if key not in C:
            C[key] = sip.fetch(syms, d)
    bi, bo = C[(sym, e, d0, d0)], C[(sym, e, d0, d1)]
    best = None
    for s in syms:
        if s in bi and s in bo:
            a, z = opx(bi[s], d0, hh, mm), opx(bo[s], d1, hh, mm)
            k = int(s[-8:]) / 1000
            if a and z and a > 0.05 and (best is None or abs(k - S * frac) < abs(best[0] - S * frac)):
                best = (k, a, z)
    if not best:
        return None
    _, a, z = best
    return (z * (1 - hs) - COMM) / (a * (1 + hs) + COMM) - 1


def fetch_daily(symbols, d0, d1):
    import json
    import time
    import urllib.parse
    import urllib.request
    out = {}
    q = {"symbols": ",".join(dict.fromkeys(symbols)), "timeframe": "1Day", "start": d0, "end": d1 + "T23:59:00Z", "limit": 10000}
    req = urllib.request.Request("https://data.alpaca.markets/v1beta1/options/bars?" + urllib.parse.urlencode(q),
                                 headers={"APCA-API-KEY-ID": os.getenv("ALPACA_KEY", "").strip(),
                                          "APCA-API-SECRET-KEY": os.getenv("ALPACA_SECRET", "").strip()})
    for a in range(8):
        try:
            j = json.loads(urllib.request.urlopen(req, timeout=40).read())
            break
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(5 * (a + 1))
    else:
        raise RuntimeError(f"فشل جلب اليومي {d0}: {err}")
    for s, b in (j.get("bars") or {}).items():
        out[s] = {x["t"][:10]: float(x.get("vw") or x["c"]) for x in b}
    time.sleep(0.3)
    return out


def leg_ret_d(C, sym, d0, d1, e, S, frac, hs):
    ks = sip.cands(S * frac)
    syms = [sip.occ(sym, f, False, k) for f in (e, e - timedelta(days=1)) for k in ks]
    key = ("D", sym, e, d0, d1)
    if key not in C:
        C[key] = fetch_daily(syms, d0, d1)
    B, best = C[key], None
    for s in syms:
        if s in B and d0 in B[s] and d1 in B[s]:
            k = int(s[-8:]) / 1000
            a, z = B[s][d0], B[s][d1]
            if a > 0.05 and (best is None or abs(k - S * frac) < abs(best[0] - S * frac)):
                best = (k, a, z)
    if not best:
        return None
    _, a, z = best
    return (z * (1 - hs) - COMM) / (a * (1 + hs) + COMM) - 1


def st(x, days):
    return sip.st(pd.Series(x), np.asarray(days))


def main():
    with Pool(2) as p:
        DD = dict(p.map(daily, [s for s in sip.universe()] + [s for s in TOM_SYMS if s not in sip.universe()]))
    C = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    P10 = pd.DataFrame({s: D.p10 for s, D in DD.items() if s not in sip.ETF})
    L = ["# H-TREND + H-TOM — نتائج آلية", ""]

    # ------------------------------------------------ H-TREND
    T = [t for s, D in DD.items() if s not in sip.ETF for k in KS for t in trend_trades(s, D, k)]
    T = pd.DataFrame(T)
    T["pts"] = [DD[r.sym].p10.iloc[r.jx] / DD[r.sym].p10.iloc[r.j0] - 1 for r in T.itertuples()]
    T["ctl"] = [(P10.loc[r.d_out] / P10.loc[r.d_in] - 1).mean() for r in T.itertuples()]
    T["hold"] = T.jx - T.j0
    L += ["## H-TREND وصفي: حركة السهم (بلا كلفة) مقابل متوسط كل الأسهم في التواريخ نفسها", "",
          "| k | الفترة | صفقات | متوسط السهم % | متوسط الضابط % | الفرق % | رابحة | متوسط الأيام |", "|---|---|---|---|---|---|---|---|"]
    for k in KS:
        for lab, m in (("≤2023", T["d_in"] < "2024"), ("2024", (T["d_in"] >= "2024") & (T["d_in"] < "2025")), ("2025–26", T["d_in"] >= "2025")):
            x = T[(T.k == k) & m]
            L.append(f"| {k} | {lab} | {len(x)} | {x.pts.mean() * 100:+.2f} | {x.ctl.mean() * 100:+.2f} | {(x.pts - x.ctl).mean() * 100:+.2f} | {(x.pts > 0).mean():.0%} | {x.hold.mean():.0f} |")
    O = T[(T["d_in"] >= sip.OPT_START) & (T["d_in"] <= sip.END)].copy()
    rows, miss = [], 0
    for r in O.itertuples():
        D = DD[r.sym]
        days = list(D.index)
        jx = min(r.jx, max(i for i, d in enumerate(days) if d <= sip.END))
        lg = legs(days, r.j0, jx) if jx > r.j0 else None
        if not lg:
            miss += 1
            continue
        g, g5 = 1.0, 1.0
        for d0, d1, e in lg:
            S = float(D.p10.loc[d0])
            a = leg_ret_d(C, r.sym, d0, d1, e, S, 0.85, HS)
            b = leg_ret_d(C, r.sym, d0, d1, e, S, 0.85, 0.05)
            if a is None:
                g = None
                break
            g, g5 = g * (1 + a), g5 * (1 + b)
        if g is None:
            miss += 1
            continue
        rows.append({"sym": r.sym, "k": r.k, "d_in": r.d_in, "d_out": days[jx], "legs": len(lg),
                     "usd": (g - 1) * PREM, "usd5": (g5 - 1) * PREM, "pts": r.pts, "ctl": r.ctl})
        if len(rows) % 50 == 0:
            pickle.dump(C, open(CACHE, "wb"))
            print("صفقات الاتجاه", len(rows), flush=True)
    pickle.dump(C, open(CACHE, "wb"))
    R = pd.DataFrame(rows)
    R.to_csv(os.path.join(sip.DATA, "trend_trades.csv"), index=False)
    L += ["", f"## H-TREND بعقود حقيقية (CALL ~0.85×S بسعر vw اليومي، 60–120 يوماً، تدوير < 21 يوماً، قسط 1,000$؛ بلا عقود: {miss})", "",
          "| k | الفترة | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | أقصى تراجع $ | بنصف فرق 5% $ |", "|---|---|---|---|---|---|---|---|---|"]
    for k in KS:
        for lab, m in (("اختيار 2024", R["d_in"] < "2025"), ("اختبار 2025–26", R["d_in"] >= "2025")):
            x = R[(R.k == k) & m]
            L.append(f"| {k} | {lab} | {sip.fmt(st(x.usd, x.d_out))} | {x.usd5.sum():+,.0f} |")
    c24 = {k: R[(R.k == k) & (R["d_in"] < "2025")].usd.sum() for k in KS}
    kb = max(c24, key=c24.get)
    Q = R[(R.k == kb) & (R["d_in"] >= "2025")]
    s = st(Q.usd, Q.d_out)
    y25, y26 = Q[Q["d_in"] < "2026"].usd.sum(), Q[Q["d_in"] >= "2026"].usd.sum()
    strong = s["net"] > 0 and s["pf"] >= 1.2 and y25 > 0 and y26 > 0 and Q.usd5.sum() > 0
    by = Q.groupby("sym").usd.sum().sort_values()
    L += ["", f"**الحكم المسجّل مسبقاً (H-TREND):** المختارة k={kb}؛ الاختبار {sip.fmt(s)}؛ 2025 {y25:+,.0f}$، 2026 {y26:+,.0f}$، بنصف فرق 5% {Q.usd5.sum():+,.0f}$ → "
          + ("**قوية** ✅" if strong else "**ليست قوية** ❌"),
          f"- الضابط في الاختبار: متوسط السهم {Q.pts.mean() * 100:+.2f}% مقابل كل الأسهم {Q.ctl.mean() * 100:+.2f}%.",
          f"- أسوأ 5: {', '.join(f'{i} {v:+,.0f}' for i, v in by.head(5).items())}",
          f"- أفضل 5: {', '.join(f'{i} {v:+,.0f}' for i, v in by.tail(5).items())}",
          f"- بدون أفضل 10 صفقات: {Q.usd.sum() - Q.usd.nlargest(10).sum():+,.0f}$"]

    # ------------------------------------------------ H-TOM
    L += ["", "## H-TOM: بداية الشهر (شراء 15:50 قبل آخر جلسة، بيع 15:50 ثالث جلسة)", "",
          "| الرمز | الفترة | صفقات | متوسط الحركة % | متوسط أي 4 جلسات % | رابحة |", "|---|---|---|---|---|---|"]
    TR = []
    for sym in TOM_SYMS:
        D = DD[sym].dropna(subset=["p1550"])
        days = list(D.index)
        p = D.p1550.to_numpy()
        any4 = np.nanmean(p[4:] / p[:-4] - 1)
        ix = [i for i in range(len(days) - 1) if days[i][:7] != days[i + 1][:7]]
        tt = [(days[i - 1], days[i + 3], p[i - 1], p[i + 3]) for i in ix if i >= 1 and i + 3 < len(days)]
        X = pd.DataFrame(tt, columns=["d_in", "d_out", "a", "z"])
        X["pts"] = X.z / X.a - 1
        for lab, m in (("2019–2023", X["d_in"] < "2024"), ("2024–26", X["d_in"] >= "2024")):
            x = X[m]
            L.append(f"| {sym} | {lab} | {len(x)} | {x.pts.mean() * 100:+.2f} | {any4 * 100:+.2f} | {(x.pts > 0).mean():.0%} |")
        for r in X[(X["d_in"] >= sip.OPT_START) & (X.d_out <= sip.END)].itertuples():
            e = sip.friday_on_or_after(date.fromisoformat(r.d_out) + timedelta(days=7))
            a = leg_ret(C, sym, r.d_in, r.d_out, e, r.a, 0.97, 15, 50, HS)
            b = leg_ret(C, sym, r.d_in, r.d_out, e, r.a, 0.97, 15, 50, 0.05)
            if a is not None:
                TR.append({"sym": sym, "d_in": r.d_in, "d_out": r.d_out, "usd": a * PREM, "usd5": b * PREM})
    pickle.dump(C, open(CACHE, "wb"))
    TR = pd.DataFrame(TR)
    TR.to_csv(os.path.join(sip.DATA, "tom_trades.csv"), index=False)
    L += ["", "| الرمز | الفترة | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | أقصى تراجع $ |", "|---|---|---|---|---|---|---|---|"]
    for sym in TOM_SYMS + ("الاثنان",):
        x0 = TR if sym == "الاثنان" else TR[TR.sym == sym]
        for lab, m in (("2024", x0["d_in"] < "2025"), ("2025–26", x0["d_in"] >= "2025")):
            x = x0[m]
            L.append(f"| {sym} | {lab} | {sip.fmt(st(x.usd, x.d_out))} |")
    Q = TR[TR["d_in"] >= "2025"]
    s = st(Q.usd, Q.d_out)
    y25, y26 = Q[Q["d_in"] < "2026"].usd.sum(), Q[Q["d_in"] >= "2026"].usd.sum()
    strong = s["net"] > 0 and s["pf"] >= 1.2 and y25 > 0 and y26 > 0 and Q.usd5.sum() > 0
    L += ["", f"**الحكم المسجّل مسبقاً (H-TOM):** {sip.fmt(s)}؛ 2025 {y25:+,.0f}$، 2026 {y26:+,.0f}$، بنصف فرق 5% {Q.usd5.sum():+,.0f}$ → "
          + ("**قوية** ✅" if strong else "**ليست قوية** ❌") + f" (عينة صغيرة: {len(Q)} صفقة)"]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
