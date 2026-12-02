#!/usr/bin/env python3
"""H-OVN (مسجّل مسبقاً في CLAUDE.md 2/12/2026): شراء CALL على SPY عند 15:50 يوم إشارة D1/D2 وبيعه 9:45 الغد.
تشغيل (الخادم بعد الإغلاق، ALPACA): SPXBOT_DATA=/opt/spxbot/data python research/ovn.py
"""
import os
import pickle
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import daily as dl  # noqa: E402
import vehicle as vh  # noqa: E402

OUT = os.path.join(HERE, "ovn_results.md")
CACHE = os.path.join(vh.DATA, "ovn_cache.pkl")
FROM = "2024-02-01"


def sym(exp, K):
    return f"SPY{exp.replace('-', '')[2:]}C{int(round(K * 1000)):08d}"


def plan():
    D = cat.load_days()
    days = sorted(D)
    cal = dl.calendar()
    nxt = {cal[i]: cal[i + 1] for i in range(len(cal) - 1)}
    c = {d: D[d][77, 3] for d in days}
    P = []
    for i in range(3, len(days)):
        p = days[i]
        if p < FROM or p not in nxt:
            continue
        a = D[p]
        hi, lo = a[:, 1].max(), a[:, 2].min()
        ibs = (c[p] - lo) / (hi - lo) if hi > lo else 0.5
        p3 = days[i - 3:i + 1]
        d2 = all(nxt.get(p3[j]) == p3[j + 1] for j in range(3)) and all(c[p3[j + 1]] < c[p3[j]] for j in range(3))
        S = a[75, 3]  # إغلاق شمعة 15:50
        K = round(S)
        P.append({"p": p, "d": nxt[p], "d1": ibs < 0.2, "d2": d2, "atm": sym(nxt[p], K), "otm": sym(nxt[p], K + 1)})
    return pd.DataFrame(P)


def fetch(P):
    from stocks_contract_replay import fetch_bars
    cache = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    for n, t in enumerate(P.itertuples()):
        need = [s for s in (t.atm, t.otm) if s not in cache]
        if not need:
            continue
        a, b = vh.ny(t.p, 940).tz_convert("UTC").isoformat(), vh.ny(t.d, 600).tz_convert("UTC").isoformat()
        try:
            got = fetch_bars(need, a, b)
        except Exception as e:  # noqa: BLE001
            print("فشل", t.p, type(e).__name__, flush=True)
            continue
        for s in need:
            cache[s] = got.get(s)
        if n % 50 == 0:
            pickle.dump(cache, open(CACHE, "wb"))
            print("جلب", t.p, len(cache), flush=True)
    pickle.dump(cache, open(CACHE, "wb"))
    return cache


def main():
    P = plan()
    cache = fetch(P)
    rows = []
    for t in P.itertuples():
        for veh in ("atm", "otm"):
            b = cache.get(getattr(t, veh))
            pe, px = vh.px_at(b, vh.ny(t.p, 950)), vh.px_at(b, vh.ny(t.d, 585), after=False)
            if pe and px is not None and pe > 0.05:
                rows.append({"p": t.p, "veh": veh, "d1": t.d1, "d2": t.d2, "r": vh.ret(pe, px)})
    R = pd.DataFrame(rows)
    R.to_csv(os.path.join(vh.DATA, "ovn_trades.csv"), index=False)
    groups = {"D1": R.d1, "D2": R.d2, "D1∪D2": R.d1 | R.d2, "الضابط: كل الأيام": pd.Series(True, index=R.index)}
    L = ["# H-OVN: شراء CALL على SPY ليلاً بعد إشارة D1/D2 — نتائج آلية", "",
         f"- {R.p.min()} → {R.p.max()}. العائد لكل 1,000$ قسط بعد الكلفة.", "",
         "| المجموعة | العقد | صفقات | الصافي | متوسط | عامل الربح | رابحة | 2024–25 | 2026 | الحكم |", "|---|---|---|---|---|---|---|---|---|---|"]
    base = R[R.veh == "atm"].r.mean() * 1000
    for g, m in groups.items():
        for veh in ("atm", "otm"):
            x = R[m & (R.veh == veh)]
            s = cat.st(x.r * 1000)
            h1, h2 = x[x.p < "2026"].r.sum() * 1000, x[x.p >= "2026"].r.sum() * 1000
            ok = g == "D1∪D2" and veh == "atm" and s["n"] >= 40 and s["tot"] > 0 and s["pf"] >= 1.2 and h1 > 0 and h2 > 0 and s["avg"] > base
            L.append(f"| {g} | {veh} | {s['n']} | {s['tot']:+,.0f} | {s['avg']:+.0f} | {s['pf']:.2f} | {s['win']:.0%} | {h1:+,.0f} | {h2:+,.0f} | "
                     f"{('تصمد ✅' if ok else '❌') if g == 'D1∪D2' and veh == 'atm' else ''} |")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))
    print("DONE")


if __name__ == "__main__":
    main()
