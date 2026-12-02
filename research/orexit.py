#!/usr/bin/env python3
"""H-OREXIT (مسجّل مسبقاً في CLAUDE.md 1/12/2026): نسخ خروج لكسر الافتتاح S2V1 على مسارات العقود الحقيقية. قراءة فقط.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/orexit.py
"""
import os
import pickle
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import forge as fg  # noqa: E402
import vehicle as vh  # noqa: E402

OUT = os.path.join(HERE, "orexit_results.md")
M = fg.M
VARS = ("B", "TP100", "TP200", "TR", "BE", "T1430")
SEL_END = "2024-12-31"


def exit_for(var, D, ia, d, ob, ta, a):
    """(وقت الخروج بالدقائق، سعر العقد) للنسخة var."""
    S = D["c"][ia]
    stop, peak = S - d * 14, S
    tgt = {"TP100": 2.0, "TP200": 3.0}.get(var)
    tend = M(14, 30) if var == "T1430" else M(15, 55)
    for j in range(ia + 1, len(D["c"])):
        e = D["end"][j]
        if tgt and ob is not None:
            seg = ob[(ob.index >= vh.ny(D["day"], int(D["end"][j - 1]))) & (ob.index < vh.ny(D["day"], int(e)))]
            seg = seg[seg.index >= ta]
            if len(seg) and seg.h.max() >= a * tgt:
                return e, a * tgt
        hit = (D["l"][j] <= stop) if d > 0 else (D["h"][j] >= stop)
        if hit or e >= tend or j == len(D["c"]) - 1:
            return e, vh.px_at(ob, vh.ny(D["day"], int(e)), after=False)
        peak = max(peak, D["h"][j]) if d > 0 else min(peak, D["l"][j])
        fav = d * (peak - S)
        if var == "TR" and fav >= 20:
            stop = peak - d * 14 if d * (peak - d * 14 - stop) > 0 else stop
        if var == "BE" and fav >= 15 and d * (S - stop) > 0:
            stop = S
    return None, None


def main():
    days = {D["day"]: D for D in fg.build_days() if D["day"] >= vh.REAL_FROM}
    s2 = fg.f2(0, M(15, 0), "fix", "eod")
    V = pd.read_csv(vh.TRADES)
    V = V[(V.sig == "S2") & (V.veh == "V1")].set_index(["day", "d"])
    cache = pickle.load(open(vh.CACHE, "rb"))
    rows = []
    for day, D in days.items():
        for d, a_min, b_min, _ in vh.rec_run(D, [s2]):
            if (day, d) not in V.index:
                continue
            v = V.loc[(day, d)]
            ob = cache.get(v.sym)
            ia = int(np.where(D["end"] == a_min)[0][0])
            ta = vh.ny(day, a_min)
            for var in VARS:
                e, z = exit_for(var, D, ia, d, ob, ta, v.entry)
                if z is None:
                    continue
                rows.append({"day": day, "d": d, "var": var, "usd": ((z * (1 - vh.HS) - vh.COMM) - (v.entry * (1 + vh.HS) + vh.COMM)) * 100,
                             "chk": var == "B" and abs(z - v.exit) > 1e-9})
    P = pd.DataFrame(rows)
    L = ["# H-OREXIT: نسخ خروج كسر الافتتاح — نتائج آلية", "",
         f"- صفقات: {P[P['var'] == 'B'].shape[0]}؛ اختلاف B عن سعر خروج H-VEHICLE في {int(P.chk.sum())} صفقة.", "",
         "| النسخة | الفترة | صفقات | الصافي $ | متوسط $ | عامل الربح | رابحة | أقصى تراجع $ |", "|---|---|---|---|---|---|---|---|"]
    import sip
    res = {}
    for var in VARS:
        Q = P[P["var"] == var]
        for lab, m in (("اختيار 6–12/2024", Q.day <= SEL_END), ("اختبار 2025–26", Q.day > SEL_END)):
            s = sip.st(Q[m].usd, Q[m].day.to_numpy())
            res[(var, lab[:4])] = s
            L.append(f"| {var} | {lab} | {sip.fmt(s)} |")
    pick = max((v for v in VARS if v != "B"), key=lambda v: res[(v, "اختي")]["net"])
    t, b = res[(pick, "اختب")], res[("B", "اختب")]
    ok = t["net"] >= b["net"] and t["dd"] < b["dd"]
    L += ["", f"**الحكم:** المختارة {pick}؛ الاختبار صافي {t['net']:+,.0f}$ وتراجع {t['dd']:,.0f}$ مقابل الأساس {b['net']:+,.0f}$ و{b['dd']:,.0f}$ → "
          + ("**تُعتمد** ✅" if ok else "**يبقى الأساس** ❌")]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
