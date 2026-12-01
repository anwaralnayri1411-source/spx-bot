#!/usr/bin/env python3
"""H-ORSYS (مسجّل مسبقاً في CLAUDE.md 1/12/2026): نظام الافتتاح المزدوج بعقود SPXW 0DTE حقيقية. قراءة فقط.

R بيع سبريد خارج نطاق أول 30د ما دام السعر داخله؛ B بيع سبريد مع الكسر؛ Z = R ثم S2×V1؛ Z2 = R ثم B.
يحتاج vehicle_trades.csv من research/vehicle.py.
تشغيل (الخادم، ALPACA): SPXBOT_DATA=/opt/spxbot/data python research/orsys.py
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
import forge as fg  # noqa: E402
import vehicle as vh  # noqa: E402

DATA = vh.DATA
OUT = os.path.join(HERE, "orsys_results.md")
CACHE = os.path.join(DATA, "orsys_cache.pkl")
ROWS = os.path.join(DATA, "orsys_trades.csv")
W, COMM, HS = 20, 0.0065, 0.015
M = fg.M


def slip(x):
    return max(0.05, HS * x)


def spx_daily():
    import yfinance as yf
    x = yf.download(["^GSPC", "SPY"], start="2024-05-01", interval="1d", progress=False, auto_adjust=False)["Close"].dropna()
    return ({d.strftime("%Y-%m-%d"): float(v) for d, v in (x["^GSPC"] / x["SPY"]).items()},
            {d.strftime("%Y-%m-%d"): float(v) for d, v in x["^GSPC"].items()})


def sym(day, put, K):
    return vh.occ(date.fromisoformat(day), -1 if put else 1, K)


def legs(put, edge, h):
    """(سترايك البيع، سترايك الشراء) بعيداً عن السعر."""
    if put:
        ks = math.floor((edge - h) / 5) * 5
        return ks, ks - W
    ks = math.ceil((edge + h) / 5) * 5
    return ks, ks + W


def price(b, t, mode):
    """mode: 'in' أول شمعة تبدأ ≥ t خلال 10د؛ 'out' شمعة t أو آخر إغلاق خلال 15د قبلها، وإلا أول شمعة خلال 30د بعدها."""
    if b is None or b.empty:
        return None
    if mode == "in":
        return vh.px_at(b, t, after=True)
    p = vh.px_at(b, t, after=False)
    if p is None:
        x = b[(b.index > t) & (b.index <= t + pd.Timedelta(minutes=30))]
        p = float(x["o"].iloc[0]) if len(x) else None
    return p


def intrinsic(put, ks, kl, S):
    if put:
        return max(ks - S, 0) - max(kl - S, 0)
    return max(S - ks, 0) - max(S - kl, 0)


def spread_trade(cache, day, put, ks, kl, t_in, t_out, S_out, settle):
    """صافي $ لسبريد دائن واحد. t_out=None ← تسوية بإغلاق SPX."""
    s1, s2 = cache.get(sym(day, put, ks)), cache.get(sym(day, put, kl))
    a, b = price(s1, t_in, "in"), price(s2, t_in, "in")
    if a is None or b is None:
        return None
    credit = (a - slip(a)) - (b + slip(b)) - 2 * COMM
    if credit <= 0.05:
        return None
    fb = 0
    if t_out is None:
        close_cost = intrinsic(put, ks, kl, settle)
    else:
        x, y = price(s1, t_out, "out"), price(s2, t_out, "out")
        if x is None or y is None:
            iv = intrinsic(put, ks, kl, S_out)
            close_cost, fb = iv + 0.5 * (W - iv), 1
        else:
            close_cost = (x + slip(x)) - max(y - slip(y), 0) + 2 * COMM
    return (credit - close_cost) * 100, credit, fb


def day_frame(D, ratio):
    f = ratio / D["f"]
    return D["h"] * f, D["l"] * f, D["c"] * f, D["end"]


def plan_day(D, ratio):
    H, L, C, E = day_frame(D, ratio)
    hi, lo = H[:6].max(), L[:6].min()
    brk = None
    for i in range(6, len(C)):
        if E[i] > M(15, 0):
            break
        if C[i] > hi or C[i] < lo:
            brk = (i, 1 if C[i] > hi else -1)
            break
    return hi, lo, H, L, C, E, brk


def ny(day, minute):
    return vh.ny(day, int(minute))


def main():
    days = [D for D in fg.build_days() if D["day"] >= vh.REAL_FROM]
    ratio, settle = spx_daily()
    days = [D for D in days if D["day"] in ratio]
    V = pd.read_csv(os.path.join(DATA, "vehicle_trades.csv"))
    V = V[(V.sig == "S2") & (V.veh == "V1")].copy()
    V["usd"] = ((V.exit * (1 - vh.HS) - vh.COMM) - (V.entry * (1 + vh.HS) + vh.COMM)) * 100
    s2 = V.groupby("day").usd.apply(list).to_dict()
    # الرموز
    need = {}
    for D in days:
        hi, lo, H, L, C, E, brk = plan_day(D, ratio[D["day"]])
        ss = set()
        for h in (0, 10):
            for put in (True, False):
                edge = lo if put else hi
                ss.update(sym(D["day"], put, k) for k in legs(put, edge, h))
        for put in (True, False):
            edge = (hi if put else lo)
            ss.update(sym(D["day"], put, k) for k in legs(put, edge, 10))
        need[D["day"]] = ss
    cache = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    from stocks_contract_replay import fetch_bars
    for n, (day, ss) in enumerate(sorted(need.items())):
        miss = [s for s in ss if s not in cache]
        if not miss:
            continue
        try:
            got = fetch_bars(miss, ny(day, M(9, 30)).tz_convert("UTC").isoformat(), ny(day, M(16, 5)).tz_convert("UTC").isoformat())
        except Exception as e:  # noqa: BLE001
            print("فشل", day, type(e).__name__)
            continue
        for s in miss:
            cache[s] = got.get(s)
        if n % 50 == 0:
            pickle.dump(cache, open(CACHE, "wb"))
            print("جلب", day, flush=True)
    pickle.dump(cache, open(CACHE, "wb"))
    # المحاكاة
    rows = []
    for D in days:
        day = D["day"]
        hi, lo, H, L, C, E, brk = plan_day(D, ratio[day])
        st = settle[day]
        for T in (M(10, 30), M(11, 0)):
            iT = int(np.where(E == T)[0][0])
            if brk is not None and brk[0] <= iT:
                continue
            put = C[iT] >= (hi + lo) / 2
            for h in (0, 10):
                ks, kl = legs(put, lo if put else hi, h)
                # R: الوقف = كسر في جهة السبريد
                j = next((i for i in range(iT + 1, len(C)) if (C[i] < lo if put else C[i] > hi)), None)
                r = spread_trade(cache, day, put, ks, kl, ny(day, T), None if j is None else ny(day, E[j]), None if j is None else C[j], st)
                if r:
                    rows.append({"sys": f"R T{T // 60}:{T % 60:02d} h{h}", "day": day, "usd": r[0], "credit": r[1], "fb": r[2]})
                # Z/Z2: الخروج عند أي كسر
                jz = brk[0] if brk is not None else None
                rz = spread_trade(cache, day, put, ks, kl, ny(day, T), None if jz is None else ny(day, E[jz]), None if jz is None else C[jz], st)
                if rz:
                    rows.append({"sys": f"Zr T{T // 60}:{T % 60:02d} h{h}", "day": day, "usd": rz[0], "credit": rz[1], "fb": rz[2]})
        # B: بيع مع الكسر (أول كسر فقط ثم ما بعد الوقف بالجهة الأخرى)
        if brk is not None:
            i0, d = brk
            put = d > 0
            ks, kl = legs(put, hi if put else lo, 10)
            mid = (hi + lo) / 2
            j = next((i for i in range(i0 + 1, len(C)) if (C[i] < mid if put else C[i] > mid)), None)
            r = spread_trade(cache, day, put, ks, kl, ny(day, E[i0]), None if j is None else ny(day, E[j]), None if j is None else C[j], st)
            if r:
                rows.append({"sys": "B", "day": day, "usd": r[0], "credit": r[1], "fb": r[2]})
        for u in s2.get(day, []):
            rows.append({"sys": "S2V1", "day": day, "usd": u, "credit": np.nan, "fb": 0})
    X = pd.DataFrame(rows)
    X.to_csv(ROWS, index=False)
    # الأنظمة
    systems = {}
    for k in sorted(set(X.sys)):
        systems[k] = X[X.sys == k][["day", "usd"]]
    for T in ("10:30", "11:00"):
        for h in (0, 10):
            zr = X[X.sys == f"Zr T{T} h{h}"][["day", "usd"]]
            systems[f"Z T{T} h{h} (R ثم شراء الكسر)"] = pd.concat([zr, systems.get("S2V1", zr.iloc[:0])])
            systems[f"Z2 T{T} h{h} (R ثم بيع الكسر)"] = pd.concat([zr, systems.get("B", zr.iloc[:0])])
    L = ["# H-ORSYS: نظام الافتتاح المزدوج — نتائج آلية (عقود SPXW 0DTE حقيقية)", "",
         f"- {len(days)} يوماً ({days[0]['day']}…{days[-1]['day']}). دولار لكل سبريد (عرض {W} نقطة) أو عقد واحد. "
         f"الانزلاق max(0.05$، 1.5%) لكل ساق وجهة + 0.65$. خروج بالتقدير لغياب السعر: {int(X.fb.sum())} صفقة.", "",
         "| النظام | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | 6/2024–2025 | 2026 | أشهر موجبة | أقصى تراجع $ | أسوأ يوم $ | قوي؟ |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    strong = []
    for k, x in systems.items():
        if k.startswith("Zr"):
            continue
        p = x.usd.to_numpy()
        n = len(p)
        g, b = p[p > 0].sum(), -p[p < 0].sum()
        pf = g / b if b else 9.99
        h1, h2 = x[x.day < "2026"].usd.sum(), x[x.day >= "2026"].usd.sum()
        dd_ = x.groupby("day").usd.sum().sort_index()
        eq = dd_.cumsum()
        mon = dd_.groupby(dd_.index.str[:7]).sum()
        ok = n >= 60 and p.sum() > 0 and pf >= 1.2 and h1 > 0 and h2 > 0
        if ok:
            strong.append((k, p.sum()))
        L.append(f"| {k} | {n} | {p.sum():+,.0f} | {p.mean():+,.1f} | {pf:.2f} | {(p > 0).mean():.0%} | {h1:+,.0f} | {h2:+,.0f} | "
                 f"{(mon > 0).sum()} من {len(mon)} | {(eq.cummax() - eq).max():,.0f} | {dd_.min():+,.0f} | {'✅' if ok else '❌'} |")
    L += ["", "## الحكم المسجّل مسبقاً", "",
          ("قوية: " + "، ".join(f"**{k}** ({v:+,.0f}$)" for k, v in sorted(strong, key=lambda z: -z[1]))) if strong else "**لا نظام قوي** ❌"]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
