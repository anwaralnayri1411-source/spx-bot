#!/usr/bin/env python3
"""H-SMALLBOX (مسجّل في CLAUDE.md 8/12/2026 قبل الحساب): الصندوق الصغير المتحرك من نقاط ارتداد أمس.

عند الافتتاح: أقرب ارتداد من أمس تحت السعر دعم، وأقرب ارتداد فوقه مقاومة. داخلهما تذبذب؛ إغلاق شمعة (5د أو 15د) خلف حد
= كسر في جهته، فينقلب الحد المكسور وينتقل الصندوق للمستوى التالي. الأحداث: ارتداد من الحد، كسر، إعادة اختبار المكسور.
المقارنة بمستويات عشوائية داخل مدى أمس بالعدد نفسه، وأيام التذبذب بعلامة عند الافتتاح.
تشغيل على الخادم: python research/small_box.py [--out مسار] [--draw مسار.png]
"""
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OUT = os.path.join(HERE, "small_box_results.md")
TS = (0.5, 1.0)                     # عتبة الارتداد بالدولار (SPY)
TFS = (1, 3)                        # الكسر بإغلاق 5د (1) أو 15د (3 شموع)
R, S, HOLD, MERGE = 1.0, 0.5, 12, 0.15
H_SPREAD, MIN_PRICE, SESSION_MIN = 0.015, 0.02, 390
YEAR_MIN = 252 * SESSION_MIN
SEED = 11


def pivots(prev, T, u=1.0):
    """نقاط ارتداد جلسة (مصفوفة o,h,l,c): قمة/قاع محلي (±2 شمعة) ابتعد عنه السعر ≥ T×u خلال 3 شموع. أسعار مرتبة مدموجة."""
    h, l = prev[:, 1], prev[:, 2]
    lv = []
    for i in range(len(prev) - 1):
        w = slice(max(0, i - 2), i + 3)
        if h[i] >= h[w].max() and h[i] - l[i + 1:i + 4].min() >= T * u:
            lv.append(float(h[i]))
        if l[i] <= l[w].min() and h[i + 1:i + 4].max() - l[i] >= T * u:
            lv.append(float(l[i]))
    out = []
    for x in sorted(lv):
        if not out or x - out[-1] >= MERGE * u:
            out.append(x)
    return out


def outcome(a, i, L, d, u=1.0):
    """(نجح؟، فهرس الخروج، سعر الخروج): R×u في جهة d قبل اختراق S×u خلف L خلال HOLD شمعة."""
    stop, tgt = L - d * S * u, L + d * R * u
    if (d == 1 and a[i, 2] <= stop) or (d == -1 and a[i, 1] >= stop):
        return False, i, stop
    for j in range(i + 1, min(i + 1 + HOLD, len(a))):
        if (d == 1 and a[j, 2] <= stop) or (d == -1 and a[j, 1] >= stop):
            return False, j, stop
        if (d == 1 and a[j, 1] >= tgt) or (d == -1 and a[j, 2] <= tgt):
            return True, j, tgt
    j = min(i + HOLD, len(a) - 1)
    return None, j, float(a[j, 3])


def break_outcome(a, i, edge, nxt, d, tf, u=1.0):
    """الكسر: نجاح = وصول nxt (أو R×u من الإغلاق) قبل إغلاق شمعة tf عائد خلف edge خلال HOLD شمعة."""
    c = a[i, 3]
    tgt = nxt if nxt is not None else c + d * R * u
    for j in range(i + 1, min(i + 1 + HOLD, len(a))):
        if (d == 1 and a[j, 1] >= tgt) or (d == -1 and a[j, 2] <= tgt):
            return True, j, float(tgt)
        if (j + 1) % tf == 0 and ((d == 1 and a[j, 3] < edge) or (d == -1 and a[j, 3] > edge)):
            return False, j, float(a[j, 3])
    j = min(i + HOLD, len(a) - 1)
    return None, j, float(a[j, 3])


def simulate(a, levels, tf, u=1.0):
    """يمشي على شموع اليوم. يرجع (الأحداث، مقاطع الصندوق). الحدث: (نوع، نجح، i، سعر الدخول، جهة، j، سعر الخروج).
    المقطع: (من، إلى، دعم، مقاومة)؛ None = لا حد في تلك الجهة."""
    o = a[0, 0]
    below, above = [x for x in levels if x < o], [x for x in levels if x > o]
    if not below or not above:
        return [], []
    sup, res = max(below), min(above)
    ev, seg, start = [], [], 0
    used = set()                 # حد لُمس في حالة الصندوق الحالية
    retest = None                # (المستوى، الجهة، من شمعة)
    for i in range(1, len(a)):
        if res is not None and ("r", res) not in used and a[i, 1] >= res and a[i - 1, 3] < res:
            used.add(("r", res))
            ok, j, px = outcome(a, i, res, -1, u)
            ev.append(("ارتداد", ok, i, res, -1, j, px))
        if sup is not None and ("s", sup) not in used and a[i, 2] <= sup and a[i - 1, 3] > sup:
            used.add(("s", sup))
            ok, j, px = outcome(a, i, sup, 1, u)
            ev.append(("ارتداد", ok, i, sup, 1, j, px))
        if retest and i > retest[2]:
            L, d, _ = retest
            if (d == 1 and a[i, 2] <= L) or (d == -1 and a[i, 1] >= L):
                ok, j, px = outcome(a, i, L, d, u)
                ev.append(("إعادة اختبار", ok, i, L, d, j, px))
                retest = None
        if (i + 1) % tf:
            continue
        c = a[i, 3]
        d = 1 if res is not None and c > res else (-1 if sup is not None and c < sup else 0)
        if not d:
            continue
        edge = res if d == 1 else sup
        nxt = min((x for x in levels if x > c), default=None) if d == 1 else max((x for x in levels if x < c), default=None)
        ok, j, px = break_outcome(a, i, edge, nxt, d, tf, u)
        ev.append(("كسر", ok, i, float(c), d, j, px))
        seg.append((start, i, sup, res))
        start = i
        if d == 1:
            sup, res = edge, nxt
        else:
            sup, res = nxt, edge
        retest = (edge, d, i)
        used = set()
    seg.append((start, len(a) - 1, sup, res))
    return ev, seg


def ncdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs(Sx, K, T, sig, call):
    T = max(T, 1e-9)
    d1 = (math.log(Sx / K) + 0.5 * sig * sig * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    c = Sx * ncdf(d1) - K * ncdf(d2)
    return c if call else c - Sx + K


def opt_ret(p0x, d, i, j, px, sig):
    K = round(p0x)
    t0 = (SESSION_MIN - 5 * (i + 1)) / YEAR_MIN
    t1 = max((SESSION_MIN - 5 * (j + 1)) / YEAR_MIN, 1e-7)
    p0 = max(bs(p0x, K, t0, sig, d == 1), MIN_PRICE)
    p1 = max(bs(px, K, t1, sig, d == 1), 0.0)
    return p1 * (1 - H_SPREAD) / (p0 * (1 + H_SPREAD)) - 1


def run(days, D, vix):
    rng = np.random.default_rng(SEED)
    rows = []
    rngs = [float(D[d][:, 1].max() - D[d][:, 2].min()) for d in days]
    for t in range(21, len(days)):
        a, prev = D[days[t]], D[days[t - 1]]
        f1 = prev[:, 2].min() < a[0, 0] < prev[:, 1].max()
        f2 = np.mean(rngs[t - 3:t]) < np.median(rngs[t - 20:t])
        sig = vix.get(days[t])
        for T in TS:
            lv = pivots(prev, T)
            rnd = sorted(rng.uniform(prev[:, 2].min(), prev[:, 1].max(), size=len(lv)).tolist())
            for tf in TFS:
                for tag, levels in (("real", lv), ("rand", rnd)):
                    ev, _ = simulate(a, levels, tf)
                    for kind, ok, i, p0x, d, j, px in ev:
                        r8 = opt_ret(p0x, d, i, j, px, sig / 100 * 0.8) if sig and sig > 0 else np.nan
                        rows.append((days[t][:4], T, tf, tag, kind, ok is True, r8, f1, f2))
    return pd.DataFrame(rows, columns=["y", "T", "tf", "tag", "kind", "ok", "r8", "f1", "f2"])


def report(df, days):
    L = ["# الصندوق الصغير المتحرك (H-SMALLBOX) — نتائج آلية", "",
         f"- البيانات: {len(days)} يوماً SPY 5د ({days[0]} … {days[-1]})؛ النقاط بمقياس SPY (×10 ≈ SPX).",
         f"- ارتداد وإعادة اختبار: {R}$ قبل {S}$ خلال 60د. كسر: المستوى التالي (أو {R}$) قبل إغلاق عائد داخل الصندوق خلال 60د.",
         "- العقد: ATM لليوم، بلاك-شولز بـVIX أمس × 0.8، فرق 1.5%. «سنوات» = سنوات تفوّق فيها الحقيقي على العشوائي.", ""]
    for flt, name in ((None, "كل الأيام"), ("f1", "ت1: الافتتاح داخل مدى أمس"), ("f2", "ت2: آخر 3 جلسات أضيق من المعتاد")):
        x = df if flt is None else df[df[flt]]
        L += [f"## {name}", "", "| الحدث | عتبة الارتداد | الكسر بشمعة | أحداث | نجاح حقيقي | عشوائي | الفرق | سنوات | العقد حقيقي | عشوائي |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for kind in ("ارتداد", "كسر", "إعادة اختبار"):
            for T in TS:
                for tf in TFS:
                    g = x[(x.kind == kind) & (x["T"] == T) & (x.tf == tf)]
                    r, q = g[g.tag == "real"], g[g.tag == "rand"]
                    if r.empty or q.empty:
                        continue
                    ys = [y for y in sorted(r.y.unique()) if len(q[q.y == y])]
                    win = sum(1 for y in ys if r[r.y == y].ok.mean() > q[q.y == y].ok.mean())
                    L.append(f"| {kind} | {T * 10:g} نقاط | {'5د' if tf == 1 else '15د'} | {len(r)} | {r.ok.mean():.1%} | {q.ok.mean():.1%} | "
                             f"{(r.ok.mean() - q.ok.mean()) * 100:+.1f} | {win}/{len(ys)} | {r.r8.mean():+.1%} | {q.r8.mean():+.1%} |")
        L.append("")
    return "\n".join(L)


# ====================== الرسم للتحقق البصري ======================
def draw(path, ndays=3, T=0.5):
    """صناديق آخر ndays جلسات على SPX (ياهو 5د) كما يحسبها الكود، صورة PNG عبر cards.render_png."""
    import yfinance as yf
    import cards
    ix = yf.Ticker("^GSPC").history(period="10d", interval="5m").dropna(subset=["Close"])
    ix.index = ix.index.tz_convert("America/New_York")
    ix = ix.between_time("09:30", "15:55")
    ds = sorted(set(ix.index.date))
    panels = []
    for k in range(len(ds) - ndays, len(ds)):
        prev = ix[ix.index.date == ds[k - 1]][["Open", "High", "Low", "Close"]].to_numpy(float)
        a = ix[ix.index.date == ds[k]][["Open", "High", "Low", "Close"]].to_numpy(float)
        lv = pivots(prev, T, 10.0)
        ev, seg = simulate(a, lv, 1, 10.0)
        panels.append(panel_svg(ds[k], a, lv, ev, seg))
    html = ('<!doctype html><html dir="rtl" lang="ar"><meta charset="utf-8"><style>body{width:1500px;background:#0b0e16;color:#e8e6df;'
            "font-family:'Noto Sans Arabic','DejaVu Sans',sans-serif;padding:20px}h1{color:#c9a227;font-size:28px}"
            "p{color:#9aa3b2;font-size:16px;margin:4px 0 14px}h2{font-size:20px;margin:18px 0 6px}</style>"
            "<h1>الصندوق الصغير المتحرك · SPX شموع 5 دقائق</h1>"
            f"<p>مستويات كل يوم = نقاط ارتداد اليوم السابق (≥ {T * 10:g} نقاط خلال 3 شموع). الأخضر دعم، والأحمر مقاومة، "
            "والمستطيل الصندوق الصغير. ▲▼ كسر بإغلاق شمعة 5د، والدائرة لمس حد الصندوق. الخطوط الرمادية بقية مستويات أمس.</p>"
            + "".join(panels) + "</html>")
    open(path, "wb").write(cards.render_png(html))


def panel_svg(day, a, lv, ev, seg):
    W, H, pl, pr, pt, pb = 1460, 430, 70, 20, 10, 25
    bx = [x for _, _, s_, r_ in seg for x in (s_, r_) if x is not None]
    lo = min([float(a[:, 2].min())] + bx)
    hi = max([float(a[:, 1].max())] + bx)
    lo, hi = lo - 3, hi + 3
    n = len(a)
    X = lambda i: pl + (i + 0.5) * (W - pl - pr) / n  # noqa: E731
    Y = lambda p: pt + (hi - p) * (H - pt - pb) / (hi - lo)  # noqa: E731
    bw = (W - pl - pr) / n * 0.6
    s = [f'<svg width="{W}" height="{H}" style="background:#0f1420;border-radius:12px">']
    for x in lv:
        if lo <= x <= hi:
            s.append(f'<line x1="{pl}" x2="{W - pr}" y1="{Y(x):.1f}" y2="{Y(x):.1f}" stroke="#3a4152" stroke-dasharray="3 4"/>'
                     f'<text x="4" y="{Y(x) + 4:.1f}" fill="#7d8595" font-size="12">{x:,.0f}</text>')
    for i0, i1, sp, rs in seg:
        if sp is not None and rs is not None:
            s.append(f'<rect x="{X(i0) - bw:.1f}" y="{Y(rs):.1f}" width="{X(i1) - X(i0) + bw:.1f}" height="{Y(sp) - Y(rs):.1f}" '
                     'fill="#c9a22714" stroke="#c9a22766"/>')
        for v, col in ((sp, "#2ecc71"), (rs, "#e74c3c")):
            if v is not None:
                s.append(f'<line x1="{X(i0):.1f}" x2="{X(i1):.1f}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="{col}" stroke-width="2"/>'
                         f'<text x="{X(i0) + 4:.1f}" y="{Y(v) - 4:.1f}" fill="{col}" font-size="13" font-weight="700">{v:,.1f}</text>')
    for i, (o, h, l, c) in enumerate(a):
        col = "#2ecc71" if c >= o else "#e74c3c"
        s.append(f'<line x1="{X(i):.1f}" x2="{X(i):.1f}" y1="{Y(h):.1f}" y2="{Y(l):.1f}" stroke="{col}"/>'
                 f'<rect x="{X(i) - bw / 2:.1f}" y="{Y(max(o, c)):.1f}" width="{bw:.1f}" height="{max(abs(Y(o) - Y(c)), 1):.1f}" fill="{col}"/>')
    for kind, ok, i, p, d, j, px in ev:
        mark = {True: "#2ecc71", False: "#e74c3c", None: "#9aa3b2"}[ok]
        if kind == "كسر":
            s.append(f'<text x="{X(i) - 7:.1f}" y="{Y(p) + (-14 if d == 1 else 24):.1f}" fill="{mark}" font-size="20">{"▲" if d == 1 else "▼"}</text>')
        else:
            s.append(f'<circle cx="{X(i):.1f}" cy="{Y(p):.1f}" r="7" fill="none" stroke="{mark}" stroke-width="2.5"/>')
    for i in range(0, n, 12):
        s.append(f'<text x="{X(i) - 16:.1f}" y="{H - 6}" fill="#7d8595" font-size="12">{9 + (30 + 5 * i) // 60:02d}:{(30 + 5 * i) % 60:02d}</text>')
    s.append("</svg>")
    res = "، ".join(f"{k} {'✓' if ok else ('✗' if ok is False else '—')}" for k, ok, *_ in ev) or "لا أحداث"
    return f"<h2>{day}</h2>" + "".join(s) + f'<p>الأحداث بالترتيب (✓ نجح، ✗ فشل، — لا هذا ولا ذاك): {res}</p>'


def main(argv):
    if "--draw" in argv:
        draw(argv[argv.index("--draw") + 1])
        if "--out" not in argv:
            return
    import catalog as cat
    D = cat.load_days()
    days = sorted(D)
    try:
        from option_buyer_cost import load_vix
        v = load_vix()
        vix = {d.strftime("%Y-%m-%d"): float(x) for d, x in v.items() if np.isfinite(x)}
    except Exception as e:  # noqa: BLE001
        print("VIX:", e)
        vix = {}
    df = run(days, D, vix)
    txt = report(df, days)
    out = argv[argv.index("--out") + 1] if "--out" in argv else OUT
    open(out, "w", encoding="utf-8").write(txt)
    print(txt)


if __name__ == "__main__":
    main(sys.argv[1:])
