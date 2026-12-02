#!/usr/bin/env python3
"""H-IVRUN (مسجّل مسبقاً في CLAUDE.md 1/12/2026): CALL عند السعر يُشترى قبل الأرباح بـn جلسة ويُباع قبل الإعلان. قراءة فقط.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/ivrun.py
"""
import os
import pickle
import sys
from datetime import date, timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sip  # noqa: E402

OUT = os.path.join(HERE, "ivrun_results.md")
CACHE = os.path.join(sip.DATA, "ivrun_cache.pkl")
NS = (3, 5)
HS, COMM = sip.HS, sip.COMM
NY = "America/New_York"


def at(df, day, hh, mm):
    t = pd.Timestamp(f"{day} {hh:02d}:{mm:02d}", tz=NY)
    x = df[(df.index >= t) & (df.index < t + pd.Timedelta(minutes=5))]
    return float(x.o.iloc[0]) if len(x) else None


def plans():
    E = pd.read_csv(os.path.join(sip.DATA, "earnings_pre", "events.csv"))
    E = E[(E.d0 >= sip.OPT_START) & (E.d0 <= sip.END)]
    out, bars = [], {}
    for sym, g in E.groupby("sym"):
        p = os.path.join(sip.BARS, f"{sym}.csv.gz")
        if not os.path.exists(p):
            continue
        df = sip.load(sym)
        days = sorted({d.isoformat() for d in df.index.date})
        for d0 in g.d0:
            if d0 not in days:
                continue
            i0 = days.index(d0)
            for n in NS:
                if i0 - n < 0:
                    continue
                din, L = days[i0 - n], days[i0 - 1]
                S = at(df, din, 10, 0)
                if S:
                    out.append({"sym": sym, "d0": d0, "n": n, "din": din, "L": L, "S": S})
    return pd.DataFrame(out)


def main():
    P = plans()
    C = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    rows = []
    for (sym, d0), g in P.groupby(["sym", "d0"]):
        e = sip.friday_on_or_after(date.fromisoformat(d0))
        for _, r in g.iterrows():
            for put in (False, True):
                syms = [sip.occ(sym, f, put, k) for f in (e, e - timedelta(days=1)) for k in sip.cands(r.S)]
                for day in (r.din, r.L):
                    key = (day, put, sym, d0)
                    if key not in C:
                        C[key] = sip.fetch(syms, day)
                bi, bo = C[(r.din, put, sym, d0)], C[(r.L, put, sym, d0)]
                best = None
                for s in syms:
                    if s in bi and s in bo:
                        a, z = at(bi[s], r.din, 10, 0), at(bo[s], r.L, 15, 50)
                        if a is None:
                            a = sip.px(bi[s], pd.Timestamp(f"{r.din} 10:00", tz=NY), True)
                        if z is None:
                            z = sip.px(bo[s], pd.Timestamp(f"{r.L} 15:50", tz=NY), False)
                        k = int(s[-8:]) / 1000
                        if a and z and a > 0.05 and (best is None or abs(k - r.S) < abs(best[0] - r.S)):
                            best = (k, a, z, s)
                if best:
                    k, a, z, s = best
                    rows.append({**r.to_dict(), "put": put, "osym": s, "a": a, "z": z,
                                 "usd": ((z * (1 - HS) - COMM) - (a * (1 + HS) + COMM)) * 100,
                                 "usd5": ((z * 0.95 - COMM) - (a * 1.05 + COMM)) * 100,
                                 "ret": (z * (1 - HS) - COMM) / (a * (1 + HS) + COMM) - 1})
        if len(C) % 40 < 4:
            pickle.dump(C, open(CACHE, "wb"))
            print("أحداث", len(rows), flush=True)
    pickle.dump(C, open(CACHE, "wb"))
    R = pd.DataFrame(rows)
    R.to_csv(os.path.join(sip.DATA, "ivrun_trades.csv"), index=False)
    L = ["# H-IVRUN: التذبذب قبل الأرباح — نتائج آلية", "", f"- {R.sym.nunique()} شركة، {R.d0.nunique()} يوم إعلان، {len(R)} صفقة مسعّرة.", "",
         "| العقد | n | الفترة | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | أقصى تراجع $ | متوسط العائد % |", "|---|---|---|---|---|---|---|---|---|---|"]
    for put, nm in ((False, "CALL"), (True, "PUT (وصفي)")):
        for n in NS:
            Q = R[(R.put == put) & (R.n == n)]
            for lab, m in (("2024", Q.d0 < "2025"), ("2025–26", Q.d0 >= "2025")):
                x = Q[m]
                L.append(f"| {nm} | {n} | {lab} | {sip.fmt(sip.st(x.usd, x.L.to_numpy()))} | {x.ret.mean() * 100:+.1f} |")
    C24 = {n: R[(~R.put) & (R.n == n) & (R.d0 < "2025")].usd.sum() for n in NS}
    n = max(C24, key=C24.get)
    Q = R[(~R.put) & (R.n == n) & (R.d0 >= "2025")]
    s = sip.st(Q.usd, Q.L.to_numpy())
    y25, y26 = Q[Q.d0 < "2026"].usd.sum(), Q[Q.d0 >= "2026"].usd.sum()
    strong = s["net"] > 0 and s["pf"] >= 1.2 and y25 > 0 and y26 > 0 and Q.usd5.sum() > 0
    L += ["", "## الحكم المسجّل مسبقاً", "", f"المختارة n={n}؛ الاختبار {sip.fmt(s)}؛ 2025 {y25:+,.0f}$، 2026 {y26:+,.0f}$، بنصف فرق 5% {Q.usd5.sum():+,.0f}$ → "
          + ("**قوية** ✅" if strong else "**ليست قوية** ❌")]
    by = Q.groupby("sym").usd.sum().sort_values()
    L += ["", f"- أسوأ 5: {', '.join(f'{i} {v:+,.0f}' for i, v in by.head(5).items())}",
          f"- أفضل 5: {', '.join(f'{i} {v:+,.0f}' for i, v in by.tail(5).items())}",
          f"- بدون أفضل 10 صفقات: {Q.usd.sum() - Q.usd.nlargest(10).sum():+,.0f}$"]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
