#!/usr/bin/env python3
"""H-OFSCORE (مسجّل في CLAUDE.md 13/12/2026 قبل التشغيل): هل يتحسن العائد كلما اجتمعت أدوات الأوردر فلو أكثر؟
تشغيل: python research/of_score_study.py <bars_5m.csv[,bars_5m.csv]> [ملف النتائج]
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cvd_matar_study as cm  # noqa: E402

DEF_OUT = os.path.join(HERE, "of_score_results.md")
WARM, Q, ECON = 20, 0.10, 0.10


def absorb_q(b5):
    """لكل يوم: (عشر أدنى، عشر أعلى) لدلتا شموع 5د في الأيام العشرين السابقة."""
    days = sorted(b5["day"].unique())
    by = {d: g["d"].to_numpy(float) for d, g in b5.groupby("day")}
    out = {}
    for k in range(WARM, len(days)):
        past = np.concatenate([by[x] for x in days[k - WARM:k]])
        out[days[k]] = (np.quantile(past, Q), np.quantile(past, 1 - Q))
    return out


def _utc(ts):
    return ts.tz_convert("UTC").tz_localize(None).to_datetime64()


def absorb_at(t5, d5, t0, t1, up, q):
    """امتصاص: شمعة 5د داخل [t0, t1) دلتاها في العشر الأقصى ضد الصفقة. t5 بتوقيت UTC بلا منطقة."""
    m = (t5 >= _utc(t0)) & (t5 < _utc(t1))
    return bool(np.any(d5[m] <= q[0])) if up else bool(np.any(d5[m] >= q[1]))


def div30_at(b30, t_i, t_p, up):
    k = b30["t"].searchsorted(t_i, side="right") - 1
    j = b30["t"].searchsorted(t_p, side="right") - 1
    a, c = b30["cvd"].iat[k], b30["cvd"].iat[j]
    return bool(a > c) if up else bool(a < c)


def events(b5, h1, daily, aq):
    b = cm.resample(b5, 15)
    b30 = cm.resample(b5, 30)
    days = sorted(daily.index)
    di = {d: i for i, d in enumerate(days)}
    L, H, C, CV = b["l"].to_numpy(), b["h"].to_numpy(), b["c"].to_numpy(), b["cvd"].to_numpy()
    t5 = b5["t"].dt.tz_convert("UTC").dt.tz_localize(None).to_numpy()
    d5 = b5["d"].to_numpy(float)
    out, prev = [], {"lo": None, "hi": None}
    for i in range(2, len(b) - 2):
        for side in ("lo", "hi"):
            piv = (L[i] < min(L[i - 2], L[i - 1], L[i + 1], L[i + 2])) if side == "lo" else \
                  (H[i] > max(H[i - 2], H[i - 1], H[i + 1], H[i + 2]))
            if not piv:
                continue
            p, prev[side] = prev[side], i
            if p is None:
                continue
            conf = i + 2
            if b["day"].iat[i] != b["day"].iat[conf] or b["end"].iat[conf].hour * 60 + b["end"].iat[conf].minute > 900:
                continue
            day = b["day"].iat[i]
            k = di.get(day, 0)
            if k < cm.LOOK or day not in aq:
                continue
            up = side == "lo"
            if up and not L[i] < L[p] or (not up and not H[i] > H[p]):
                continue
            ref = daily.iloc[k - cm.LOOK:k]
            x = L[i] if up else H[i]
            stop = x - cm.TICK if up else x + cm.TICK
            entry = C[conf]
            if (up and entry <= stop) or (not up and entry >= stop):
                continue
            div = CV[i] > CV[p] if up else CV[i] < CV[p]
            trend = cm.trend_at(h1, b["end"].iat[conf]) == (1 if up else -1)
            lev = bool(np.any(np.abs(x / ref["l" if up else "h"].to_numpy() - 1) <= cm.NEAR))
            absorb = absorb_at(t5, d5, b["t"].iat[i], b["end"].iat[i], up, aq[day])
            div30 = div30_at(b30, b["t"].iat[i], b["t"].iat[p], up)
            r = cm.simulate(b5, b["end"].iat[conf], entry, stop, up)
            out.append((day, side, int(div), int(trend), int(lev), int(absorb), int(div30), r))
    ev = pd.DataFrame(out, columns=["day", "side", "div", "trend", "lev", "absorb", "div30", "r"])
    ev["score"] = ev[["div", "trend", "lev", "absorb", "div30"]].sum(axis=1)
    return ev


def slope(ev):
    x, y = ev["score"].to_numpy(float), ev["r"].to_numpy(float)
    return float(np.polyfit(x, y, 1)[0]) if len(set(x)) > 1 else float("nan")


def boot_slope(ev, draws=10000, seed=7):
    rng = np.random.default_rng(seed)
    days = ev["day"].unique()
    by = {d: g for d, g in ev.groupby("day")}
    s = [slope(pd.concat([by[d] for d in rng.choice(days, len(days))])) for _ in range(draws)]
    return np.nanpercentile(s, 2.5), np.nanpercentile(s, 97.5)


def main():
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else DEF_OUT
    b5 = cm.load(src)
    if "day" not in b5:
        b5["day"] = b5["t"].dt.strftime("%Y-%m-%d")
    h1 = cm.resample(b5, 60)
    h1["sma"] = h1["c"].rolling(50).mean()
    daily = b5.groupby("day").agg(h=("h", "max"), l=("l", "min"))
    ev = events(b5, h1, daily, absorb_q(b5))
    s = slope(ev)
    lo, hi = boot_slope(ev)
    ok = lo > 0 and s >= ECON
    L = ["# جمع أدوات الأوردر فلو بالنقاط (H-OFSCORE، نتائج آلية)", "",
         f"- البيانات: {b5['day'].nunique()} يوماً ({b5['day'].min()} → {b5['day'].max()})، ES بجهة المنفّذ (Databento).",
         f"- الكون: {len(ev)} قاع/قمة 15د تكسر الطرف السابق؛ دخول عكسها، وقف بتيك، هدف 2R. النتيجة بوحدات R.", "",
         "| النقاط | صفقات | متوسط R | رابحة | قبل 18/5 | بعد 18/5 |", "|---|---|---|---|---|---|"]
    for k in range(6):
        g = ev[ev["score"] == k]
        if len(g):
            a, b = g[g["day"] < cm.SPLIT]["r"], g[g["day"] >= cm.SPLIT]["r"]
            L.append(f"| {k} | {len(g)} | {g['r'].mean():+.2f} | {(g['r'] > 0).mean() * 100:.0f}% | "
                     f"{a.mean():+.2f} ({len(a)}) | {b.mean():+.2f} ({len(b)}) |")
    hiG, loG = ev[ev["score"] >= 4]["r"], ev[ev["score"] <= 1]["r"]
    L += ["", f"- **الميل:** {s:+.3f}R لكل نقطة، فاصل 95% [{lo:+.3f}، {hi:+.3f}].",
          f"- وصفي: ≥4 نقاط {hiG.mean():+.2f}R ({len(hiG)}) مقابل ≤1 {loG.mean():+.2f}R ({len(loG)}).",
          f"- تحقق: تباعد+اتجاه+مستوى (تعريف H-CVDMATAR 15د) = {int(((ev['div'] + ev['trend'] + ev['lev']) == 3).sum())} صفقة، "
          f"متوسط {ev[(ev['div'] + ev['trend'] + ev['lev']) == 3]['r'].mean():+.2f}R (المتوقع 39 و+0.49).",
          "- وصفي، كل أداة وحدها داخل الكون (متوسط R بها / بدونها):"]
    for c, n in (("div", "تباعد 15د"), ("trend", "اتجاه الساعة"), ("lev", "مستوى 10 أيام"), ("absorb", "امتصاص"), ("div30", "تباعد 30د")):
        L.append(f"  - {n}: {ev[ev[c] == 1]['r'].mean():+.2f} ({int(ev[c].sum())}) / {ev[ev[c] == 0]['r'].mean():+.2f} ({int((ev[c] == 0).sum())})")
    L += ["", f"**الحكم: {'✅ الجمع يضيف' if ok else '❌ لم يثبت أن الجمع يضيف'}** (الشرط: الحد الأدنى > 0 والميل ≥ {ECON}R).",
          "تحفظ: النقاط 1+2+3 هي إشارة H-CVDMATAR التي رُئيت؛ الامتصاص وتباعد 30د رُئيا منفردين. الحكم الحقيقي في الظل الأمامي."]
    open(dst, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
