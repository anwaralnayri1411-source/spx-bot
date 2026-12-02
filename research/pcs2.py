#!/usr/bin/env python3
"""H-PCS2 (مسجّل مسبقاً في CLAUDE.md 3/12/2026): سبريد PUT بقواعد H-PCS المختارة (q=0.95، D21) على SPY وSPXW — اختبار نظيف.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/pcs2.py
"""
import os
import pickle
import sys
from datetime import date, timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import levels_study as ls  # noqa: E402
import pcs  # noqa: E402
import sip  # noqa: E402
from trend import fetch_daily  # noqa: E402

OUT = os.path.join(HERE, "pcs2_results.md")
CACHE = os.path.join(sip.DATA, "pcs2_cache.pkl")
COST = {"SPY": (0.01, 0.02), "SPXW": (0.015, 0.03)}
Q = 0.95


def spy_p10():
    d = ls.load(ls.DATA)
    x = d[(d.t.dt.hour == 10) & (d.t.dt.minute == 0)]
    return pd.Series(x.o.to_numpy(float), index=x.t.dt.date.map(lambda z: z.isoformat()).to_numpy())


def ratio():
    import yfinance as yf
    x = yf.download(["^GSPC", "SPY"], start="2024-01-01", interval="1d", progress=False, auto_adjust=False)["Close"].dropna()
    r = (x["^GSPC"] / x["SPY"]).shift(1).dropna()
    return {d.strftime("%Y-%m-%d"): float(v) for d, v in r.items()}


def band(root, t):
    st = 5 if root == "SPXW" else 1
    return [k * st for k in range(int(t * 0.985 / st), int(t * 1.015 / st) + 2)]


def one(B, root, e, S, path, hs):
    d0 = path[0]
    for f in (e, e - timedelta(days=1)):
        sh = [s for s in (sip.occ(root, f, True, k) for k in band(root, Q * S)) if d0 in B.get(s, {})]
        if not sh:
            continue
        s1 = min(sh, key=lambda s: abs(int(s[-8:]) / 1000 - Q * S))
        k1 = int(s1[-8:]) / 1000
        lg = [s for s in (sip.occ(root, f, True, k) for k in band(root, (Q - 0.05) * S)) if d0 in B.get(s, {}) and int(s[-8:]) / 1000 < k1]
        if not lg:
            continue
        s2 = min(lg, key=lambda s: abs(int(s[-8:]) / 1000 - (Q - 0.05) * S))
        k2 = int(s2[-8:]) / 1000
        a = pcs.series(B, s1, path).reindex(path).ffill()
        b = pcs.series(B, s2, path).reindex(path).ffill()
        credit = a.iloc[0] * (1 - hs) - b.iloc[0] * (1 + hs) - 2 * sip.COMM
        if credit <= 0.02:
            return None
        pnl = (credit - (a * (1 + hs) - b * (1 - hs) + 2 * sip.COMM)).dropna()
        return {"usd": float(pnl.iloc[-1]) * 100, "risk": (k1 - k2 - credit) * 100, "credit": credit * 100, "x": pnl.index[-1]}
    return None


def main():
    p10 = spy_p10()
    p10 = p10[~p10.index.duplicated()]
    R0 = ratio()
    days = [d for d in p10.index if d <= sip.END]
    wk = [i for i in range(1, len(days)) if date.fromisoformat(days[i]).isocalendar()[:2] != date.fromisoformat(days[i - 1]).isocalendar()[:2]]
    C = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    rows = []
    for i in wk:
        d0 = days[i]
        if d0 < sip.OPT_START:
            continue
        e = pcs.expiry(date.fromisoformat(d0))
        if e is None:
            continue
        j = i
        while j + 1 < len(days) and (e - date.fromisoformat(days[j])).days >= 21:
            j += 1
        path = days[i:j + 1]
        for root in ("SPY", "SPXW"):
            if root == "SPXW" and d0 not in R0:
                continue
            S = float(p10[d0]) * (R0[d0] if root == "SPXW" else 1.0)
            key = ("B", root, d0)
            if key not in C:
                want = [sip.occ(root, f, True, k) for f in (e, e - timedelta(days=1)) for k in band(root, Q * S) + band(root, (Q - 0.05) * S)]
                want = list(dict.fromkeys(want))
                got = {}
                for c0 in range(0, len(want), 90):
                    got.update(fetch_daily(want[c0:c0 + 90], d0, path[-1]))
                C[key] = got
                if len(C) % 25 == 0:
                    pickle.dump(C, open(CACHE, "wb"))
                    print("أسابيع", len(C), flush=True)
            hs, hs2 = COST[root]
            r, r2 = one(C[key], root, e, S, path, hs), one(C[key], root, e, S, path, hs2)
            if r and r2 and r["risk"] > 0:
                rows.append({"root": root, "d_in": d0, "x": r["x"], "usd": r["usd"], "risk": r["risk"], "credit": r["credit"],
                             "r1k": r["usd"] / r["risk"] * 1000, "r1k_s": r2["usd"] / r2["risk"] * 1000 if r2["risk"] > 0 else -1000.0})
    pickle.dump(C, open(CACHE, "wb"))
    R = pd.DataFrame(rows)
    R.to_csv(os.path.join(sip.DATA, "pcs2_trades.csv"), index=False)
    L = ["# H-PCS2: سبريد PUT على SPY وSPXW (اختبار نظيف، تغطية ±1.5%) — نتائج آلية", "",
         "- المقياس: $ لكل 1,000$ مخاطرة قصوى في كل صفقة (يجمع SPY وSPXW بالوحدة نفسها).", "",
         "| الأداة | الفترة | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | أقصى تراجع $ | بالإجهاد $ |", "|---|---|---|---|---|---|---|---|---|"]
    verdict = {}
    for root in ("SPY", "SPXW", "الاثنان"):
        X = R if root == "الاثنان" else R[R.root == root]
        for lab, m in (("2024", X.d_in < "2025"), ("2025", (X.d_in >= "2025") & (X.d_in < "2026")), ("2026", X.d_in >= "2026"), ("2025–26", X.d_in >= "2025")):
            x = X[m]
            s = sip.st(x.r1k, x.x.to_numpy())
            verdict[(root, lab)] = (s, x.r1k_s.sum())
            L.append(f"| {root} | {lab} | {sip.fmt(s)} | {x.r1k_s.sum():+,.0f} |")
    L += ["", "## الحكم المسجّل مسبقاً", ""]
    for root in ("SPY", "SPXW", "الاثنان"):
        s, stress = verdict[(root, "2025–26")]
        ok = (s["net"] > 0 and s["pf"] >= 1.2 and verdict[(root, "2025")][0]["net"] > 0 and verdict[(root, "2026")][0]["net"] > 0
              and stress > 0 and verdict[(root, "2024")][0]["net"] > 0)
        L.append(f"- {root}: عامل {s['pf']:.2f}، صافي {s['net']:+,.0f}$، 2024 {verdict[(root, '2024')][0]['net']:+,.0f}، 2025 {verdict[(root, '2025')][0]['net']:+,.0f}، "
                 f"2026 {verdict[(root, '2026')][0]['net']:+,.0f}، بالإجهاد {stress:+,.0f} → " + ("**مثبتة** ✅" if ok else "**غير مثبتة** ❌"))
    T = R[R.d_in >= "2025"]
    a, b = R[R.root == "SPY"].d_in, R[R.root == "SPXW"].d_in
    L += ["", f"- أسابيع SPY بلا SPXW: {(~a.isin(b)).sum()}؛ أسابيع SPXW بلا SPY: {(~b.isin(a)).sum()}"]
    L += ["", f"- بالشهر (الاثنان، 2025–26): {', '.join(f'{k} {v:+,.0f}' for k, v in T.groupby(T.d_in.str[:7]).r1k.sum().items())}",
          f"- أسوأ 5 صفقات: {', '.join(f'{a.root} {a.d_in} {a.r1k:+,.0f}' for a in R.nsmallest(5, 'r1k').itertuples())}",
          f"- متوسط الدخل/المخاطرة: SPY {R[R.root == 'SPY'].credit.sum() / R[R.root == 'SPY'].risk.sum():.1%}، SPXW {R[R.root == 'SPXW'].credit.sum() / R[R.root == 'SPXW'].risk.sum():.1%}"]
    q = os.path.join(sip.DATA, "pcs_trades.csv")
    if os.path.exists(q):
        P = pd.read_csv(q)
        P = P[(P.sym == "QQQ") & (P.q == 0.95) & (P.ex == "D21") & (P.risk > 0)]
        P["r1k"] = P.usd / P.risk * 1000
        L.append(f"- مقارنة QQQ (نصف فرق 1%، نفس القواعد): 2024 {P[P.d_in < '2025'].r1k.sum():+,.0f}، 2025–26 {P[P.d_in >= '2025'].r1k.sum():+,.0f}، "
                 f"عامل {sip.st(P[P.d_in >= '2025'].r1k, P[P.d_in >= '2025'].x.to_numpy())['pf']:.2f}")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
