#!/usr/bin/env python3
"""الجولة 2 من H-CHOPLAB (مسجّلة مسبقاً في CLAUDE.md 1/12/2026): وضع نطاق يعاكس الحركة في التذبذب. قراءة فقط.

يعيد استعمال قراءات الجولة 1 (SPXBOT_DATA/chop_lab_readings.pkl). دفتر واحد لكل نسخة وجهة واحدة مفتوحة (الشرعي).
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/chop_lab2.py
"""
import os
import sys
from datetime import time as dtime, timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import chop_lab as c1  # noqa: E402
import fasttf_replay as fr  # noqa: E402

OUT = os.path.join(HERE, "chop_lab2_results.md")
J = {"adx": 20.0, "adx_up": True, "day_stops": 3}
RANGE_ADX, BREAK, SL, R3_TP, MAX_FADE = 20.0, 3.0, 14.0, 20.0, 2
CANDS = {
    "v9": {"trend": {}, "fade": None},
    "J": {"trend": J, "fade": None},
    "R1 فشل كسر ← المنتصف": {"trend": None, "fade": "r1"},
    "R2 فشل كسر ← الطرف المقابل": {"trend": None, "fade": "r2"},
    "R3 عكس طرف اليوم": {"trend": None, "fade": "r3"},
    "H1 J+R1": {"trend": J, "fade": "r1"},
    "H2 J+R2": {"trend": J, "fade": "r2"},
    "H3 J+R3": {"trend": J, "fade": "r3"},
}


def simulate(day, cand):
    rows = day["rows"]
    tp_ = {**c1.BASE, **cand["trend"]} if cand["trend"] is not None else None
    fade = cand["fade"]
    orb = [r for r in rows if r[0].time() < dtime(10, 0)]
    oh, ol = max(r[2] for r in orb), min(r[3] for r in orb)
    mid = (oh + ol) / 2
    open_, done, ent = [], [], {1: [], -1: []}
    stops = {1: 0, -1: 0}
    adx_hist, nfade = [], 0
    armed = {1: False, -1: False}          # R1/R2: تجاوز الطرف وننتظر العودة
    dhi, dlo, ext_t = oh, ol, {1: None, -1: None}
    for i, (now, S, h, l, tot, adx) in enumerate(rows):
        keep = []
        for e in open_:
            d = e["d"]
            adv = d * ((l if d > 0 else h) - e["px"])
            fav_px = h if d > 0 else l
            if adv <= -e["sl"]:
                done.append(fr.LOSS); stops[d] += 1
            elif e.get("tgt") is not None and d * (fav_px - e["tgt"]) >= 0:
                done.append(fr.close_value(d * (e["tgt"] - e["px"])))
            elif e.get("tgt") is None and d * (fav_px - e["px"]) >= fr.TP_PTS:
                done.append(fr.WIN)
            else:
                keep.append(e)
        open_ = keep
        if now.time() >= dtime(15, 55):
            done += [fr.close_value(e["d"] * (S - e["px"])) for e in open_]
            break
        adx_hist.append((now, adx))
        in_range = now.time() >= dtime(10, 0) and adx == adx and adx < RANGE_ADX
        # ----- وضع النطاق -----
        if fade and now.time() >= dtime(10, 0):
            sig = None
            if fade in ("r1", "r2"):
                if h >= oh + BREAK:
                    armed[-1] = True
                if l <= ol - BREAK:
                    armed[1] = True
                if armed[-1] and S < oh:
                    sig, armed[-1] = -1, False
                elif armed[1] and S > ol:
                    sig, armed[1] = 1, False
            else:
                if now.time() >= dtime(10, 30):
                    if h > dhi:
                        ext_t[-1] = h
                    if l < dlo:
                        ext_t[1] = l
                    if ext_t[-1] is not None and S <= ext_t[-1] - BREAK:
                        sig, ext_t[-1] = -1, None
                    elif ext_t[1] is not None and S >= ext_t[1] + BREAK:
                        sig, ext_t[1] = 1, None
            dhi, dlo = max(dhi, h), min(dlo, l)
            if sig and in_range and nfade < MAX_FADE and now.time() <= dtime(14, 30) and not any(e["d"] != sig for e in open_):
                tgt = mid if fade == "r1" else ((ol if sig < 0 else oh) if fade == "r2" else S + sig * R3_TP)
                if sig * (tgt - S) > 2:
                    open_.append({"d": sig, "px": S, "sl": SL, "tgt": tgt})
                    nfade += 1
                    continue
        else:
            dhi, dlo = max(dhi, h), min(dlo, l)
        # ----- وضع الاتجاه (v9 أو J) -----
        if tp_ is None or (fade and in_range):
            continue
        if tot is None or adx != adx or adx < tp_["adx"]:
            continue
        if tp_["adx_up"]:
            prev = [a for t, a in adx_hist if t <= now - timedelta(minutes=5)]
            if not prev or adx <= prev[-1]:
                continue
        d = 1 if tot >= 4 else (-1 if tot <= -4 else 0)
        if not d or any(e["d"] != d for e in open_):
            continue
        if tp_["day_stops"] and stops[1] + stops[-1] >= tp_["day_stops"]:
            continue
        mine = ent[d]
        if len(mine) >= fr.CAP or (not mine and now.minute % 5) or (mine and d * (S - mine[-1]) < fr.LADDER):
            continue
        mine.append(S)
        open_.append({"d": d, "px": S, "sl": fr.SL_PTS, "tgt": None})
    return done


def eff(day):
    r = day["rows"]
    return abs(r[-1][1] - r[0][1]) / (max(x[2] for x in r) - min(x[3] for x in r))


def main():
    cache = c1.build_cache()
    days = sorted(cache)
    train = [d for d in days if d <= c1.TRAIN_END]
    test = [d for d in days if d >= c1.TEST_START]
    chop = [d for d in days if eff(cache[d]) <= 0.30]
    res = {n: {d: simulate(cache[d], p) for d in days} for n, p in CANDS.items()}
    tot = {n: {d: sum(v) for d, v in r.items()} for n, r in res.items()}
    base_tr, base_te = c1.stats([tot["v9"][d] for d in train]), c1.stats([tot["v9"][d] for d in test])
    ok = {}
    for n in CANDS:
        if n == "v9":
            continue
        s = c1.stats([tot[n][d] for d in train])
        floor = 0.9 * base_tr["net"] if base_tr["net"] > 0 else base_tr["net"]
        ok[n] = s["net"] >= floor and s["worst"] > base_tr["worst"]
    passed = [n for n, v in ok.items() if v]
    pick = max(passed, key=lambda n: sum(tot[n][d] for d in train)) if passed else None
    L = ["# مختبر نسخ التذبذب — الجولة 2 (وضع النطاق) — نتائج آلية", "",
         f"- القراءات نفسها؛ تدريب {train[0]}…{train[-1]}، اختبار {test[0]}…{test[-1]}. أيام التذبذب (كفاءة ≤0.30): {', '.join(chop)}.", "",
         "| النسخة | صافي التدريب | أسوأ يوم تدريب | صافي الاختبار | أسوأ يوم اختبار | أيام التذبذب | صفقات | يجتاز التدريب |",
         "|---|---|---|---|---|---|---|---|"]
    for n in CANDS:
        a, b = c1.stats([tot[n][d] for d in train]), c1.stats([tot[n][d] for d in test])
        ch = sum(tot[n][d] for d in chop)
        cnt = sum(len(v) for v in res[n].values())
        flag = "—" if n == "v9" else ("✅" if ok[n] else "❌")
        L.append(f"| {n} | {a['net']:+,.0f}$ | {a['worst']:+,.0f}$ | {b['net']:+,.0f}$ | {b['worst']:+,.0f}$ | {ch:+,.0f}$ | {cnt} | {flag} |")
    L += ["", "## يوماً بيوم", "", "| اليوم | كفاءة | " + " | ".join(CANDS) + " |", "|---|---|" + "---|" * len(CANDS)]
    for d in days:
        L.append(f"| {d} | {eff(cache[d]):.2f} | " + " | ".join(f"{tot[n][d]:+,.0f}" for n in CANDS) + " |")
    L += ["", "## الحكم المسجّل مسبقاً", ""]
    if not pick:
        L.append("لا مرشح اجتاز التدريب.")
    else:
        b = c1.stats([tot[pick][d] for d in test])
        conf = b["net"] >= base_te["net"] + 500 and b["worst"] > base_te["worst"]
        L.append(f"المختار على التدريب: **{pick}**. الاختبار {b['net']:+,.0f}$ مقابل v9 {base_te['net']:+,.0f}$، أسوأ يوم "
                 f"{b['worst']:+,.0f}$ مقابل {base_te['worst']:+,.0f}$ → " + ("**تأكّد** ✅" if conf else "**لم يتأكد** ❌"))
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
