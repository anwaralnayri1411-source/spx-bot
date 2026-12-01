#!/usr/bin/env python3
"""s0x (CLAUDE.md 1/12/2026): تطبيق حماية J والخروج النصفي على صفقات s0 الحقيقية. قراءة فقط، وصفي."""
import json
import os
from datetime import datetime

DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "s0x_results.md")


def exit_dt(c):
    a = datetime.fromisoformat(c["t"])
    h, m = map(int, c["exit_t"].split(":"))
    return a.replace(hour=h, minute=m)


def j_filter(trades):
    keep, by_day = [], {}
    for c in trades:
        by_day.setdefault(c["tdate"], []).append(c)
    for d, cs in by_day.items():
        stops = sorted(exit_dt(c) for c in cs if c["usd"] <= -0.5 * c["entry"] * 100)
        cut = stops[2] if len(stops) >= 3 else None
        keep += [c for c in cs if c["adx"] >= 20 and (cut is None or datetime.fromisoformat(c["t"]) < cut)]
    return keep


def half_exit(c, hi):
    E = c["entry"]
    if c["exit_px"] < 2 * E:                     # لم يبلغ +100%: لا تغيير
        return c["usd"]
    pk = max(c.get("peak") or 0, c.get("after_hi") or 0, c["exit_px"])
    rest = max(0.5 * pk, E) if hi else E
    return 0.5 * 100 * E + 0.5 * (rest - E) * 100


def stats(name, vals_by_day):
    days = sorted(vals_by_day)
    tot = [sum(vals_by_day[d]) for d in days]
    n = sum(len(v) for v in vals_by_day.values())
    return f"| {name} | {sum(tot):+,.0f}$ | {min(tot):+,.0f}$ | {sum(t > 0 for t in tot)} من {len(days)} | {n} |"


def main():
    st = json.load(open(os.path.join(DATA, "mgt_lab", "state.json"), encoding="utf-8"))
    s0 = [v for v in st["strat"] if v["vid"] == "s0"][0]
    tr = [c for c in s0["closed"] if c.get("exit_t") and c.get("sess") == "rth"]
    days = sorted({c["tdate"] for c in tr})

    def group(cs, f):
        g = {d: [] for d in days}
        for c in cs:
            g[c["tdate"]].append(f(c))
        return g
    jt = j_filter(tr)
    L = ["# s0x على صفقات s0 الحقيقية — وصفي", "", f"- {len(tr)} صفقة في {len(days)} يوماً ({days[0]}…{days[-1]}).",
         "- الخروج النصفي بحدّين لأن مسار السعر بعد +100% غير معروف.", "",
         "| النسخة | الصافي | أسوأ يوم | أيام رابحة | صفقات |", "|---|---|---|---|---|",
         stats("s0 (v9) كما هي", group(tr, lambda c: c["usd"])),
         stats("+ حماية J (ADX≥20 + 3 وقوف)", group(jt, lambda c: c["usd"])),
         stats("s0x: + الخروج النصفي (الحد الأدنى)", group(jt, lambda c: half_exit(c, False))),
         stats("s0x: + الخروج النصفي (الحد الأعلى)", group(jt, lambda c: half_exit(c, True))),
         stats("v9 + الخروج النصفي فقط (الأعلى)", group(tr, lambda c: half_exit(c, True))), "",
         "| اليوم | s0 | + J | s0x أدنى | s0x أعلى |", "|---|---|---|---|---|"]
    g0, gj = group(tr, lambda c: c["usd"]), group(jt, lambda c: c["usd"])
    glo, ghi = group(jt, lambda c: half_exit(c, False)), group(jt, lambda c: half_exit(c, True))
    for d in days:
        L.append(f"| {d} | {sum(g0[d]):+,.0f} | {sum(gj[d]):+,.0f} | {sum(glo[d]):+,.0f} | {sum(ghi[d]):+,.0f} |")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
