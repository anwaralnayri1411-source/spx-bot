#!/usr/bin/env python3
"""H-SYS1 تنفيذ بالعقود (وصفي): كل كتلة امتلاك 2024–26 من sys1_blocks.csv ← شراء SPY CALL عند 15:50 يوم الدخول
وبيعه 15:50 يوم الخروج. عقدان: ITM (سترايك ≈ 0.98×S) وATM، الانتهاء أول يوم تداول بعد ≥10 أيام تقويمية من الخروج.
تشغيل (الخادم بعد الإغلاق، ALPACA): SPXBOT_DATA=/opt/spxbot/data python research/sys1opt.py
"""
import os
import pickle
import sys
from datetime import date, timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import daily as dl  # noqa: E402
import vehicle as vh  # noqa: E402
from ovn import sym  # noqa: E402

OUT = os.path.join(HERE, "sys1opt_results.md")
CACHE = os.path.join(vh.DATA, "sys1opt_cache.pkl")


def main():
    from stocks_contract_replay import fetch_bars
    B = pd.read_csv(os.path.join(vh.DATA, "sys1_blocks.csv"))
    D = cat.load_days()
    cal = dl.calendar()
    cache = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    rows = []
    for t in B.itertuples():
        if t.entry not in D or t.exit not in D:
            continue
        S = D[t.entry][75, 3]
        lim = (date.fromisoformat(t.exit) + timedelta(days=10)).isoformat()
        exp = next((d for d in cal if d >= lim), None)
        if exp is None:
            continue
        legs = {"itm": sym(exp, round(S * 0.98)), "atm": sym(exp, round(S))}
        need = [s for s in legs.values() if s not in cache]
        if need:
            a, b = vh.ny(t.entry, 940).tz_convert("UTC").isoformat(), vh.ny(t.exit, 960).tz_convert("UTC").isoformat()
            try:
                got = fetch_bars(need, a, b)
            except Exception as e:  # noqa: BLE001
                print("فشل", t.entry, type(e).__name__, flush=True)
                continue
            for s in need:
                cache[s] = got.get(s)
            pickle.dump(cache, open(CACHE, "wb"))
        for veh, s in legs.items():
            bb = cache.get(s)
            pe, px = vh.px_at(bb, vh.ny(t.entry, 950)), vh.px_at(bb, vh.ny(t.exit, 950), after=False)
            if pe and px is not None and pe > 0.05:
                rows.append({"entry": t.entry, "exit": t.exit, "veh": veh, "r": vh.ret(pe, px), "spy": t.spy_ret, "prem_pct": pe * 100 / (S * 100)})
    R = pd.DataFrame(rows)
    R.to_csv(os.path.join(vh.DATA, "sys1opt_trades.csv"), index=False)
    L = ["# H-SYS1 بالعقود: SPY CALL لكل كتلة امتلاك (وصفي) — نتائج آلية", "",
         f"- {R.entry.min()} → {R.exit.max()}، {B.shape[0]} كتلة. العائد لكل 1,000$ قسط بعد الكلفة (vehicle.ret).", "",
         "| العقد | صفقات | الصافي لكل 1,000$/صفقة | متوسط | الوسيط | عامل | رابحة | 2024 | 2025 | 2026 | بدون أفضل 5 | القسط % من السهم |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for veh in ("itm", "atm"):
        x = R[R.veh == veh]
        s = cat.st(x.r * 1000)
        y = {k: x[x.entry.str[:4] == k].r.sum() * 1000 for k in ("2024", "2025", "2026")}
        top = (x.r.sum() - x.r.nlargest(5).sum()) * 1000
        L.append(f"| {veh} | {s['n']} | {s['tot']:+,.0f} | {s['avg']:+.0f} | {x.r.median() * 1000:+.0f} | {s['pf']:.2f} | {s['win']:.0%} | "
                 f"{y['2024']:+,.0f} | {y['2025']:+,.0f} | {y['2026']:+,.0f} | {top:+,.0f} | {x.prem_pct.mean():.1%} |")
    x = R[R.veh == "itm"]
    L += ["", f"- مرجع السهم على نفس الكتل: متوسط {x.spy.mean():+.2%}، عامل {x.spy[x.spy > 0].sum() / -x.spy[x.spy < 0].sum():.2f}، رابحة {(x.spy > 0).mean():.0%}."]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))
    print("DONE")


if __name__ == "__main__":
    main()
