#!/usr/bin/env python3
"""H-OPT0 (مسجّل مسبقاً في CLAUDE.md 2/12/2026): إشارات الكتالوج بعقود SPXW 0DTE حقيقية (بيع سبريد/عكسه/شراء). قراءة فقط.
تشغيل (الخادم بعد الإغلاق، ALPACA): SPXBOT_DATA=/opt/spxbot/data python research/opt0.py
"""
import math
import os
import pickle
import sys
from datetime import date

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import catalog2 as c2  # noqa: E402
import orsys as ors  # noqa: E402
import vehicle as vh  # noqa: E402

OUT = os.path.join(HERE, "opt0_results.md")
CACHE = os.path.join(vh.DATA, "opt0_cache.pkl")
ROWS = os.path.join(vh.DATA, "opt0_trades.csv")
FROM = "2024-06-01"
SIGS = {"A": "S3 في VIX<15", "B": "S4 في VIX 15–20", "C": "S12 NR7+نطاق 30د", "D": "S3 في الافتتاح العادي", "E": "S10م في الافتتاح المتذبذب"}


def tmin(k):
    return 9 * 60 + 35 + 5 * k


def walk_k(a, k, d, stop=None, tgt=None):
    return cat.walk(a, k, d, stop=stop, tgt=tgt)[1]


def sig_s3(a):
    d = int(np.sign(a[11, 3] - a[0, 0]))
    return (d, 11, 77) if d else None


def sig_s4(a, vw):
    hi, lo = a[:3, 1].max(), a[:3, 2].min()
    mid = (hi + lo) / 2
    cb = ca = False
    for k in range(5, 77, 3):
        c = a[k, 3]
        if c > hi and vw[k] > mid and not cb:
            return 1, k, walk_k(a, k, 1, stop=lo, tgt=c + 2 * (c - lo))
        if c < lo and vw[k] < mid and not ca:
            return -1, k, walk_k(a, k, -1, stop=hi, tgt=c - 2 * (hi - c))
        cb, ca = cb or c < lo, ca or c > hi
    return None


def sig_s12(a, nr7):
    if not nr7:
        return None
    hi, lo = a[:6, 1].max(), a[:6, 2].min()
    for k in range(6, 54):
        c = a[k, 3]
        if c > hi:
            return 1, k, walk_k(a, k, 1, stop=lo)
        if c < lo:
            return -1, k, walk_k(a, k, -1, stop=hi)
    return None


def sig_s10m(a, P):
    """عكس S10: الخروج وقت خروج S10 الأصلية."""
    hi, lo = P[:, 1].max(), P[:, 2].min()
    for k in range(2, 54):
        c = a[k, 3]
        if c > hi:
            return -1, k, walk_k(a, k, 1, stop=hi * 0.998)
        if c < lo:
            return 1, k, walk_k(a, k, -1, stop=lo * 1.002)
    return None


def signals():
    D = cat.load_days()
    V = cat.vix_prev()
    days = sorted(D)
    rng = {d: D[d][:, 1].max() - D[d][:, 2].min() for d in days}
    r30 = {d: (D[d][:6, 1].max() - D[d][:6, 2].min()) / D[d][0, 0] for d in days}
    T = []
    for i in range(20, len(days)):
        day, prev = days[i], days[i - 1]
        if day < FROM or day not in V:
            continue
        a, vix = D[day], V[day]
        rb = c2.rbucket(r30[day] / np.median([r30[z] for z in days[i - 20:i]]))
        nr7 = rng[prev] <= min(rng[z] for z in days[i - 7:i])
        cand = {"A": sig_s3(a) if vix < 15 else None, "B": sig_s4(a, cat.vwap(a)) if 15 <= vix < 20 else None,
                "C": sig_s12(a, nr7), "D": sig_s3(a) if rb == "عادي" else None,
                "E": sig_s10m(a, D[prev]) if rb == "متذبذب" else None}
        for s, v in cand.items():
            if v:
                d, k0, k1 = v
                T.append({"sig": s, "day": day, "d": d, "k0": k0, "k1": k1, "spy": a[k0, 3], "vix": vix})
    return pd.DataFrame(T)


def plan(t, ratio_prev):
    S = t.spy * ratio_prev
    rem = (16 * 60 - tmin(t.k0)) / (390 * 252)
    h = 0.52 * t.vix / 100 * math.sqrt(rem) * S
    put = t.d == 1
    sell, opp = ors.legs(put, S, h), ors.legs(not put, S, h)
    buy = vh.occ(date.fromisoformat(t.day), t.d, round(S / 5) * 5)
    syms = [ors.sym(t.day, put, k) for k in sell] + [ors.sym(t.day, not put, k) for k in opp] + [buy]
    return put, sell, opp, buy, syms


def fetch(plans):
    from stocks_contract_replay import fetch_bars
    cache = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    by_day = {}
    for day, syms in plans:
        by_day.setdefault(day, set()).update(syms)
    for n, (day, syms) in enumerate(sorted(by_day.items())):
        need = [s for s in syms if s not in cache]
        if not need:
            continue
        a, b = vh.ny(day, 570).tz_convert("UTC").isoformat(), vh.ny(day, 965).tz_convert("UTC").isoformat()
        try:
            got = fetch_bars(need, a, b)
        except Exception as e:  # noqa: BLE001
            print("فشل", day, type(e).__name__, flush=True)
            continue
        for s in need:
            cache[s] = got.get(s)
        if n % 25 == 0:
            pickle.dump(cache, open(CACHE, "wb"))
            print("جلب", day, len(cache), flush=True)
    pickle.dump(cache, open(CACHE, "wb"))
    return cache


def pst(p):
    p = np.asarray(p, float)
    g, b = p[p > 0].sum(), -p[p < 0].sum()
    return len(p), p.sum(), (p.mean() if len(p) else 0), (g / b if b else 9.99), ((p > 0).mean() if len(p) else 0)


def main():
    T = signals()
    ratio, spx = ors.spx_daily()
    rd = sorted(ratio)
    prev_ratio = {rd[i]: ratio[rd[i - 1]] for i in range(1, len(rd))}
    T = T[T.day.isin(prev_ratio.keys()) & T.day.isin(spx.keys())].reset_index(drop=True)
    P = [plan(t, prev_ratio[t.day]) for t in T.itertuples()]
    cache = fetch([(t.day, p[4]) for t, p in zip(T.itertuples(), P)])
    rows = []
    for t, (put, sell, opp, buy, _) in zip(T.itertuples(), P):
        tin, tout = vh.ny(t.day, tmin(t.k0)), vh.ny(t.day, min(tmin(t.k1), 955))
        for veh, p_, lg in (("SELL", put, sell), ("OPP", not put, opp)):
            r = ors.spread_trade(cache, t.day, p_, lg[0], lg[1], tin, None, None, spx[t.day])
            if r:
                rows.append({"sig": t.sig, "veh": veh, "day": t.day, "usd": r[0], "r1k": r[0] / ((ors.W - r[1]) * 100) * 1000})
        b = cache.get(buy)
        pe, px = vh.px_at(b, tin), vh.px_at(b, tout, after=False)
        if pe and px is not None and pe > 0.2:
            rows.append({"sig": t.sig, "veh": "BUY", "day": t.day, "usd": None, "r1k": vh.ret(pe, px) * 1000})
    R = pd.DataFrame(rows)
    R.to_csv(ROWS, index=False)
    L = ["# H-OPT0: إشارات الكتالوج بعقود SPXW 0DTE حقيقية — نتائج آلية", "",
         f"- الفترة {T.day.min()} → {T.day.max()}. المقياس: $ لكل 1,000$ مخاطرة (السبريد) أو لكل 1,000$ قسط (الشراء).", "",
         "| الإشارة | الأداة | صفقات | الصافي (لكل 1,000$) | متوسط | عامل الربح | رابحة | 6/2024–2025 | 2026 | الحكم |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for s in SIGS:
        net, res = {}, {}
        for veh in ("SELL", "OPP", "BUY"):
            x = R[(R.sig == s) & (R.veh == veh)] if len(R) else R
            n, tot, avg, pf, win = pst(x.r1k) if len(x) else (0, 0, 0, 0, 0)
            h1, h2 = (x[x.day < "2026"].r1k.sum(), x[x.day >= "2026"].r1k.sum()) if len(x) else (0, 0)
            net[veh] = tot
            res[veh] = (n, tot, avg, pf, win, h1, h2, n >= 40 and tot > 0 and pf >= 1.2 and h1 > 0 and h2 > 0)
        res["SELL"] = res["SELL"][:7] + (res["SELL"][7] and net["SELL"] > net["OPP"],)
        for veh, (n, tot, avg, pf, win, h1, h2, ok) in res.items():
            L.append(f"| {s} {SIGS[s]} | {veh} | {n} | {tot:+,.0f} | {avg:+.0f} | {pf:.2f} | {win:.0%} | {h1:+,.0f} | {h2:+,.0f} | {'✅' if ok else '❌'} |")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
