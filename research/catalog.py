#!/usr/bin/env python3
"""H-CAT (مسجّل مسبقاً في CLAUDE.md 3/12/2026): كتالوج استراتيجيات المحللين على SPY بفريم 5 دقائق 2019–2026،
مقسّمة حسب نوع اليوم (VIX السابق)، مع ثلاث دمجات مسجّلة مسبقاً. لا يستدعي Alpaca.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/catalog.py
"""
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import levels_study as ls  # noqa: E402

OUT = os.path.join(HERE, "catalog_results.md")
COST = 0.0001
NAMES = {
    "S1": "زخم حدود الضجيج (بحث Zarattini 2024)",
    "S2": "نصف الساعة الأولى ← الأخيرة (بحث Gao 2018)",
    "S3": "لون الساعة الأولى (يوتيوب 81%)",
    "S4": "نطاق 15 دقيقة + VWAP (يوتيوب)",
    "S5": "ارتداد VWAP سكالب (يوتيوب)",
    "S6": "قاعدة 80% ماركت بروفايل",
    "S7": "كسر Initial Balance",
    "S8": "سد الفجوة",
    "S9": "ORB أول 5 دقائق",
    "C1": "دمج: التقاء 10:30 (ساعة أولى+VWAP+POC)",
    "C2": "دمج: S1 مع جهة POC أمس",
    "C3": "دمج: S5 الهادئ / S1 المتذبذب",
}


def load_days():
    d = ls.load(ls.DATA)
    d = d.assign(day=d.t.dt.strftime("%Y-%m-%d"), k=((d.t.dt.hour * 60 + d.t.dt.minute) - 570) // 5)
    d = d[(d.k >= 0) & (d.k < 78)]
    out = {}
    for day, g in d.groupby("day"):
        if g.k.min() != 0 or g.k.max() < 77 or len(g) < 70:
            continue
        g = g.drop_duplicates("k").set_index("k").reindex(range(78))
        g["c"] = g.c.ffill()
        for col in ("o", "h", "l"):
            g[col] = g[col].fillna(g.c)
        g["v"] = g.v.fillna(0)
        out[day] = g[["o", "h", "l", "c", "v"]].to_numpy(float)
    return out


def vwap(a):
    tp = (a[:, 1] + a[:, 2] + a[:, 3]) / 3
    cv = np.cumsum(a[:, 4])
    return np.where(cv > 0, np.cumsum(tp * a[:, 4]) / np.maximum(cv, 1), tp)


def value_area(a):
    tp = (a[:, 1] + a[:, 2] + a[:, 3]) / 3
    b = np.round(tp / 0.1).astype(int)
    lo = b.min()
    vol = np.bincount(b - lo, weights=a[:, 4])
    p = int(vol.argmax())
    i = j = p
    s, tot = vol[p], vol.sum()
    while s < 0.7 * tot:
        up = vol[j + 1] if j + 1 < len(vol) else -1
        dn = vol[i - 1] if i > 0 else -1
        if up >= dn:
            j += 1
            s += up
        else:
            i -= 1
            s += dn
    return (lo + i) * 0.1, (lo + j) * 0.1, (lo + p) * 0.1


def walk(a, k, d, stop=None, tgt=None, exit_fn=None):
    """يمشي من الشمعة k+1 حتى الإغلاق؛ يرجع (سعر الخروج، رقم الشمعة)."""
    for j in range(k + 1, 78):
        o, h, l = a[j, 0], a[j, 1], a[j, 2]
        if stop is not None:
            if d == 1 and l <= stop:
                return min(o, stop), j
            if d == -1 and h >= stop:
                return max(o, stop), j
        if tgt is not None:
            if d == 1 and h >= tgt:
                return max(o, tgt), j
            if d == -1 and l <= tgt:
                return min(o, tgt), j
        if exit_fn and exit_fn(j):
            return a[j, 3], j
    return a[77, 3], 77


def s1(x):
    a, vw, sig, pc = x["a"], x["vw"], x["sig"], x["pc"]
    if sig is None:
        return []
    o0 = a[0, 0]
    up, dn = max(o0, pc) * (1 + sig), min(o0, pc) * (1 - sig)
    pos, ent, tr = 0, 0.0, []
    for k in range(5, 78, 6):
        p = a[k, 3]
        if pos == 1 and (p < max(up[k], vw[k]) or k == 77):
            tr.append((1, ent, p))
            pos = 0
        elif pos == -1 and (p > min(dn[k], vw[k]) or k == 77):
            tr.append((-1, ent, p))
            pos = 0
        if k < 77 and pos == 0:
            if p > up[k]:
                pos, ent = 1, p
            elif p < dn[k]:
                pos, ent = -1, p
    return tr


def s2(x):
    a = x["a"]
    r = a[5, 3] / x["pc"] - 1
    return [] if r == 0 else [(int(np.sign(r)), a[71, 3], a[77, 3])]


def s3(x):
    a = x["a"]
    d = int(np.sign(a[11, 3] - a[0, 0]))
    return [] if d == 0 else [(d, a[11, 3], a[77, 3])]


def s4(x):
    a, vw = x["a"], x["vw"]
    hi, lo = a[:3, 1].max(), a[:3, 2].min()
    mid = (hi + lo) / 2
    cb = ca = False
    for k in range(5, 77, 3):
        c = a[k, 3]
        if c > hi and vw[k] > mid and not cb and c > lo:
            px, _ = walk(a, k, 1, stop=lo, tgt=c + 2 * (c - lo))
            return [(1, c, px)]
        if c < lo and vw[k] < mid and not ca and c < hi:
            px, _ = walk(a, k, -1, stop=hi, tgt=c - 2 * (hi - c))
            return [(-1, c, px)]
        cb, ca = cb or c < lo, ca or c > hi
    return []


def s5(x):
    a, vw = x["a"], x["vw"]
    tu = td = False
    for k in range(6, 76):
        o, h, l, c, v_ = a[k, 0], a[k, 1], a[k, 2], a[k, 3], vw[k]
        rng = h - l
        if rng > 0 and tu and l <= v_ < c and (min(o, c) - l) >= 0.5 * rng and a[k + 1, 1] > h:
            ent = max(h, a[k + 1, 0])
            px, _ = walk(a, k, 1, tgt=ent * 1.001, exit_fn=lambda j: a[j, 3] < vw[j])
            return [(1, ent, px)]
        if rng > 0 and td and h >= v_ > c and (h - max(o, c)) >= 0.5 * rng and a[k + 1, 2] < l:
            ent = min(l, a[k + 1, 0])
            px, _ = walk(a, k, -1, tgt=ent * 0.999, exit_fn=lambda j: a[j, 3] > vw[j])
            return [(-1, ent, px)]
        tu, td = tu or c >= v_ * 1.0025, td or c <= v_ * 0.9975
    return []


def s6(x):
    a = x["a"]
    val, vah, _ = x["va"]
    w = vah - val
    o0 = a[0, 0]
    if w <= 0 or val <= o0 <= vah:
        return []
    prev_in = False
    for k in range(5, 66, 6):
        inside = val <= a[k, 3] <= vah
        if inside and prev_in:
            c = a[k, 3]
            if o0 > vah:
                px, _ = walk(a, k, -1, stop=vah + 0.25 * w, tgt=val)
                return [(-1, c, px)]
            px, _ = walk(a, k, 1, stop=val - 0.25 * w, tgt=vah)
            return [(1, c, px)]
        prev_in = inside
    return []


def s7(x):
    a = x["a"]
    hi, lo = a[:12, 1].max(), a[:12, 2].min()
    r, mid = hi - lo, (hi + lo) / 2
    for k in range(12, 77):
        c = a[k, 3]
        if c > hi:
            px, _ = walk(a, k, 1, stop=mid, tgt=hi + 0.5 * r)
            return [(1, c, px)]
        if c < lo:
            px, _ = walk(a, k, -1, stop=mid, tgt=lo - 0.5 * r)
            return [(-1, c, px)]
    return []


def s8(x):
    a, pc = x["a"], x["pc"]
    o0 = a[0, 0]
    g = o0 / pc - 1
    if not 0.001 <= abs(g) <= 0.01:
        return []
    d = -int(np.sign(g))
    px, _ = walk(a, -1, d, stop=pc * (1 + 2 * g), tgt=pc)
    return [(d, o0, px)]


def s9(x):
    a = x["a"]
    d = int(np.sign(a[0, 3] - a[0, 0]))
    if d == 0:
        return []
    ent = a[1, 0]
    stop = a[0, 2] if d == 1 else a[0, 1]
    R = abs(ent - stop)
    if R <= 0 or (d == 1 and ent <= stop) or (d == -1 and ent >= stop):
        return []
    px, _ = walk(a, 0, d, stop=stop, tgt=ent + d * 10 * R)
    return [(d, ent, px)]


def c1(x):
    a, vw = x["a"], x["vw"]
    c = a[11, 3]
    s = {int(np.sign(c - a[0, 0])), int(np.sign(c - vw[11])), int(np.sign(c - x["va"][2]))}
    return [(s.pop(), c, a[77, 3])] if len(s) == 1 and 0 not in s else []


def c2(x):
    return [t for t in s1(x) if t[0] == int(np.sign(t[1] - x["va"][2]))]


def c3(x):
    return s5(x) if x["vix"] < 20 else s1(x)


STRATS = {"S1": s1, "S2": s2, "S3": s3, "S4": s4, "S5": s5, "S6": s6, "S7": s7, "S8": s8, "S9": s9, "C1": c1, "C2": c2, "C3": c3}


def vix_prev():
    import yfinance as yf
    v = yf.download("^VIX", start="2018-12-01", progress=False, auto_adjust=False)["Close"]
    v = v.iloc[:, 0] if hasattr(v, "columns") else v
    v = v.shift(1).dropna()
    return {z.strftime("%Y-%m-%d"): float(x) for z, x in v.items()}


def bucket(v):
    return "<15" if v < 15 else "15–20" if v < 20 else "20–25" if v < 25 else "≥25"


def st(r):
    r = np.asarray(r, float)
    if len(r) == 0:
        return {"n": 0, "win": 0, "avg": 0, "pf": 0, "tot": 0}
    w, L = r[r > 0].sum(), -r[r < 0].sum()
    return {"n": len(r), "win": (r > 0).mean(), "avg": r.mean(), "pf": w / L if L > 0 else 99.0, "tot": r.sum()}


def main():
    D = load_days()
    V = vix_prev()
    days = sorted(D)
    moves = {d: np.abs(D[d][:, 3] / D[d][0, 0] - 1) for d in days}
    rows, spread = [], []
    for i in range(1, len(days)):
        day, prev = days[i], days[i - 1]
        if day not in V:
            continue
        a = D[day]
        sig = np.mean([moves[z] for z in days[i - 14:i]], axis=0) if i >= 14 else None
        x = {"a": a, "vw": vwap(a), "sig": sig, "pc": D[prev][77, 3], "va": value_area(D[prev]), "vix": V[day]}
        for s, f in STRATS.items():
            for d, ent, px in f(x):
                rows.append({"day": day, "s": s, "dir": d, "ret": d * (px / ent - 1) - COST, "vix": V[day]})
        d3 = int(np.sign(a[11, 3] - a[0, 0]))
        if d3:
            z = 0.52 * V[day] / 100 * math.sqrt(5.5 / 6.5 / 252)
            m = a[77, 3] / a[11, 3] - 1
            spread.append({"day": day, "vix": V[day], "win": d3 * m > -z, "opp": -d3 * m > -z})
    R = pd.DataFrame(rows)
    R["yr"] = R.day.str[:4]
    R["b"] = R.vix.map(bucket)
    R.to_csv(os.path.join(os.path.dirname(ls.DATA), "catalog_trades.csv"), index=False)
    L = ["# H-CAT: كتالوج استراتيجيات المحللين على SPY (5 دقائق، 2019–2026) — نتائج آلية", "",
         f"- أيام مختبرة: {R.day.nunique()} ({R.day.min()} → {R.day.max()})؛ كلفة 0.01% لكل صفقة؛ العائد على سهم SPY نفسه.",
         "- نقاط SPX تقريبية = المتوسط × 6,800.", "",
         "## 1) المقارنة العامة", "",
         "| الاستراتيجية | تطوير 2019–23: صفقات / فوز / عامل | تأكيد 2024–26: صفقات / فوز / عامل | متوسط الصفقة (نقاط SPX) | سنوات موجبة | الحكم |",
         "|---|---|---|---|---|---|"]
    verdict = {}
    for s in STRATS:
        x = R[R.s == s]
        a, b = st(x[x.yr < "2024"].ret), st(x[x.yr >= "2024"].ret)
        yrs = x.groupby("yr").ret.sum()
        ok = a["pf"] >= 1.1 and b["pf"] >= 1.1 and (yrs > 0).sum() >= 6
        verdict[s] = ok
        L.append(f"| {s} {NAMES[s]} | {a['n']} / {a['win']:.0%} / {a['pf']:.2f} | {b['n']} / {b['win']:.0%} / {b['pf']:.2f} | "
                 f"{st(x.ret)['avg'] * 6800:+.1f} | {(yrs > 0).sum()}/{len(yrs)} | {'تصمد ✅' if ok else '—'} |")
    L += ["", "## 2) حسب نوع اليوم (VIX إغلاق الأمس) — عامل الربح (عدد الصفقات)، كل السنوات", "",
          "| الاستراتيجية | <15 هادئ جداً | 15–20 عادي | 20–25 متوتر | ≥25 متذبذب جداً |", "|---|---|---|---|---|"]
    for s in STRATS:
        x = R[R.s == s]
        cells = []
        for bk in ("<15", "15–20", "20–25", "≥25"):
            y = st(x[x.b == bk].ret)
            cells.append(f"{y['pf']:.2f} ({y['n']})" if y["n"] else "—")
        L.append(f"| {s} | " + " | ".join(cells) + " |")
    L += ["", "## 3) نفس الجدول لفترة التأكيد 2024–26 فقط", "",
          "| الاستراتيجية | <15 | 15–20 | 20–25 | ≥25 |", "|---|---|---|---|---|"]
    for s in STRATS:
        x = R[(R.s == s) & (R.yr >= "2024")]
        cells = []
        for bk in ("<15", "15–20", "20–25", "≥25"):
            y = st(x[x.b == bk].ret)
            cells.append(f"{y['pf']:.2f} ({y['n']})" if y["n"] else "—")
        L.append(f"| {s} | " + " | ".join(cells) + " |")
    S = pd.DataFrame(spread)
    S["b"] = S.vix.map(bucket)
    L += ["", "## 4) S3 كبيع سبريد دلتا ~0.3 من 10:30 للإغلاق: نسبة النجاح بالاتجاه مقابل عكسه", "",
          "| نوع اليوم | أيام | نجاح بالاتجاه | نجاح بعكسه |", "|---|---|---|---|"]
    for bk in ("<15", "15–20", "20–25", "≥25", None):
        y = S if bk is None else S[S.b == bk]
        L.append(f"| {bk or 'الكل'} | {len(y)} | {y.win.mean():.0%} | {y.opp.mean():.0%} |")
    last = sorted(R.day.unique())[-8:]
    L += ["", "## 5) آخر 8 أيام تداول في البيانات (عائد اليوم % لكل استراتيجية)", "",
          "| اليوم | VIX | " + " | ".join(STRATS) + " |", "|---|---|" + "---|" * len(STRATS)]
    for dd in last:
        y = R[R.day == dd]
        L.append(f"| {dd} | {y.vix.iloc[0]:.1f} | " + " | ".join(f"{y[y.s == s].ret.sum() * 100:+.2f}" if (y.s == s).any() else "·" for s in STRATS) + " |")
    L += ["", "## 6) العائد السنوي % (مجموع الصفقات)", "", "| الاستراتيجية | " + " | ".join(sorted(R.yr.unique())) + " |",
          "|---|" + "---|" * R.yr.nunique()]
    for s in STRATS:
        yrs = R[R.s == s].groupby("yr").ret.sum()
        L.append(f"| {s} | " + " | ".join(f"{yrs.get(y, 0) * 100:+.1f}" for y in sorted(R.yr.unique())) + " |")
    L += ["", "**تصمد بالشروط المسجّلة:** " + (", ".join(f"{s} {NAMES[s]}" for s, v in verdict.items() if v) or "لا شيء")]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
