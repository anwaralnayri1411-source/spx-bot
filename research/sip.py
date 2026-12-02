#!/usr/bin/env python3
"""H-SIP (مسجّل مسبقاً في CLAUDE.md 1/12/2026): كسر افتتاح 5د على «أسهم الحدث» (Zarattini/Barbon/Aziz 2024) بعقود الشركات الحقيقية. قراءة فقط.

المرحلة 1: إشارات ونتائج بالنقاط لكل (يوم، سهم) من شموع bars_5m.  المرحلة 2: تسعير العقود من Alpaca (2/2024 فصاعداً).
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/sip.py
"""
import glob
import json
import os
import pickle
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from multiprocessing import Pool

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
BARS = os.path.join(DATA, "bars_5m")
OUT = os.path.join(HERE, os.getenv("SIP_OUT", "sip_results.md"))
CACHE = os.path.join(DATA, "sip_opt_cache.pkl")
KS = (0.10, 0.25, 0.50)
NS = (5, 10)
EXPS = ("wk", "nx")
HS, COMM = float(os.getenv("SIP_HS", 0.025)), 0.0065
OPT_START, SEL_END, END = "2024-02-01", "2024-12-31", "2026-11-25"
STEPS = (0.5, 1.0, 2.5, 5.0, 10.0)
ETF = {"QQQ", "IWM", "DIA", "SPY", "GLD", "IBIT", "IEF", "SHY", "TLT", "USO", "SMH"}


def universe():
    import stocks_bot as sb
    u = list(sb.WATCHLIST) + [t for t in sb.EXTRA if t not in sb.WATCHLIST]
    return [t for t in u if os.path.exists(os.path.join(BARS, f"{t}.csv.gz"))]


def load(sym):
    df = pd.read_csv(os.path.join(BARS, f"{sym}.csv.gz"))
    df.index = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York")
    m = df.index.hour * 60 + df.index.minute
    return df[(m >= 570) & (m < 960)][["o", "h", "l", "c", "v"]].astype(float)


def per_symbol(sym):
    """صف لكل يوم: الميزات + لكل k (دخول، خروج، سبب). لا نظرة لاحقة: كل الميزات من الأيام السابقة وأول شمعة."""
    df = load(sym)
    days = df.groupby(df.index.date)
    D = days.agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), v=("v", "sum"))
    fv = days["v"].first()
    pc = D["c"].shift(1)
    tr = pd.concat([D.h - D.l, (D.h - pc).abs(), (D.l - pc).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean().shift(1)
    av = D.v.rolling(14).mean().shift(1)
    rv = fv / fv.rolling(14).mean().shift(1)
    rows = []
    for d, g in days:
        if len(g) < 40 or pd.isna(atr.get(d)) or pd.isna(rv.get(d)):
            continue
        o, h, l, c = (g[x].to_numpy() for x in "ohlc")
        if g.index[0].hour * 60 + g.index[0].minute != 570:
            continue
        dr = 1 if c[0] > o[0] else (-1 if c[0] < o[0] else 0)
        r = {"day": d.isoformat(), "sym": sym, "rv": float(rv[d]), "atr": float(atr[d]), "px": float(o[0]),
             "ok": int(o[0] > 5 and atr[d] >= 0.5 and av[d] >= 1e6), "d": dr}
        hi, lo = h[0], l[0]
        mins = g.index.hour * 60 + g.index.minute
        ie = None
        if dr:
            for i in range(1, len(g) - 1):
                if mins[i] + 5 > 720:
                    break
                if (dr > 0 and c[i] > hi) or (dr < 0 and c[i] < lo):
                    ie = i + 1
                    break
        if ie is not None and mins[ie] < 955:
            E = o[ie]
            r.update(te=g.index[ie], E=float(E))
            for k in KS:
                st = E - dr * k * r["atr"]
                ex, tx, why = None, None, "eod"
                for j in range(ie, len(g)):
                    if mins[j] >= 955:
                        ex, tx = o[j], g.index[j]
                        break
                    if (dr > 0 and l[j] <= st) or (dr < 0 and h[j] >= st):
                        ex = min(st, o[j]) if dr > 0 else max(st, o[j])
                        tx, why = g.index[j], "stop"
                        break
                if ex is None:
                    ex, tx = c[-1], g.index[-1]
                r[f"x{k}"], r[f"tx{k}"], r[f"w{k}"] = float(ex), tx, why
        rows.append(r)
    return rows


def signals():
    with Pool(2) as p:
        res = p.map(per_symbol, universe())
    X = pd.DataFrame([r for rr in res for r in rr])
    X = X[(X.ok == 1) & (X.rv >= 1) & (X.d != 0)].copy()
    X["rank"] = X.groupby("day").rv.rank(ascending=False, method="first")
    return X[X["rank"] <= max(NS)]


# ---------------------------------------------------------------- العقود
def friday_on_or_after(d):
    return d + timedelta(days=(4 - d.weekday()) % 7)


def occ(t, exp, put, k):
    return f"{t}{exp.strftime('%y%m%d')}{'P' if put else 'C'}{int(round(k * 1000)):08d}"


def cands(S):
    out = set()
    for s in STEPS:
        b = round(S / s) * s
        out.update(round(x, 3) for x in (b - s, b, b + s) if x > 0)
    return sorted(out, key=lambda x: abs(x - S))[:6]


def fetch(symbols, day):
    out, syms = {}, list(dict.fromkeys(symbols))
    for i in range(0, len(syms), 100):
        page = None
        while True:
            q = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "5Min", "start": f"{day}T13:30:00Z",
                 "end": f"{day}T21:00:00Z", "limit": 10000}
            if page:
                q["page_token"] = page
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
                raise RuntimeError(f"فشل جلب العقود {day}: {err}")
            for s, b in (j.get("bars") or {}).items():
                out.setdefault(s, []).extend(b)
            page = j.get("next_page_token")
            if not page:
                break
        time.sleep(0.25)
    res = {}
    for s, b in out.items():
        df = pd.DataFrame(b)
        df.index = pd.to_datetime(df["t"]).dt.tz_convert("America/New_York")
        res[s] = df.sort_index()[["o", "h", "l", "c"]]
    return res


def exps(d):
    f = friday_on_or_after(d)
    return {"wk": f, "nx": friday_on_or_after(d + timedelta(days=7))}


def opt_cache(X):
    C = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    T = X[(X.day >= OPT_START) & (X.day <= END) & X.te.notna()]
    for day, g in T.groupby("day"):
        if day in C:
            continue
        d = date.fromisoformat(day)
        want = []
        for _, r in g.iterrows():
            for e in exps(d).values():
                for f in (e, e - timedelta(days=1)):          # جمعة عطلة → الخميس
                    want += [occ(r.sym, f, r.d < 0, k) for k in cands(r.E)]
        C[day] = fetch(want, day)
        if len(C) % 20 == 0:
            pickle.dump(C, open(CACHE, "wb"))
            print("أيام العقود", len(C), flush=True)
    pickle.dump(C, open(CACHE, "wb"))
    return C


def px(b, t, entry):
    if entry:
        x = b[(b.index >= t) & (b.index <= t + pd.Timedelta(minutes=10))]
        return float(x.o.iloc[0]) if len(x) else None
    x = b[(b.index >= t) & (b.index <= t + pd.Timedelta(minutes=5))]
    if len(x):
        return float(x.o.iloc[0])
    x = b[(b.index < t) & (b.index >= t - pd.Timedelta(minutes=15))]
    return float(x.c.iloc[-1]) if len(x) else None


def price(X, C, hs=HS):
    rows = []
    T = X[(X.day >= OPT_START) & (X.day <= END) & X.te.notna()]
    for _, r in T.iterrows():
        bars = C.get(r.day, {})
        d = date.fromisoformat(r.day)
        for en, e in exps(d).items():
            best = None
            for f in (e, e - timedelta(days=1)):
                for k in cands(r.E):
                    s = occ(r.sym, f, r.d < 0, k)
                    if s in bars and px(bars[s], r.te, True) is not None:
                        if best is None or abs(k - r.E) < abs(best[1] - r.E):
                            best = (s, k)
                if best:
                    break
            if not best:
                continue
            b = bars[best[0]]
            a = px(b, r.te, True)
            for k in KS:
                tx = r[f"tx{k}"]
                # الوقف: خروج عند إغلاق شمعة الوقف (البوت يرى الإغلاق)؛ النهاية: افتتاح 15:55
                z = px(b, tx + pd.Timedelta(minutes=5), False) if r[f"w{k}"] == "stop" else px(b, tx, False)
                if z is None:
                    continue
                usd = ((z * (1 - hs) - COMM) - (a * (1 + hs) + COMM)) * 100
                rows.append({"day": r.day, "sym": r.sym, "d": r.d, "rank": r["rank"], "exp": en, "k": k, "sym_o": best[0],
                             "a": a, "z": z, "usd": usd, "ret": usd / (a * (1 + hs) * 100 + COMM * 100)})
    return pd.DataFrame(rows)


def st(p, days=None):
    p = np.asarray(p, float)
    if not len(p):
        return {"n": 0, "net": 0, "pf": 0, "win": 0, "avg": 0, "dd": 0}
    g, b = p[p > 0].sum(), -p[p < 0].sum()
    eq = (pd.Series(p, index=days).groupby(level=0).sum().sort_index().cumsum() if days is not None else pd.Series(p.cumsum()))
    return {"n": len(p), "net": p.sum(), "pf": g / b if b else 9.99, "win": (p > 0).mean(), "avg": p.mean(),
            "dd": (eq.cummax() - eq).max()}


def fmt(s):
    return f"{s['n']} | {s['net']:+,.0f} | {s['avg']:+,.0f} | {s['pf']:.2f} | {s['win']:.0%} | {s['dd']:,.0f}"


def main():
    t0 = time.time()
    X = signals()
    pickle.dump(X, open(os.path.join(DATA, "sip_signals.pkl"), "wb"))
    print("إشارات", len(X), f"{time.time() - t0:.0f}s", flush=True)
    L = ["# H-SIP: أسهم الحدث + كسر الافتتاح — نتائج آلية", "",
         f"- {X.sym.nunique()} سهماً، {X.day.nunique()} يوماً، {len(X)} مرشحاً (أعلى {max(NS)} RV يومياً)، منها بدخول {X.te.notna().sum()}.", "",
         "## وصفي: بالنقاط على السهم (وحدات ATR، بلا كلفة)", "", "| N | k | الفترة | صفقات | متوسط R | رابحة |", "|---|---|---|---|---|---|"]
    T = X[X.te.notna()].copy()
    for n in NS:
        for k in KS:
            R = T[T["rank"] <= n]
            r = R.d * (R[f"x{k}"] - R.E) / R.atr
            for lab, m in (("2019–2023", R.day < "2024"), ("2024", (R.day >= "2024") & (R.day < "2025")), ("2025–26", R.day >= "2025")):
                L.append(f"| {n} | {k} | {lab} | {m.sum()} | {r[m].mean():+.3f} | {(r[m] > 0).mean():.0%} |")
    C = opt_cache(X)
    P = price(X, C)
    P.to_csv(os.path.join(DATA, "sip_trades.csv"), index=False)
    L += ["", f"## العقود الحقيقية (نصف فرق {HS:.1%})", "", "| N | k | الانتهاء | الفترة | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | أقصى تراجع $ |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    sel = []
    for n in NS:
        for k in KS:
            for e in EXPS:
                Q = P[(P["rank"] <= n) & (P.k == k) & (P.exp == e)]
                a, b = Q[Q.day <= SEL_END], Q[Q.day > SEL_END]
                sa, sb = st(a.usd, a.day.to_numpy()), st(b.usd, b.day.to_numpy())
                sel.append(((n, k, e), sa["net"]))
                L.append(f"| {n} | {k} | {e} | اختيار 2024 | {fmt(sa)} |")
                L.append(f"| | | | اختبار 2025–26 | {fmt(sb)} |")
    best = max(sel, key=lambda x: x[1])[0]
    n, k, e = best
    Q = P[(P["rank"] <= n) & (P.k == k) & (P.exp == e) & (P.day > SEL_END)]
    s = st(Q.usd, Q.day.to_numpy())
    y25, y26 = Q[Q.day < "2026"].usd.sum(), Q[Q.day >= "2026"].usd.sum()
    a5 = ((Q.z * 0.95 - COMM) - (Q.a * 1.05 + COMM)) * 100
    strong = s["net"] > 0 and s["pf"] >= 1.2 and y25 > 0 and y26 > 0 and a5.sum() > 0
    L += ["", "## الحكم المسجّل مسبقاً", "",
          f"المختارة على 2024: N={n}، k={k}، {e}. الاختبار: {fmt(s)}؛ 2025 {y25:+,.0f}$، 2026 {y26:+,.0f}$، بنصف فرق 5%: {a5.sum():+,.0f}$ → "
          + ("**قوية** ✅" if strong else "**ليست قوية** ❌"), "",
          "### وصفي للمختارة: الجهة وأفضل/أسوأ الأسهم (الاختبار)", ""]
    for dd, nm in ((1, "CALL"), (-1, "PUT")):
        L.append(f"- {nm}: {fmt(st(Q[Q.d == dd].usd))}")
    by = Q.groupby("sym").usd.sum().sort_values()
    L.append(f"- أسوأ 5: {', '.join(f'{i} {v:+,.0f}' for i, v in by.head(5).items())}")
    L.append(f"- أفضل 5: {', '.join(f'{i} {v:+,.0f}' for i, v in by.tail(5).items())}")
    top = Q.usd.sort_values(ascending=False)
    L.append(f"- بدون أفضل 10 صفقات: {Q.usd.sum() - top.head(10).sum():+,.0f}$")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
