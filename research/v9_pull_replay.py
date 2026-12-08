#!/usr/bin/env python3
"""H-V9PULL (مسجّل في CLAUDE.md 8/12/2026 قبل الكود): v9 (s0) بدخول الارتداد في أيام الضيق — إعادة تشغيل.

إشارات s0 الحقيقية من سجل المختبر، وشموع ^GSPC 5د. النسختان تُقيَّمان بالمعايرة نفسها (H-V9SPY):
هدف +0.45% = +500$، وقف −0.20% = −300$، وإلا 15:55 خطياً محصوراً؛ الوقف أولاً إن اجتمعا في الشمعة.
تشغيل على الخادم: python research/v9_pull_replay.py [--out مسار]
"""
import csv
import os
import sys

import pandas as pd

TRADES = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "mgt_lab", "trades.csv")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "v9_pull_replay_results.md")
TGT, STP, WIN, LOSS = 0.0045, 0.0020, 500.0, -300.0   # تُستبدل من صفقات s0 نفسها (calibrate)
LATE, WAIT_MIN, PULL = 0.8, 30, 10.0
TREND = 0.35
CAL = {}


def value(bars, t0, px, s):
    """قيمة صفقة بالمعايرة: من الشمعة التي تحوي t0 حتى 15:55."""
    tg, sp = px * (1 + s * TGT), px * (1 - s * STP)
    after = bars[bars.index >= t0.floor("5min") + pd.Timedelta(minutes=5)]   # من الشمعة التالية فقط
    for ts, b in after.iterrows():
        if ts.time() >= pd.Timestamp("15:55").time():
            mv = s * (b.Open - px)
            return max(LOSS, min(WIN, mv / (px * TGT) * WIN if mv > 0 else mv / (px * STP) * -LOSS)), "15:55"
        hit_s = (b.Low <= sp) if s == 1 else (b.High >= sp)
        hit_t = (b.High >= tg) if s == 1 else (b.Low <= tg)
        if hit_s:
            return LOSS, "وقف"
        if hit_t:
            return WIN, "هدف"
    mv = s * (after.Close.iloc[-1] - px) if len(after) else 0.0
    return max(LOSS, min(WIN, mv / (px * TGT) * WIN if mv > 0 else mv / (px * STP) * -LOSS)), "آخر"


def late_pos(bars, t, S, s):
    """1 = عند طرف حركة الساعة السابقة في جهة الإشارة."""
    b = bars[(bars.index < t) & (bars.index >= t - pd.Timedelta(minutes=60))]
    if b.empty:
        return None
    lo, hi = b.Low.min(), b.High.max()
    p = (S - lo) / (hi - lo) if hi > lo else 0.5
    return p if s == 1 else 1 - p


def pull_entry(bars, t, S, s, depth):
    """أول لمس لسعر الإشارة ∓ depth خلال WAIT_MIN دقيقة بعد الإشارة: (وقت، سعر) أو None."""
    lim = S - s * depth
    w = bars[(bars.index >= t.floor("5min") + pd.Timedelta(minutes=5)) & (bars.index < t + pd.Timedelta(minutes=WAIT_MIN))]
    for ts, b in w.iterrows():
        if (s == 1 and b.Low <= lim) or (s == -1 and b.High >= lim):
            return ts, lim
    return None


def calibrate(rows, h):
    """من صفقات s0 الحقيقية: وسيط حركة SPX (نسبة) عند شمعة الخروج للهدف وللوقف، ووسيط الدولار."""
    global TGT, STP, WIN, LOSS
    tg, sp, w, l = [], [], [], []
    for r in rows:
        if not r.get("closed_at") or r["why"] not in ("هدف", "وقف"):
            continue
        tc = pd.Timestamp(r["closed_at"]).floor("5min")
        if tc not in h.index:
            continue
        b, S, s = h.loc[tc], float(r["S"]), 1 if r["side"] == "CALL" else -1
        if r["why"] == "هدف":
            tg.append(s * ((b.High if s == 1 else b.Low) - S) / S); w.append(float(r["usd"]))
        else:
            sp.append(-s * ((b.Low if s == 1 else b.High) - S) / S); l.append(float(r["usd"]))
    import statistics as st
    TGT, STP, WIN, LOSS = st.median(tg), st.median(sp), st.median(w), st.median(l)
    return dict(n_t=len(tg), n_s=len(sp), tgt=TGT, stp=STP, win=WIN, loss=LOSS)


def run(depth=PULL):
    import yfinance as yf
    rows = [r for r in csv.DictReader(open(TRADES, encoding="utf-8")) if r["vid"] == "s0" and r["sess"] == "rth"]
    h = yf.Ticker("^GSPC").history(period="60d", interval="5m")
    h.index = h.index.tz_convert("America/New_York")
    h = h[(h.index.time >= pd.Timestamp("09:30").time()) & (h.index.time < pd.Timestamp("16:00").time())]
    dly = yf.Ticker("^GSPC").history(period="6mo", interval="1d")
    dly.index = dly.index.date
    global CAL
    CAL = calibrate(rows, h)
    drng = (dly.High - dly.Low)
    out = []
    taken = {}
    for r in sorted(rows, key=lambda r: r["t"]):
        t = pd.Timestamp(r["t"])
        d = t.date()
        g = h[h.index.date == d]
        if g.empty or d not in drng.index:
            continue
        i = list(drng.index).index(d)
        narrow = i >= 20 and drng.iloc[i - 3:i].mean() < drng.iloc[i - 20:i].median()
        trend = abs(g.Close.iloc[-1] - g.Open.iloc[0]) / (g.High.max() - g.Low.min()) >= TREND
        s = 1 if r["side"] == "CALL" else -1
        S = float(r["S"])
        base, why_b = value(g, t, S, s)
        k = (d, s)
        pos = late_pos(g, t, S, s)
        if not narrow:
            alt, how = base, "كما هي"
        elif taken.get(k):
            alt, how = 0.0, "إضافة ممنوعة"
        elif pos is not None and pos >= LATE:
            e = pull_entry(g, t, S, s, depth)
            if e is None:
                alt, how = 0.0, "لا ارتداد — أُلغيت"
            else:
                alt, _ = value(g, e[0], e[1], s)
                how = f"دخول بعد ارتداد {e[0]:%H:%M}"
                taken[k] = True
        else:
            alt, how = base, "غير متأخرة"
            taken[k] = True
        out.append(dict(day=str(d), t=t.strftime("%H:%M"), side=r["side"], S=S, narrow=narrow, trend=trend, pos=pos,
                        real=float(r["usd"]), base=base, alt=alt, how=how))
    return pd.DataFrame(out)


def report(df, extra):
    by = df.groupby("day").agg(narrow=("narrow", "first"), trend=("trend", "first"), real=("real", "sum"), base=("base", "sum"), alt=("alt", "sum"))
    tr = by[by.trend]
    ok1 = df.alt.sum() > df.base.sum()
    ok2 = by.alt.min() >= by.base.min()
    ok3 = tr.alt.sum() >= 0.9 * tr.base.sum()
    L = ["# v9 بدخول الارتداد في أيام الضيق (H-V9PULL) — إعادة تشغيل", "",
         f"- {df.day.nunique()} يوماً ({df.day.min()} … {df.day.max()})، {len(df)} إشارة s0. أيام الضيق عند الافتتاح: {int(by.narrow.sum())}.",
         f"- المعايرة من صفقات s0 نفسها: هدف عند +{CAL['tgt']:.2%} (≈{CAL['tgt']*7250:.0f} نقطة) = {CAL['win']:+.0f}$ ({CAL['n_t']} صفقة)، وقف عند −{CAL['stp']:.2%} (≈{CAL['stp']*7250:.0f} نقطة) = {CAL['loss']:+.0f}$ ({CAL['n_s']} صفقة)، وإلا 15:55 خطياً. التقييم من الشمعة التالية للإشارة.",
         f"- **شرط الصلاحية:** s0 بالمعايرة {df.base.sum():+,.0f}$ مقابل الحقيقي {df.real.sum():+,.0f}$ → {'صالح' if abs(df.base.sum() - df.real.sum()) <= 0.3 * abs(df.real.sum()) else '**غير صالح للحكم**'}.", "",
         "| | s0 الحقيقي | s0 بالمعايرة | H-V9PULL |", "|---|---|---|---|",
         f"| الصافي | {df.real.sum():+,.0f}$ | {df.base.sum():+,.0f}$ | {df.alt.sum():+,.0f}$ |",
         f"| أسوأ يوم | {by.real.min():+,.0f}$ | {by.base.min():+,.0f}$ | {by.alt.min():+,.0f}$ |",
         f"| أيام الاتجاه | {tr.real.sum():+,.0f}$ | {tr.base.sum():+,.0f}$ | {tr.alt.sum():+,.0f}$ |",
         f"| أيام الضيق | {by[by.narrow].real.sum():+,.0f}$ | {by[by.narrow].base.sum():+,.0f}$ | {by[by.narrow].alt.sum():+,.0f}$ |", "",
         f"**المعيار:** صافي أعلى {'✔' if ok1 else '✘'} · أسوأ يوم ليس أسوأ {'✔' if ok2 else '✘'} · أيام الاتجاه ≥ 90% {'✔' if ok3 else '✘'} → **{'نجح' if ok1 and ok2 and ok3 else 'لم ينجح'}**", "",
         "## الأيام", "", "| اليوم | ضيق | اتجاه | s0 حقيقي | s0 معايرة | H-V9PULL |", "|---|---|---|---|---|---|"]
    for d, b in by.iterrows():
        L.append(f"| {d} | {'نعم' if b.narrow else ''} | {'نعم' if b.trend else 'تذبذب'} | {b.real:+,.0f} | {b.base:+,.0f} | {b.alt:+,.0f} |")
    L += ["", "## صفقات أيام الضيق", "", "| اليوم | الوقت | الجهة | السعر | طرف الساعة | s0 معايرة | H-V9PULL | ما حدث |", "|---|---|---|---|---|---|---|---|"]
    for _, r in df[df.narrow].iterrows():
        L.append(f"| {r.day} | {r.t} | {r.side} | {r.S:.0f} | {r.pos:.2f} | {r.base:+.0f} | {r.alt:+.0f} | {r.how} |")
    L += ["", "## استكشاف (لا يدخل في الحكم): عمق الارتداد", "", "| العمق | الصافي | أسوأ يوم | أيام الضيق |", "|---|---|---|---|"]
    for dep, x in extra:
        bx = x.groupby("day").alt.sum()
        L.append(f"| {dep:g} نقاط | {x.alt.sum():+,.0f}$ | {bx.min():+,.0f}$ | {x[x.narrow].alt.sum():+,.0f}$ |")
    L += ["", "**تحفظات:** 17 يوماً؛ أيام الضيق متركزة في أسبوع واحد؛ المعايرة بالنقاط لا بأسعار عقود حقيقية؛ "
          "الدخول المؤجل قد يتداخل مع الجهة المعاكسة (القيد الشرعي) ولم يُفحص هنا."]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else OUT
    df = run()
    extra = [(dep, run(dep)) for dep in (5.0, 15.0)]
    txt = report(df, extra)
    open(out, "w", encoding="utf-8").write(txt)
    print(txt)
