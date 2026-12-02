#!/usr/bin/env python3
"""H-PCS (مسجّل مسبقاً في CLAUDE.md 3/12/2026): بيع سبريد PUT أسبوعياً على QQQ/IWM/DIA بأسعار يومية حقيقية. بحث فقط — البيع قرار شرعي للمستخدم.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/pcs.py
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
from swing import third_friday  # noqa: E402
from trend import daily, fetch_daily  # noqa: E402

OUT = os.path.join(HERE, "pcs_results.md")
CACHE = os.path.join(sip.DATA, "pcs_cache.pkl")
SYMS = ("QQQ", "IWM", "DIA")
QS = (0.95, 0.97)
EXITS = ("D21", "TP50")
COMM = sip.COMM


def expiry(d):
    for n in range(0, 4):
        y, m = d.year + (d.month - 1 + n) // 12, (d.month - 1 + n) % 12 + 1
        f = third_friday(y, m)
        if 30 <= (f - d).days <= 50:
            return f
    return None


def series(B, s, days):
    return pd.Series({d: B[s][d] for d in days if d in B.get(s, {})}, dtype=float)


def one(B, sym, e, S, q, days, ex, hs):
    for f in (e, e - timedelta(days=1)):
        d0 = days[0]
        sh = [sip.occ(sym, f, True, k) for k in sip.cands(q * S)]
        sh = [s for s in sh if d0 in B.get(s, {})]
        if not sh:
            continue
        s1 = min(sh, key=lambda s: abs(int(s[-8:]) / 1000 - q * S))
        k1 = int(s1[-8:]) / 1000
        lg = [sip.occ(sym, f, True, k) for k in sip.cands((q - 0.05) * S)]
        lg = [s for s in lg if d0 in B.get(s, {}) and int(s[-8:]) / 1000 < k1]
        if not lg:
            continue
        s2 = min(lg, key=lambda s: abs(int(s[-8:]) / 1000 - (q - 0.05) * S))
        k2 = int(s2[-8:]) / 1000
        a = series(B, s1, days).reindex(days).ffill()
        b = series(B, s2, days).reindex(days).ffill()
        credit = a.iloc[0] * (1 - hs) - b.iloc[0] * (1 + hs) - 2 * COMM
        if credit <= 0.02:
            return None
        debit = a * (1 + hs) - b * (1 - hs) + 2 * COMM
        pnl = (credit - debit).dropna()
        if pnl.empty:
            return None
        xd = pnl.index[-1]
        if ex == "TP50":
            hit = pnl[(pnl >= 0.5 * credit) & (pnl.index > days[0])]
            if len(hit):
                xd = hit.index[0]
        return {"usd": float(pnl.loc[xd]) * 100, "risk": (k1 - k2 - credit) * 100, "credit": credit * 100, "x": xd, "k1": k1, "k2": k2}
    return None


def main():
    C = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    rows = []
    for sym in SYMS:
        _, D = daily(sym)
        days = [d for d in D.index if d <= sip.END]
        wk = [i for i in range(1, len(days)) if date.fromisoformat(days[i]).isocalendar()[1] != date.fromisoformat(days[i - 1]).isocalendar()[1]]
        for i in wk:
            d0 = days[i]
            if d0 < sip.OPT_START or pd.isna(D.p10.loc[d0]):
                continue
            S, e = float(D.p10.loc[d0]), expiry(date.fromisoformat(d0))
            if e is None:
                continue
            j = i
            while j + 1 < len(days) and (e - date.fromisoformat(days[j])).days >= 21:
                j += 1
            path = days[i:j + 1]
            key = (sym, d0)
            if key not in C:
                want = [sip.occ(sym, f, True, k) for f in (e, e - timedelta(days=1))
                        for q in QS for k in sip.cands(q * S) + sip.cands((q - 0.05) * S)]
                C[key] = fetch_daily(want, d0, path[-1])
                if len(C) % 25 == 0:
                    pickle.dump(C, open(CACHE, "wb"))
                    print("أسابيع", len(C), flush=True)
            for q in QS:
                for ex in EXITS:
                    r = one(C[key], sym, e, S, q, path, ex, sip.HS)
                    r5 = one(C[key], sym, e, S, q, path, ex, 0.05)
                    if r and r5:
                        rows.append({"sym": sym, "d_in": d0, "q": q, "ex": ex, **r, "usd5": r5["usd"]})
    pickle.dump(C, open(CACHE, "wb"))
    R = pd.DataFrame(rows)
    R.to_csv(os.path.join(sip.DATA, "pcs_trades.csv"), index=False)
    L = ["# H-PCS: بيع سبريد PUT (بحث فقط) — نتائج آلية", "", f"- {len(R)} صفقة مسعّرة على {', '.join(SYMS)}؛ $ لكل سبريد واحد.", "",
         "| q | الخروج | الفترة | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | أقصى تراجع $ | بنصف فرق 5% $ | متوسط المخاطرة $ |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for q in QS:
        for ex in EXITS:
            for lab, m in (("اختيار 2024", R.d_in < "2025"), ("اختبار 2025–26", R.d_in >= "2025")):
                x = R[(R.q == q) & (R.ex == ex) & m]
                L.append(f"| {q} | {ex} | {lab} | {sip.fmt(sip.st(x.usd, x.x.to_numpy()))} | {x.usd5.sum():+,.0f} | {x.risk.mean():,.0f} |")
    sel = {(q, ex): R[(R.q == q) & (R.ex == ex) & (R.d_in < "2025")].usd.sum() for q in QS for ex in EXITS}
    q, ex = max(sel, key=sel.get)
    Q = R[(R.q == q) & (R.ex == ex) & (R.d_in >= "2025")]
    s = sip.st(Q.usd, Q.x.to_numpy())
    y25, y26 = Q[Q.d_in < "2026"].usd.sum(), Q[Q.d_in >= "2026"].usd.sum()
    strong = s["net"] > 0 and s["pf"] >= 1.2 and y25 > 0 and y26 > 0 and Q.usd5.sum() > 0
    wk = Q.groupby("d_in").usd.sum().sort_values()
    L += ["", f"**الحكم المسجّل مسبقاً:** المختارة q={q}، {ex}؛ الاختبار {sip.fmt(s)}؛ 2025 {y25:+,.0f}$، 2026 {y26:+,.0f}$، بنصف فرق 5% {Q.usd5.sum():+,.0f}$ → "
          + ("**قوية** ✅" if strong else "**ليست قوية** ❌"),
          "", "| الرمز | صفقات | الصافي $ | عامل الربح |", "|---|---|---|---|"]
    for sym in SYMS:
        x = Q[Q.sym == sym]
        ss = sip.st(x.usd, x.x.to_numpy())
        L.append(f"| {sym} | {ss['n']} | {ss['net']:+,.0f} | {ss['pf']:.2f} |")
    L += ["", f"- أسوأ 5 أسابيع دخول: {', '.join(f'{i} {v:+,.0f}' for i, v in wk.head(5).items())}",
          f"- أفضل 5: {', '.join(f'{i} {v:+,.0f}' for i, v in wk.tail(5).items())}",
          f"- بالشهر (الاختبار): {', '.join(f'{k} {v:+,.0f}' for k, v in Q.groupby(Q.d_in.str[:7]).usd.sum().items())}"]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
