#!/usr/bin/env python3
"""H-WAIT45 (وصفي، CLAUDE.md 1/12/2026): أثر منع الدخول قبل 10:15، ودقة تصنيف نوع اليوم عند 10:15. قراءة فقط."""
import os
import sys
from datetime import time as dtime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import chop_lab as c1  # noqa: E402

J = {"adx": 20.0, "adx_up": True, "day_stops": 3}


def cut(day, t0):
    """نسخة من قراءات اليوم بلا أصوات قبل t0 (فلا دخول)، والخروج كما هو."""
    rows = [(n, S, h, l, (None if n.time() < t0 else tot), adx) for n, S, h, l, tot, adx in day["rows"]]
    return {**day, "rows": rows}


def main():
    cache = c1.build_cache()
    days = sorted(cache)
    eff_end, eff_1015 = {}, {}
    for d in days:
        r = cache[d]["rows"]
        so = cache[d]["so"]
        eff_end[d] = abs(r[-1][1] - so) / (max(x[2] for x in r) - min(x[3] for x in r))
        e = [x for x in r if x[0].time() <= dtime(10, 15)]
        eff_1015[d] = abs(e[-1][1] - so) / (max(x[2] for x in e) - min(x[3] for x in e))
    chop = {d for d in days if eff_end[d] <= 0.30}
    L = ["# H-WAIT45 — انتظار حتى 10:15 (وصفي)", "", "| النسخة | أيام الاتجاه | أيام التذبذب | المجموع | صفقات |", "|---|---|---|---|---|"]
    for name, p in (("v9", {}), ("v9 بعد 10:15", {}), ("J", J), ("J بعد 10:15", J)):
        res = {d: c1.simulate(cut(cache[d], dtime(10, 15)) if "10:15" in name else cache[d], p) for d in days}
        tr = sum(sum(v) for d, v in res.items() if d not in chop)
        ch = sum(sum(v) for d, v in res.items() if d in chop)
        L.append(f"| {name} | {tr:+,.0f}$ | {ch:+,.0f}$ | {tr + ch:+,.0f}$ | {sum(len(v) for v in res.values())} |")
    L += ["", "## تصنيف نوع اليوم عند 10:15 (كفاءة حتى 10:15 ≤0.30 = تذبذب)", "", "| اليوم | كفاءة 10:15 | كفاءة آخر اليوم | التصنيف عند 10:15 | الحقيقة |", "|---|---|---|---|---|"]
    ok = 0
    for d in days:
        guess, real = eff_1015[d] <= 0.30, d in chop
        ok += guess == real
        L.append(f"| {d} | {eff_1015[d]:.2f} | {eff_end[d]:.2f} | {'تذبذب' if guess else 'اتجاه'} | {'تذبذب' if real else 'اتجاه'} |")
    L += ["", f"- صحيح في {ok} من {len(days)} يوماً."]
    out = os.path.join(HERE, "wait45_results.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
