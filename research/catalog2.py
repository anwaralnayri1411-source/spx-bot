#!/usr/bin/env python3
"""H-CAT2 + H-CATMAP2 (مسجّلان مسبقاً في CLAUDE.md 2/12/2026): الدفعة الثانية من استراتيجيات المحللين (S10–S20، C4–C6)
وخرائط «أي استراتيجية لأي يوم» بثلاثة تقسيمات (VIX الأمس، تذبذب الافتتاح الفعلي، وتقاطعهما). لا يستدعي Alpaca.
يحتاج catalog_trades.csv من research/catalog.py.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/catalog2.py
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import catalog as cat  # noqa: E402
import levels_study as ls  # noqa: E402

OUT = os.path.join(HERE, "catalog2_results.md")
COST = cat.COST
NAMES = {
    "S10": "كسر قمة/قاع أمس",
    "S11": "حساء السلاحف اليومي (Raschke)",
    "S12": "Crabel NR7 + نطاق 30د",
    "S13": "Dalton Open Drive",
    "S14": "Dalton Open Rejection Reverse",
    "S15": "Gap and Go",
    "S16": "يوم الترند: الساعة الأخيرة",
    "S17": "ارتداد منتصف اليوم لـVWAP",
    "S18": "Holy Grail (Raschke)",
    "S19": "تقاطع EMA9/21 + VWAP",
    "S20": "قبول خارج منطقة القيمة (بروفايل)",
    "C4": "دمج: Open Drive + افتتاح خارج منطقة القيمة",
    "C5": "دمج: S4 + افتتاح خارج منطقة القيمة",
    "C6": "دمج: الساعة الأولى في الأيام الهادئة فعلياً",
}
PRE10 = {"S8", "S9", "S15"}


def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def adx(a, n=14):
    h, l, c = a[:, 1], a[:, 2], a[:, 3]
    m = len(c)
    tr, pdm, ndm = np.zeros(m), np.zeros(m), np.zeros(m)
    for i in range(1, m):
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm[i] = up if up > dn and up > 0 else 0.0
        ndm[i] = dn if dn > up and dn > 0 else 0.0
    out = np.full(m, np.nan)
    pdi_a, ndi_a = np.full(m, np.nan), np.full(m, np.nan)
    if m < 2 * n + 1:
        return out, pdi_a, ndi_a
    st, sp, sn = tr[1:n + 1].sum(), pdm[1:n + 1].sum(), ndm[1:n + 1].sum()
    dx = np.full(m, np.nan)
    for i in range(n, m):
        if i > n:
            st, sp, sn = st - st / n + tr[i], sp - sp / n + pdm[i], sn - sn / n + ndm[i]
        pdi, ndi = (100 * sp / st, 100 * sn / st) if st > 0 else (0.0, 0.0)
        pdi_a[i], ndi_a[i] = pdi, ndi
        dx[i] = 100 * abs(pdi - ndi) / (pdi + ndi) if pdi + ndi > 0 else 0.0
    out[2 * n - 1] = np.nanmean(dx[n:2 * n])
    for i in range(2 * n, m):
        out[i] = (out[i - 1] * (n - 1) + dx[i]) / n
    return out, pdi_a, ndi_a


def s10(x):
    a, P = x["a"], x["P"]
    hi, lo = P[:, 1].max(), P[:, 2].min()
    for k in range(2, 54):
        c = a[k, 3]
        if c > hi:
            return [(1, c, cat.walk(a, k, 1, stop=hi * 0.998)[0])]
        if c < lo:
            return [(-1, c, cat.walk(a, k, -1, stop=lo * 1.002)[0])]
    return []


def s11(x):
    a, P = x["a"], x["P"]
    hi, lo = P[:, 1].max(), P[:, 2].min()
    above = below = False
    for k in range(0, 60):
        above, below = above or a[k, 1] > hi, below or a[k, 2] < lo
        c = a[k, 3]
        if above and c < hi:
            stop = a[:k + 1, 1].max()
            R = stop - c
            if R > 0:
                return [(-1, c, cat.walk(a, k, -1, stop=stop, tgt=c - 2 * R)[0])]
        if below and c > lo:
            stop = a[:k + 1, 2].min()
            R = c - stop
            if R > 0:
                return [(1, c, cat.walk(a, k, 1, stop=stop, tgt=c + 2 * R)[0])]
    return []


def s12(x):
    if not x["nr7"]:
        return []
    a = x["a"]
    hi, lo = a[:6, 1].max(), a[:6, 2].min()
    for k in range(6, 54):
        c = a[k, 3]
        if c > hi:
            return [(1, c, cat.walk(a, k, 1, stop=lo)[0])]
        if c < lo:
            return [(-1, c, cat.walk(a, k, -1, stop=hi)[0])]
    return []


def s13(x):
    a = x["a"]
    o0, c5 = a[0, 0], a[5, 3]
    if a[:6, 2].min() >= o0 * 0.9995 and c5 >= o0 * 1.003:
        return [(1, c5, cat.walk(a, 5, 1, stop=o0)[0])]
    if a[:6, 1].max() <= o0 * 1.0005 and c5 <= o0 * 0.997:
        return [(-1, c5, cat.walk(a, 5, -1, stop=o0)[0])]
    return []


def s14(x):
    a = x["a"]
    o0, c5 = a[0, 0], a[5, 3]
    h15, l15 = a[:3, 1].max(), a[:3, 2].min()
    if h15 >= o0 * 1.002 and c5 < o0:
        return [(-1, c5, cat.walk(a, 5, -1, stop=h15)[0])]
    if l15 <= o0 * 0.998 and c5 > o0:
        return [(1, c5, cat.walk(a, 5, 1, stop=l15)[0])]
    return []


def s15(x):
    a = x["a"]
    o0 = a[0, 0]
    g = o0 / x["pc"] - 1
    if not 0.003 <= abs(g) <= 0.015:
        return []
    d, c2 = int(np.sign(g)), a[2, 3]
    if d * (c2 - o0) <= 0:
        return []
    stop = a[:3, 2].min() if d == 1 else a[:3, 1].max()
    return [(d, c2, cat.walk(a, 2, d, stop=stop)[0])]


def s16(x):
    a, vw = x["a"], x["vw"]
    o0, c = a[0, 0], a[65, 3]
    hi, lo = a[:66, 1].max(), a[:66, 2].min()
    m = c / o0 - 1
    if m >= 0.005 and c > vw[65] and c >= lo + 0.75 * (hi - lo):
        return [(1, c, a[77, 3])]
    if m <= -0.005 and c < vw[65] and c <= hi - 0.75 * (hi - lo):
        return [(-1, c, a[77, 3])]
    return []


def s17(x):
    a, vw = x["a"], x["vw"]
    c = a[29, 3]
    dev = c / vw[29] - 1
    if abs(dev) < 0.003:
        return []
    d = -int(np.sign(dev))
    stop = c + 2 * (c - vw[29])
    px, _ = cat.walk(a, 29, d, stop=stop, exit_fn=lambda j: j >= 65 or (a[j, 3] - vw[j]) * d >= 0)
    return [(d, c, px)]


def s18(x):
    a = x["a"]
    e20 = ema(a[:, 3], 20)
    ad, pdi, ndi = x["adx"]
    for k in range(28, 65):
        if not ad[k] > 30:
            continue
        if pdi[k] > ndi[k] and a[k, 2] <= e20[k] < a[k, 3] and a[k + 1, 1] > a[k, 1]:
            ent, stop = max(a[k, 1], a[k + 1, 0]), a[k, 2]
            R = ent - stop
            if R > 0:
                return [(1, ent, cat.walk(a, k, 1, stop=stop, tgt=ent + 2 * R)[0])]
        if ndi[k] > pdi[k] and a[k, 1] >= e20[k] > a[k, 3] and a[k + 1, 2] < a[k, 2]:
            ent, stop = min(a[k, 2], a[k + 1, 0]), a[k, 1]
            R = stop - ent
            if R > 0:
                return [(-1, ent, cat.walk(a, k, -1, stop=stop, tgt=ent - 2 * R)[0])]
    return []


def s19(x):
    a, vw = x["a"], x["vw"]
    e9, e21 = ema(a[:, 3], 9), ema(a[:, 3], 21)
    tr, pos, ent = [], 0, 0.0
    for k in range(6, 77):
        c = a[k, 3]
        up = e9[k] > e21[k] and e9[k - 1] <= e21[k - 1]
        dn = e9[k] < e21[k] and e9[k - 1] >= e21[k - 1]
        if pos == 1 and dn or pos == -1 and up:
            tr.append((pos, ent, c))
            pos = 0
        if pos == 0 and len(tr) < 3:
            if up and c > vw[k]:
                pos, ent = 1, c
            elif dn and c < vw[k]:
                pos, ent = -1, c
    if pos:
        tr.append((pos, ent, a[77, 3]))
    return tr


def s20(x):
    a = x["a"]
    val, vah, _ = x["va"]
    w, o0, c5 = vah - val, a[0, 0], a[5, 3]
    if w <= 0:
        return []
    if o0 > vah and a[:6, 2].min() > vah:
        return [(1, c5, cat.walk(a, 5, 1, stop=vah - 0.25 * w)[0])]
    if o0 < val and a[:6, 1].max() < val:
        return [(-1, c5, cat.walk(a, 5, -1, stop=val + 0.25 * w)[0])]
    return []


def outside_agree(x, d):
    val, vah, _ = x["va"]
    o0 = x["a"][0, 0]
    return (d == 1 and o0 > vah) or (d == -1 and o0 < val)


def c4(x):
    return [t for t in s13(x) if outside_agree(x, t[0])]


def c5(x):
    return [t for t in cat.s4(x) if outside_agree(x, t[0])]


def c6(x):
    return cat.s3(x) if x["ratio"] is not None and x["ratio"] < 0.8 else []


STRATS = {"S10": s10, "S11": s11, "S12": s12, "S13": s13, "S14": s14, "S15": s15, "S16": s16, "S17": s17, "S18": s18,
          "S19": s19, "S20": s20, "C4": c4, "C5": c5, "C6": c6}


def rbucket(r):
    if r is None or np.isnan(r):
        return None
    return "هادئ" if r < 0.8 else "عادي" if r <= 1.25 else "متذبذب"


def main():
    D = cat.load_days()
    V = cat.vix_prev()
    days = sorted(D)
    rng = {d: D[d][:, 1].max() - D[d][:, 2].min() for d in days}
    r30 = {d: (D[d][:6, 1].max() - D[d][:6, 2].min()) / D[d][0, 0] for d in days}
    rows, feat = [], {}
    for i in range(1, len(days)):
        day, prev = days[i], days[i - 1]
        a = D[day]
        ratio = r30[day] / np.median([r30[z] for z in days[i - 20:i]]) if i >= 20 else None
        feat[day] = ratio
        if day not in V:
            continue
        nr7 = i >= 7 and rng[prev] <= min(rng[z] for z in days[i - 7:i])
        x = {"a": a, "vw": cat.vwap(a), "pc": D[prev][77, 3], "P": D[prev], "va": cat.value_area(D[prev]),
             "nr7": nr7, "ratio": ratio, "adx": adx(a)}
        for s, f in STRATS.items():
            for d, ent, px in f(x):
                rows.append({"day": day, "s": s, "dir": d, "ret": d * (px / ent - 1) - COST, "vix": V[day]})
    R = pd.DataFrame(rows)
    R["yr"] = R.day.str[:4]
    R["b"] = R.vix.map(cat.bucket)
    base = os.path.dirname(ls.DATA)
    R.to_csv(os.path.join(base, "catalog2_trades.csv"), index=False)
    A = pd.concat([pd.read_csv(os.path.join(base, "catalog_trades.csv"), dtype={"yr": str}), R], ignore_index=True)
    A["rb"] = A.day.map(lambda d: rbucket(feat.get(d)))
    st = cat.st
    L = ["# H-CAT2 + H-CATMAP2: الدفعة الثانية وخرائط نوع اليوم — نتائج آلية", "",
         f"- أيام: {R.day.nunique()} ({R.day.min()} → {R.day.max()})؛ كلفة 0.01%؛ نقاط SPX ≈ المتوسط × 6,800.", "",
         "## 1) الاستراتيجيات الجديدة", "",
         "| الاستراتيجية | تطوير 2019–23: صفقات / فوز / عامل | تأكيد 2024–26: صفقات / فوز / عامل | متوسط (نقاط SPX) | سنوات موجبة | الحكم |",
         "|---|---|---|---|---|---|"]
    for s in STRATS:
        x = R[R.s == s]
        a_, b_ = st(x[x.yr < "2024"].ret), st(x[x.yr >= "2024"].ret)
        yrs = x.groupby("yr").ret.sum()
        ok = a_["pf"] >= 1.1 and b_["pf"] >= 1.1 and (yrs > 0).sum() >= 6
        L.append(f"| {s} {NAMES[s]} | {a_['n']} / {a_['win']:.0%} / {a_['pf']:.2f} | {b_['n']} / {b_['win']:.0%} / {b_['pf']:.2f} | "
                 f"{st(x.ret)['avg'] * 6800:+.1f} | {(yrs > 0).sum()}/{len(yrs)} | {'تصمد ✅' if ok else '—'} |")
    allS = [f"S{i}" for i in range(1, 21)]
    for title, col, keys, per in (("VIX الأمس", "b", ("<15", "15–20", "20–25", "≥25"), "تطوير ← تأكيد"),
                                  ("تذبذب الافتتاح الفعلي (مدى أول 30د ÷ وسيطه)", "rb", ("هادئ", "عادي", "متذبذب"), "تطوير ← تأكيد")):
        L += ["", f"## عامل الربح حسب {title} ({per}، عدد صفقات التأكيد)", "",
              "| الاستراتيجية | " + " | ".join(keys) + " |", "|---|" + "---|" * len(keys)]
        for s in allS + list(cat.STRATS)[9:] + ["C4", "C5", "C6"]:
            x = A[A.s == s]
            cells = []
            for kk in keys:
                y = x[x[col] == kk]
                p, q = st(y[y.yr < "2024"].ret), st(y[y.yr >= "2024"].ret)
                cells.append(f"{p['pf']:.2f} ← {q['pf']:.2f} ({q['n']})" if p["n"] else "—")
            L.append(f"| {s} | " + " | ".join(cells) + " |")
    # الخرائط
    P = A[A.s.isin(allS)].copy()
    inv = P.copy()
    inv["ret"] = -P.ret - 2 * COST
    inv["s"] = P.s + "م"
    P = pd.concat([P, inv], ignore_index=True)
    P["dev"] = P.yr < "2024"
    P["vb"] = P.b + " / " + P.rb.fillna("?")
    schemes = (("أ) VIX الأمس", "b", False), ("ب) تذبذب الافتتاح الفعلي", "rb", True), ("ج) VIX × تذبذب الافتتاح", "vb", True))
    for title, col, excl in schemes:
        Q = P[P[col].notna() & ~P[col].astype(str).str.contains(r"\?")]
        if excl:
            Q = Q[~Q.s.str.rstrip("م").isin(PRE10)]
        L += ["", f"## خريطة {title}", "", "| الخانة | المختارة | تطوير: صفقات / عامل | تأكيد: صفقات / فوز / عامل | متوسط تأكيد (نقاط SPX) |",
              "|---|---|---|---|---|"]
        picked = []
        for cell in sorted(Q[col].unique()):
            y = Q[(Q[col] == cell) & Q.dev]
            best, bpf = None, 0
            for s, g in y.groupby("s"):
                p = st(g.ret)
                if p["n"] >= 60 and p["pf"] > bpf:
                    best, bpf = s, p["pf"]
            if best is None:
                L.append(f"| {cell} | لا تداول | — | — | — |")
                continue
            z = Q[(Q[col] == cell) & (Q.s == best)]
            p, q = st(z[z.dev].ret), st(z[~z.dev].ret)
            picked.append(z[~z.dev])
            L.append(f"| {cell} | {best} | {p['n']} / {p['pf']:.2f} | {q['n']} / {q['win']:.0%} / {q['pf']:.2f} | {q['avg'] * 6800:+.1f} |")
        M = pd.concat(picked) if picked else pd.DataFrame(columns=P.columns)
        m = st(M.ret)
        yrs = {y: M[M.yr == y].ret.sum() for y in ("2024", "2025", "2026")}
        ok = m["pf"] >= 1.1 and all(v > 0 for v in yrs.values())
        L += ["", f"- **الخريطة كاملة 2024–26:** {m['n']} صفقة، فوز {m['win']:.0%}، عامل {m['pf']:.2f}، "
              + "، ".join(f"{y} {v * 100:+.1f}%" for y, v in yrs.items()) + " → " + ("**تصمد** ✅" if ok else "**لا تصمد** ❌")]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
