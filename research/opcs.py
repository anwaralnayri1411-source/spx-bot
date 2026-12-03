#!/usr/bin/env python3
"""H-0PCS + H-0PCS-SMART (مسجّلان مسبقاً في CLAUDE.md 3/12/2026): بيع سبريد 0DTE يومي على SPXW بأسعار Alpaca الحقيقية.
تشغيل (الخادم، ALPACA): SPXBOT_DATA=/opt/spxbot/data python research/opcs.py
"""
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import catalog2 as c2  # noqa: E402
import opt0  # noqa: E402
import orsys as ors  # noqa: E402
import vehicle as vh  # noqa: E402
from fomc_study import FOMC  # noqa: E402

OUT = os.path.join(HERE, "opcs_results.md")
MS, WS, K0 = (0.52, 0.70, 1.0), (10, 20), 11  # شمعة 10:30
FROM = "2024-06-01"


def legs(put, S, h, w):
    if put:
        ks = math.floor((S - h) / 5) * 5
        return ks, ks - w
    ks = math.ceil((S + h) / 5) * 5
    return ks, ks + w


def stop_trade(cache, day, put, ks, kl, w, settle, mult=3.0):
    """سبريد مع وقف: خروج أول ما تبلغ كلفة الإغلاق mult × القسط (فحص كل 5د حتى 15:55)، وإلا تسوية."""
    s1, s2 = cache.get(ors.sym(day, put, ks)), cache.get(ors.sym(day, put, kl))
    tin = vh.ny(day, opt0.tmin(K0))
    a, b = ors.price(s1, tin, "in"), ors.price(s2, tin, "in")
    if a is None or b is None:
        return None
    credit = (a - ors.slip(a)) - (b + ors.slip(b)) - 2 * ors.COMM
    if credit <= 0.05:
        return None
    for m in range(opt0.tmin(K0) + 5, 956, 5):
        t = vh.ny(day, m)
        x, y = vh.px_at(s1, t, after=False), vh.px_at(s2, t, after=False)
        if x is None or y is None:
            continue
        cost = (x + ors.slip(x)) - max(y - ors.slip(y), 0) + 2 * ors.COMM
        if cost >= mult * credit:
            return (credit - cost) * 100
    return (credit - ors.intrinsic(put, ks, kl, settle)) * 100


def main():
    D = cat.load_days()
    V = cat.vix_prev()
    ratio, spx = ors.spx_daily()
    days = sorted(D)
    rd = sorted(ratio)
    prev_ratio = {rd[i]: ratio[rd[i - 1]] for i in range(1, len(rd))}
    r30 = {d: (D[d][:6, 1].max() - D[d][:6, 2].min()) / D[d][0, 0] for d in days}
    P, need = [], {}
    for i in range(20, len(days)):
        day = days[i]
        if day < FROM or day not in V or day not in prev_ratio or day not in spx:
            continue
        a = D[day]
        S = a[K0, 3] * prev_ratio[day]
        rem = (16 * 60 - opt0.tmin(K0)) / (390 * 252)
        base = V[day] / 100 * math.sqrt(rem) * S
        ctx = {"vix": cat.bucket(V[day]), "open": c2.rbucket(r30[day] / np.median([r30[z] for z in days[i - 20:i]])),
               "gap": "هبوط" if a[0, 0] / D[days[i - 1]][77, 3] - 1 < -0.005 else "صعود" if a[0, 0] / D[days[i - 1]][77, 3] - 1 > 0.005 else "عادية",
               "fomc": "فيدرالي" if day in FOMC else "عادي"}
        for put in (True, False):
            for m in MS:
                for w in WS:
                    ks, kl = legs(put, S, m * base, w)
                    P.append((day, put, m, w, ks, kl, ctx))
                    need.setdefault(day, set()).update({ors.sym(day, put, ks), ors.sym(day, put, kl)})
    cache = opt0.fetch(list(need.items()))
    rows = []
    for day, put, m, w, ks, kl, ctx in P:
        ors.W = w
        r = ors.spread_trade(cache, day, put, ks, kl, vh.ny(day, opt0.tmin(K0)), None, None, spx[day])
        if not r:
            continue
        risk = (w - r[1]) * 100
        row = {"day": day, "side": "PUT" if put else "CALL", "m": m, "w": w, "usd": r[0], "risk": risk, "r1k": r[0] / risk * 1000, **ctx}
        if put and m == 0.70 and w == 20:
            s = stop_trade(cache, day, put, ks, kl, w, spx[day])
            row["r1k_stop"] = s / risk * 1000 if s is not None else np.nan
        rows.append(row)
    R = pd.DataFrame(rows)
    R.to_csv(os.path.join(vh.DATA, "opcs_trades.csv"), index=False)
    per = lambda x: {"2024": x[x.day < "2025"].r1k.sum(), "2025": x[(x.day >= "2025") & (x.day < "2026")].r1k.sum(), "2026": x[x.day >= "2026"].r1k.sum()}  # noqa: E731
    L = ["# H-0PCS: بيع سبريد 0DTE يومي على SPXW — نتائج آلية", "",
         f"- {R.day.min()} → {R.day.max()}، دخول 10:30، تسوية بالإغلاق. العائد لكل 1,000$ مخاطرة/صفقة.", "",
         "| الجهة | m × w | صفقات | عامل | الصافي | متوسط | رابحة | أسوأ صفقة | 2024 | 2025 | 2026 | بالإجهاد |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    good = 0
    for side in ("PUT", "CALL"):
        for m in MS:
            for w in WS:
                x = R[(R.side == side) & (R.m == m) & (R.w == w)]
                n, tot, avg, pf, win = opt0.pst(x.r1k)
                y = per(x)
                stress = ((x.usd - 10) / x.risk * 1000).sum()
                if side == "PUT":
                    good += pf >= 1.15
                L.append(f"| {side} | {m} × {w} | {n} | {pf:.2f} | {tot:+,.0f} | {avg:+.1f} | {win:.0%} | {x.r1k.min():+,.0f} | "
                         f"{y['2024']:+,.0f} | {y['2025']:+,.0f} | {y['2026']:+,.0f} | {stress:+,.0f} |")
    x = R[(R.side == "PUT") & (R.m == 0.70) & (R.w == 20)].copy()
    n, tot, avg, pf, win = opt0.pst(x.r1k)
    y = per(x)
    stress = ((x.usd - 10) / x.risk * 1000).sum()
    ok = n >= 300 and pf >= 1.2 and min(y.values()) > 0 and stress > 0
    L += ["", f"- **الأساسية PUT 0.70×20: {'مثبتة ✅' if ok else 'غير مثبتة ❌'}** (صفقات {n}، عامل {pf:.2f}، سنوات {', '.join(f'{v:+,.0f}' for v in y.values())}، إجهاد {stress:+,.0f})",
          f"- **المتانة:** {good} من 6 نسخ PUT بعامل ≥ 1.15 ← {'متينة ✅' if good >= 4 else 'غير متينة ❌'}"]
    xs = x.r1k_stop.dropna()
    L += [f"- وصفي، وقف 3× القسط: صفقات {len(xs)}، عامل {opt0.pst(xs)[3]:.2f}، صافي {xs.sum():+,.0f} (بلا وقف {x.loc[xs.index].r1k.sum():+,.0f})، أسوأ {xs.min():+,.0f}", ""]
    # طبقة الذكاء: الاختيار على 6/2024–2025، الحكم على 2026
    tr, te = x[x.day < "2026"], x[x.day >= "2026"]
    drop = []
    L += ["## H-0PCS-SMART (الأساسية): الفئات على 6/2024–2025 (الاختيار) و2026 (الحكم)", "",
          "| البُعد | الفئة | صفقات اختيار | عامل اختيار | صفقات 2026 | عامل 2026 | يُستبعد |", "|---|---|---|---|---|---|---|"]
    for dim in ("vix", "open", "gap", "fomc"):
        for cat_, g in tr.groupby(dim):
            n1, _, _, pf1, _ = opt0.pst(g.r1k)
            g2 = te[te[dim] == cat_]
            pf2 = opt0.pst(g2.r1k)[3] if len(g2) else float("nan")
            ex = n1 >= 20 and pf1 < 1.0
            if ex:
                drop.append((dim, cat_))
            L.append(f"| {dim} | {cat_} | {n1} | {pf1:.2f} | {len(g2)} | {pf2:.2f} | {'نعم' if ex else ''} |")
    keep = pd.Series(True, index=te.index)
    for dim, cat_ in drop:
        keep &= te[dim] != cat_
    n0, t0, _, p0, _ = opt0.pst(te.r1k)
    n1, t1, _, p1, _ = opt0.pst(te[keep].r1k)
    smart = bool(drop) and p1 > p0 and t1 >= 0.9 * t0
    L += ["", f"- المستبعد: {', '.join(f'{a}={b}' for a, b in drop) or 'لا شيء'}",
          f"- 2026 بلا فلتر: {n0} صفقة، عامل {p0:.2f}، صافي {t0:+,.0f}؛ بالفلتر: {n1} صفقة، عامل {p1:.2f}، صافي {t1:+,.0f}",
          f"- **الحكم: {'الفلتر يُعتمد ✅' if smart else 'المحرك بلا فلتر ❌ (الفلتر لا يضيف)'}**"]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))
    print("DONE")


if __name__ == "__main__":
    main()
