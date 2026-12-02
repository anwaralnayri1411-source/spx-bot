#!/usr/bin/env python3
"""H-PCS4 (مسجّل مسبقاً في CLAUDE.md 3/12/2026): فلتر نظام التذبذب (VIX/VIX3M، مستوى VIX) لسبريد PUT.
الاختيار على 2019–2023 (تسعير نظري كـH-PCS3)، والحكم بأسعار 2024–26 الحقيقية من pcs2_trades.csv. لا يستدعي Alpaca.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/pcs4.py
"""
import os
import sys
from datetime import date

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcs  # noqa: E402
import pcs3  # noqa: E402
import sip  # noqa: E402

OUT = os.path.join(HERE, "pcs4_results.md")
FILTERS = ("none", "ts100", "ts95", "vix15")


def vol_regime():
    import yfinance as yf
    x = yf.download(["^VIX", "^VIX3M"], start="2018-06-01", progress=False, auto_adjust=False)["Close"].dropna()
    x = x.shift(1).dropna()  # إغلاق اليوم السابق
    return {z.strftime("%Y-%m-%d"): (float(r["^VIX"]), float(r["^VIX"] / r["^VIX3M"])) for z, r in x.iterrows()}


def ok(G, d, f):
    if d not in G:
        return False
    v, ts = G[d]
    return {"none": True, "ts100": ts < 1.0, "ts95": ts < 0.95, "vix15": v >= 15}[f]


def main():
    D = pcs3.spy_daily()
    G = vol_regime()
    days = [d for d in D.index if "2019-01-01" <= d <= "2023-12-31"]
    wk = [i for i in range(1, len(days)) if date.fromisoformat(days[i]).isocalendar()[:2] != date.fromisoformat(days[i - 1]).isocalendar()[:2]]
    rows = []
    for i in wk:
        d0 = days[i]
        e = pcs.expiry(date.fromisoformat(d0))
        if e is None or d0 not in G or pd.isna(D.p10.get(d0)):
            continue
        j = i
        while j + 1 < len(days) and (e - date.fromisoformat(days[j])).days >= 21:
            j += 1
        dx = days[j]
        if dx not in G:
            continue
        S, K1, K2 = D.p10[d0], round(0.95 * D.p10[d0]), round(0.90 * D.p10[d0])
        T0, T1 = (e - date.fromisoformat(d0)).days / 365, (e - date.fromisoformat(dx)).days / 365
        v0, v1 = G[d0][0] / 100, G[dx][0] / 100
        a0, b0 = pcs3.bs_put(S, K1, T0, v0 + 0.02), pcs3.bs_put(S, K2, T0, v0 + 0.05)
        Sx = D.c[dx]
        a1, b1 = pcs3.bs_put(Sx, K1, T1, v1 + 0.02), pcs3.bs_put(Sx, K2, T1, v1 + 0.05)
        hs = 0.01
        credit = a0 * (1 - hs) - b0 * (1 + hs)
        risk = K1 - K2 - credit
        if credit <= 0 or risk <= 0:
            continue
        usd = credit - (a1 * (1 + hs) - b1 * (1 - hs))
        rows.append({"d_in": d0, "r1k": usd / risk * 1000, **{f: ok(G, d0, f) for f in FILTERS}})
    Y = pd.DataFrame(rows)
    L = ["# H-PCS4: فلتر نظام التذبذب لسبريد PUT — نتائج آلية", "", "## الاختيار: 2019–2023 بتسعير نظري (SPY، لكل 1,000$ مخاطرة)", "",
         "| الفلتر | صفقات | الصافي $ | عامل الربح | رابحة | 2020 | 2022 |", "|---|---|---|---|---|---|---|"]
    pf = {}
    for f in FILTERS:
        x = Y[Y[f]]
        s = sip.st(x.r1k, x.d_in.to_numpy())
        pf[f] = s["pf"] if s["n"] >= 100 else -1
        L.append(f"| {f} | {s['n']} | {s['net']:+,.0f} | {s['pf']:.2f} | {s['win']:.0%} | {x[x.d_in.str[:4] == '2020'].r1k.sum():+,.0f} | {x[x.d_in.str[:4] == '2022'].r1k.sum():+,.0f} |")
    best = max(pf, key=pf.get)
    R0 = pd.read_csv(os.path.join(sip.DATA, "pcs2_trades.csv"))
    L += ["", "## وصفي: كل الفلاتر على الأسعار الحقيقية 2024–26 (لا يدخل في الحكم)", "",
          "| الفلتر | صفقات | 2024 | 2025 | 2026 | عامل الربح |", "|---|---|---|---|---|---|"]
    for f in FILTERS:
        x = R0[R0.d_in.map(lambda d: ok(G, d, f))]
        s = sip.st(x.r1k, x.x.to_numpy())
        yr = [x[x.d_in.str[:4] == y].r1k.sum() for y in ("2024", "2025", "2026")]
        L.append(f"| {f} | {s['n']} | {yr[0]:+,.0f} | {yr[1]:+,.0f} | {yr[2]:+,.0f} | {s['pf']:.2f} |")
    R = R0[R0.d_in.map(lambda d: ok(G, d, best))]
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
          f"- بالشهر: {', '.join(f'{k} {v:+,.0f}' for k, v in R.groupby(R.d_in.str[:7]).r1k.sum().items())}"]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
