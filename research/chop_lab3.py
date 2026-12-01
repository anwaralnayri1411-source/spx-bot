#!/usr/bin/env python3
"""الجولة 3 من H-CHOPLAB: نسخة بوضعين (H-DUALMODE، مسجّلة مسبقاً في CLAUDE.md 1/12/2026). قراءة فقط.

الوضع العادي = v9. كاشف لحظي (2 من 4 شروط) يحوّل إلى وضع التذبذب، والرجوع بكسر مدى اليوم مع أصوات وADX صاعد.
يعيد استعمال قراءات الجولة 1 (SPXBOT_DATA/chop_lab_readings.pkl).
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/chop_lab3.py
"""
import os
import sys
from datetime import time as dtime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import chop_lab as c1  # noqa: E402
import fasttf_replay as fr  # noqa: E402

OUT = os.path.join(HERE, "chop_lab3_results.md")
EFF_MAX, FLIPS, ADX_LOW, NEED, DWELL, BRK, CHOP_ADX, DAY_STOPS = 0.30, 2, 20.0, 2, 30, 5.0, 25.0, 3
PAY = {"v9": (fr.WIN, fr.LOSS), "cheap": (600.0, -115.0)}
CANDS = {
    "K1a دفاعي بعقد v9": {"mode": "def", "pay": "v9"},
    "K1b دفاعي بعقد رخيص": {"mode": "def", "pay": "cheap"},
    "K2 توقف كامل": {"mode": "stop", "pay": "v9"},
}


def adx_ago(hist, now, mins=5):
    prev = [a for t, a in hist if t <= now - timedelta(minutes=mins)]
    return prev[-1] if prev else None


def value(mv, pay):
    win, loss = PAY[pay]
    if mv > 0:
        return min(mv / fr.TP_PTS * win, win)
    return max(mv / fr.SL_PTS * -loss, loss)


def simulate(day, cand):
    """يرجع (نتائج الصفقات، سجل التحوّلات [(الوقت، 'chop'|'norm')])."""
    rows, so = day["rows"], day["so"]
    pay_chop = cand["pay"]
    open_, done, ent = [], [], {1: [], -1: []}
    stops = {1: 0, -1: 0}
    adx_hist, sig_hist = [], []
    hi, lo = -1e9, 1e9
    mode, since, sw_hi, sw_lo, log = "norm", None, None, None, []
    for now, S, h, l, tot, adx in rows:
        hi, lo = max(hi, h), min(lo, l)
        keep = []
        for e in open_:
            d = e["d"]
            win, loss = PAY[e["pay"]]
            if d * ((l if d > 0 else h) - e["px"]) <= -fr.SL_PTS:
                done.append(loss); stops[d] += 1
            elif d * ((h if d > 0 else l) - e["px"]) >= fr.TP_PTS:
                done.append(win)
            else:
                keep.append(e)
        open_ = keep
        if now.time() >= dtime(15, 55):
            done += [value(e["d"] * (S - e["px"]), e["pay"]) for e in open_]
            break
        adx_hist.append((now, adx))
        if tot is not None and tot != 0:
            sig_hist.append((now, 1 if tot > 0 else -1))
        a5 = adx_ago(adx_hist, now)
        # ----- الكاشف -----
        if now.time() >= dtime(10, 0) and tot is not None:
            dwell_ok = since is None or now - since >= timedelta(minutes=DWELL)
            if mode == "norm" and dwell_ok:
                rng = hi - lo
                c_eff = rng > 0 and abs(S - so) / rng <= EFF_MAX
                w = [s for t, s in sig_hist if t > now - timedelta(minutes=60)]
                c_flip = sum(1 for a, b in zip(w, w[1:]) if a != b) >= FLIPS
                c_both = stops[1] >= 1 and stops[-1] >= 1
                c_adx = adx == adx and (adx < ADX_LOW or (a5 is not None and adx < a5))
                if c_eff + c_flip + c_both + c_adx >= NEED:
                    mode, since, sw_hi, sw_lo = "chop", now, hi, lo
                    log.append((now, "chop"))
            elif mode == "chop" and dwell_ok:
                up = S >= sw_hi + BRK and tot >= 4
                dn = S <= sw_lo - BRK and tot <= -4
                if (up or dn) and adx == adx and a5 is not None and adx > a5:
                    mode, since = "norm", now
                    log.append((now, "norm"))
        # ----- الدخول -----
        if tot is None or adx != adx:
            continue
        d = 1 if tot >= 4 else (-1 if tot <= -4 else 0)
        if not d or any(e["d"] != d for e in open_):
            continue
        if mode == "norm":
            if adx < c1.BASE["adx"]:
                continue
            mine = ent[d]
            if len(mine) >= fr.CAP or (not mine and now.minute % 5) or (mine and d * (S - mine[-1]) < fr.LADDER):
                continue
            mine.append(S)
            open_.append({"d": d, "px": S, "pay": "v9"})
        elif cand["mode"] == "def":
            if adx < CHOP_ADX or open_ or stops[1] + stops[-1] >= DAY_STOPS or now.minute % 5:
                continue
            ent[d].append(S)
            open_.append({"d": d, "px": S, "pay": pay_chop})
    return done, log


def main():
    cache = c1.build_cache()
    days = sorted(cache)
    train = [d for d in days if d <= c1.TRAIN_END]
    test = [d for d in days if d >= c1.TEST_START]
    eff = {d: abs(cache[d]["rows"][-1][1] - cache[d]["rows"][0][1])
           / (max(x[2] for x in cache[d]["rows"]) - min(x[3] for x in cache[d]["rows"])) for d in days}
    chop = [d for d in days if eff[d] <= 0.30]
    tot, cnt, logs = {}, {}, {}
    for n, p in {"v9": {}, "J": {"adx": 20.0, "adx_up": True, "day_stops": 3}}.items():
        r = {d: c1.simulate(cache[d], p) for d in days}
        tot[n] = {d: sum(v) for d, v in r.items()}
        cnt[n] = sum(len(v) for v in r.values())
    for n, p in CANDS.items():
        r = {d: simulate(cache[d], p) for d in days}
        tot[n] = {d: sum(v[0]) for d, v in r.items()}
        cnt[n] = sum(len(v[0]) for v in r.values())
        logs[n] = {d: v[1] for d, v in r.items()}
    names = list(tot)
    base_tr = c1.stats([tot["v9"][d] for d in train])
    base_te = c1.stats([tot["v9"][d] for d in test])
    ok = {}
    for n in names[1:]:
        s = c1.stats([tot[n][d] for d in train])
        floor = 0.9 * base_tr["net"] if base_tr["net"] > 0 else base_tr["net"]
        ok[n] = s["net"] >= floor and s["worst"] > base_tr["worst"]
    passed = [n for n in names[1:] if ok[n] and n != "J"]
    pick = max(passed, key=lambda n: sum(tot[n][d] for d in train)) if passed else None
    L = ["# مختبر التذبذب — الجولة 3: نسخة بوضعين (H-DUALMODE) — نتائج آلية", "",
         f"- القراءات نفسها؛ تدريب {train[0]}…{train[-1]}، اختبار {test[0]}…{test[-1]}. أيام التذبذب (كفاءة ≤0.30): {', '.join(chop)}.",
         "- K1b يفترض عقداً رخيصاً (هدف +600$، وقف −115$) عند عتبات النقاط نفسها — تقريب متفائل.", "",
         "| النسخة | صافي التدريب | أسوأ يوم تدريب | صافي الاختبار | أسوأ يوم اختبار | أيام التذبذب | أيام الاتجاه | صفقات | يجتاز التدريب |",
         "|---|---|---|---|---|---|---|---|---|"]
    for n in names:
        a, b = c1.stats([tot[n][d] for d in train]), c1.stats([tot[n][d] for d in test])
        ch = sum(tot[n][d] for d in chop)
        tr = sum(tot[n][d] for d in days if d not in chop)
        flag = "—" if n == "v9" else ("✅" if ok[n] else "❌")
        L.append(f"| {n} | {a['net']:+,.0f}$ | {a['worst']:+,.0f}$ | {b['net']:+,.0f}$ | {b['worst']:+,.0f}$ | {ch:+,.0f}$ | {tr:+,.0f}$ | {cnt[n]} | {flag} |")
    L += ["", "## يوماً بيوم + الكاشف", "",
          "| اليوم | كفاءة | " + " | ".join(names) + " | تحوّلات الكاشف |", "|---|---|" + "---|" * (len(names) + 1)]
    lg = logs[next(iter(CANDS))]
    for d in days:
        sw = " ".join(f"{t.strftime('%H:%M')}{'⚠️' if m == 'chop' else '✅'}" for t, m in lg[d]) or "—"
        L.append(f"| {d} | {eff[d]:.2f} | " + " | ".join(f"{tot[n][d]:+,.0f}" for n in names) + f" | {sw} |")
    hit = [d for d in chop if any(m == "chop" for _, m in lg[d])]
    false = [d for d in days if d not in chop and any(m == "chop" for _, m in lg[d])]
    L += ["", f"- الكاشف (K1a): التقط {len(hit)} من {len(chop)} أيام تذبذب؛ وحوّل خطأً في {len(false)} من {len(days) - len(chop)} أيام اتجاه."
          " (الكاشف يتأثر بوقوف النسخة نفسها، فقد يختلف قليلاً بين K1/K2.)", "", "## الحكم المسجّل مسبقاً", ""]
    if not pick:
        L.append("لا نسخة بوضعين اجتازت التدريب.")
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
