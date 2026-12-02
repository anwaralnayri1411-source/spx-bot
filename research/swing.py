#!/usr/bin/env python3
"""H-SWING (مسجّل مسبقاً في CLAUDE.md 1/12/2026): ارتداد Connors RSI(2) فوق SMA200 بعقود شهرية داخل المال حقيقية. قراءة فقط.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/swing.py
"""
import os
import pickle
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sip  # noqa: E402

OUT = os.path.join(HERE, "swing_results.md")
CACHE = os.path.join(sip.DATA, "swing_opt_cache.pkl")
HS, COMM = sip.HS, sip.COMM


def rsi2(c):
    d = c.diff()
    up, dn = d.clip(lower=0), -d.clip(upper=0)
    a, b = up.ewm(alpha=0.5, adjust=False).mean(), dn.ewm(alpha=0.5, adjust=False).mean()
    return 100 - 100 / (1 + a / b.replace(0, np.nan))


def third_friday(y, m):
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def monthly(d):
    for k in range(4):
        y, m = d.year + (d.month - 1 + k) // 12, (d.month - 1 + k) % 12 + 1
        f = third_friday(y, m)
        if 25 <= (f - d).days <= 50:
            return f
    return None


def trades_for(sym):
    df = sip.load(sym)
    g = df.groupby(df.index.date)
    D = g.agg(c=("c", "last"))
    at10 = g.apply(lambda x: x[(x.index.hour == 10) & (x.index.minute == 0)].o.iloc[0] if ((x.index.hour == 10) & (x.index.minute == 0)).any() else np.nan)
    D["p10"] = at10
    D["s200"], D["s5"], D["r"] = D.c.rolling(200).mean(), D.c.rolling(5).mean(), rsi2(D.c)
    idx = list(D.index)
    out, i = [], 200
    while i < len(idx) - 2:
        row = D.iloc[i]
        dr = 1 if (row.c > row.s200 and row.r < 10) else (-1 if (row.c < row.s200 and row.r > 90) else 0)
        if not dr:
            i += 1
            continue
        j0 = i + 1                                     # الدخول اليوم التالي 10:00
        j = j0
        while j < min(len(idx) - 1, j0 + 10):
            if (dr > 0 and D.c.iloc[j] > D.s5.iloc[j]) or (dr < 0 and D.c.iloc[j] < D.s5.iloc[j]):
                break
            j += 1
        jx = min(j + 1, len(idx) - 1)                  # البيع اليوم التالي 10:00
        out.append({"sym": sym, "d": dr, "sig": idx[i].isoformat(), "in": idx[j0].isoformat(), "out": idx[jx].isoformat(),
                    "S": float(D.p10.iloc[j0]), "Sx": float(D.p10.iloc[jx])})
        i = jx
    return out


def main():
    from multiprocessing import Pool
    with Pool(2) as p:
        res = p.map(trades_for, sip.universe())
    T = pd.DataFrame([r for rr in res for r in rr]).dropna()
    T["pts"] = T.d * (T.Sx / T.S - 1)
    C = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    O = T[(T["in"] >= sip.OPT_START) & (T["out"] <= sip.END)].copy()
    rows = []
    for _, r in O.iterrows():
        d = date.fromisoformat(r["in"])
        e = monthly(d)
        if e is None:
            continue
        put = r.d < 0
        target = r.S * (1.05 if put else 0.95)
        ks = sip.cands(target)
        syms = [sip.occ(r.sym, f, put, k) for f in (e, e - timedelta(days=1)) for k in ks]
        key = (r.sym, r["in"], r["out"], put)
        if key not in C:
            C[key] = {day: sip.fetch(syms, day) for day in (r["in"], r["out"])}
            if len(C) % 25 == 0:
                pickle.dump(C, open(CACHE, "wb"))
                print("صفقات مسعّرة", len(C), flush=True)
        bi, bo = C[key][r["in"]], C[key][r["out"]]
        t_in = pd.Timestamp(r["in"] + " 10:00", tz="America/New_York")
        t_out = pd.Timestamp(r["out"] + " 10:00", tz="America/New_York")
        best = None
        for s in syms:
            if s in bi and s in bo:
                a, z = sip.px(bi[s], t_in, True), sip.px(bo[s], t_out, True)
                k = float(s[-8:]) / 1000
                if a and z and (best is None or abs(k - target) < abs(best[0] - target)):
                    best = (k, a, z, s)
        if best:
            k, a, z, s = best
            rows.append({**r.to_dict(), "osym": s, "a": a, "z": z, "usd": ((z * (1 - HS) - COMM) - (a * (1 + HS) + COMM)) * 100,
                         "usd5": ((z * 0.95 - COMM) - (a * 1.05 + COMM)) * 100})
    pickle.dump(C, open(CACHE, "wb"))
    P = pd.DataFrame(rows)
    P.to_csv(os.path.join(sip.DATA, "swing_trades.csv"), index=False)
    L = ["# H-SWING: ارتداد RSI(2) — نتائج آلية", "", "## وصفي: حركة السهم (بلا كلفة)", "",
         "| الجهة | الفترة | صفقات | متوسط % | رابحة |", "|---|---|---|---|---|"]
    for dd, nm in ((1, "CALL"), (-1, "PUT")):
        for lab, m in (("2019–2023", T["in"] < "2024"), ("2024", (T["in"] >= "2024") & (T["in"] < "2025")), ("2025–26", T["in"] >= "2025")):
            x = T[m & (T.d == dd)].pts
            L.append(f"| {nm} | {lab} | {len(x)} | {x.mean() * 100:+.2f} | {(x > 0).mean():.0%} |")
    L += ["", f"## العقود الحقيقية (شهري داخل المال، نصف فرق {HS:.1%})", "",
          "| الجهة | الفترة | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | أقصى تراجع $ |", "|---|---|---|---|---|---|---|---|"]
    for dd, nm in ((1, "CALL"), (-1, "PUT (وصفي)")):
        for lab, m in (("2024", P["in"] < "2025"), ("2025–26", P["in"] >= "2025")):
            Q = P[m & (P.d == dd)]
            L.append(f"| {nm} | {lab} | {sip.fmt(sip.st(Q.usd, Q['out'].to_numpy()))} |")
    Q = P[(P["in"] >= "2025") & (P.d == 1)]
    s = sip.st(Q.usd, Q["out"].to_numpy())
    y25, y26 = Q[Q["in"] < "2026"].usd.sum(), Q[Q["in"] >= "2026"].usd.sum()
    strong = s["net"] > 0 and s["pf"] >= 1.2 and y25 > 0 and y26 > 0 and Q.usd5.sum() > 0
    L += ["", "## الحكم المسجّل مسبقاً (CALL، 2025 → 11/2026)", "",
          f"{sip.fmt(s)}؛ 2025 {y25:+,.0f}$، 2026 {y26:+,.0f}$، بنصف فرق 5%: {Q.usd5.sum():+,.0f}$ → " + ("**قوية** ✅" if strong else "**ليست قوية** ❌")]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
