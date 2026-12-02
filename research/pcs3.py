#!/usr/bin/env python3
"""H-PCS3 (مسجّل مسبقاً في CLAUDE.md 3/12/2026): اختيار فلتر اتجاه لسبريد PUT على 2019–2023 (تسعير نظري)، ثم الحكم بأسعار 2024–26 الحقيقية.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/pcs3.py
"""
import math
import os
import sys
from datetime import date

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import levels_study as ls  # noqa: E402
import pcs  # noqa: E402
import sip  # noqa: E402

OUT = os.path.join(HERE, "pcs3_results.md")
FILTERS = ("none", "sma200", "sma50", "sma20")


def bs_put(S, K, T, v, r=0.04):
    if T <= 0:
        return max(K - S, 0.0)
    d1 = (math.log(S / K) + (r + v * v / 2) * T) / (v * math.sqrt(T))
    d2 = d1 - v * math.sqrt(T)
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))  # noqa: E731
    return K * math.exp(-r * T) * N(-d2) - S * N(-d1)


def spy_daily():
    d = ls.load(ls.DATA)
    g = d.groupby(d.t.dt.date)
    D = g.agg(c=("c", "last"))
    x = d[(d.t.dt.hour == 10) & (d.t.dt.minute == 0)]
    D["p10"] = x.groupby(x.t.dt.date).o.first()
    D.index = [z.isoformat() for z in D.index]
    for n in (20, 50, 200):
        D[f"sma{n}"] = D.c.rolling(n).mean().shift(1)
    D["pc"] = D.c.shift(1)
    return D


def ok(D, d, f):
    if f == "none":
        return True
    return bool(D.pc.get(d) > D[f].get(d)) if pd.notna(D[f].get(d)) else False


def main():
    import yfinance as yf
    D = spy_daily()
    vix = yf.download("^VIX", start="2018-06-01", end="2024-01-31", progress=False, auto_adjust=False)["Close"]
    vix = vix.iloc[:, 0] if hasattr(vix, "columns") else vix
    V = {z.strftime("%Y-%m-%d"): float(v) for z, v in vix.shift(1).dropna().items()}
    days = [d for d in D.index if "2019-01-01" <= d <= "2023-12-31"]
    wk = [i for i in range(1, len(days)) if date.fromisoformat(days[i]).isocalendar()[:2] != date.fromisoformat(days[i - 1]).isocalendar()[:2]]
    rows = []
    for i in wk:
        d0 = days[i]
        e = pcs.expiry(date.fromisoformat(d0))
        if e is None or d0 not in V or pd.isna(D.p10.get(d0)):
            continue
        j = i
        while j + 1 < len(days) and (e - date.fromisoformat(days[j])).days >= 21:
            j += 1
        dx = days[j]
        if dx not in V:
            continue
        S, K1, K2 = D.p10[d0], round(0.95 * D.p10[d0]), round(0.90 * D.p10[d0])
        T0, T1 = (e - date.fromisoformat(d0)).days / 365, (e - date.fromisoformat(dx)).days / 365
        v0, v1 = V[d0] / 100, V[dx] / 100
        a0, b0 = bs_put(S, K1, T0, v0 + 0.02), bs_put(S, K2, T0, v0 + 0.05)
        Sx = D.c[dx]
        a1, b1 = bs_put(Sx, K1, T1, v1 + 0.02), bs_put(Sx, K2, T1, v1 + 0.05)
        hs = 0.01
        credit = a0 * (1 - hs) - b0 * (1 + hs)
        risk = K1 - K2 - credit
        if credit <= 0 or risk <= 0:
            continue
        usd = credit - (a1 * (1 + hs) - b1 * (1 - hs))
        rows.append({"d_in": d0, "r1k": usd / risk * 1000, **{f: ok(D, d0, f) for f in FILTERS}})
    Y = pd.DataFrame(rows)
    L = ["# H-PCS3: فلتر الاتجاه لسبريد PUT — نتائج آلية", "", "## الاختيار: 2019–2023 بتسعير نظري (SPY، لكل 1,000$ مخاطرة)", "",
         "| الفلتر | صفقات | الصافي $ | عامل الربح | رابحة | 2020 | 2022 |", "|---|---|---|---|---|---|---|"]
    pf = {}
    for f in FILTERS:
        x = Y[Y[f]]
        s = sip.st(x.r1k, x.d_in.to_numpy())
        pf[f] = s["pf"] if s["n"] >= 100 else -1
        L.append(f"| {f} | {s['n']} | {s['net']:+,.0f} | {s['pf']:.2f} | {s['win']:.0%} | {x[x.d_in.str[:4] == '2020'].r1k.sum():+,.0f} | {x[x.d_in.str[:4] == '2022'].r1k.sum():+,.0f} |")
    best = max(pf, key=pf.get)
    R = pd.read_csv(os.path.join(sip.DATA, "pcs2_trades.csv"))
    R = R[R.d_in.map(lambda d: ok(D, d, best))]
    L += ["", f"## الحكم بالأسعار الحقيقية (SPY+SPXW) للفلتر المختار: **{best}**", "",
          "| الفترة | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | أقصى تراجع $ | بالإجهاد $ |", "|---|---|---|---|---|---|---|---|"]
    res = {}
    for lab, m in (("2024", R.d_in < "2025"), ("2025", (R.d_in >= "2025") & (R.d_in < "2026")), ("2026", R.d_in >= "2026"), ("الكل", R.d_in >= "2000")):
        x = R[m]
        s = sip.st(x.r1k, x.x.to_numpy())
        res[lab] = (s, x.r1k_s.sum())
        L.append(f"| {lab} | {sip.fmt(s)} | {x.r1k_s.sum():+,.0f} |")
    s, stress = res["الكل"]
    good = s["net"] > 0 and s["pf"] >= 1.2 and all(res[y][0]["net"] > 0 for y in ("2024", "2025", "2026")) and stress > 0
    L += ["", "**الحكم المسجّل مسبقاً:** " + ("**مثبتة** ✅" if good else "**غير مثبتة** ❌"),
          f"- لكل أداة (الكل): {', '.join(f'{r} {R[R.root == r].r1k.sum():+,.0f}' for r in ('SPY', 'SPXW'))}",
          f"- بالشهر: {', '.join(f'{k} {v:+,.0f}' for k, v in R.groupby(R.d_in.str[:7]).r1k.sum().items())}"]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
