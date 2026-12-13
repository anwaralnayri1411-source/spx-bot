#!/usr/bin/env python3
"""اختبار H-ORDERFLOW (مسجّل في CLAUDE.md 13/12/2026 قبل سحب البيانات): تباعد CVD عند قمة/قاع اليوم الجديد على ES.

المدخل: bars_5m.csv من research/orderflow_pull.py (شموع 5د: o,h,l,c,v,buy,sell لكل يوم جلسة).
الحدث: شمعة تبدأ بين 10:00 و14:55 بقمة يوم جديدة (h > كل ما قبلها اليوم)؛ تباعد هابط إن CVD عند إغلاقها < CVD عند شمعة القمة السابقة.
والعكس للقاع. حدث واحد على الأكثر لكل 30 دقيقة في كل جهة (قمم/قيعان).
النتيجة: عائد 30 دقيقة (6 شموع) من إغلاق شمعة الحدث في جهة الارتداد (−1 للقمة، +1 للقاع).
الفرضية: متوسط أحداث التباعد > 0 و> متوسط الأحداث بلا تباعد، بفاصل 95% بإعادة معاينة الأيام، بعد ≥60 حدث تباعد.
عتبة اقتصادية: ≥ 0.03%. وصفي: نسخة 60 دقيقة، القمم مقابل القيعان.
تشغيل: python research/orderflow_study.py [bars_5m.csv] [ملف النتائج]
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DEF_IN = "/opt/spxbot/data/research/orderflow/bars_5m.csv"
DEF_OUT = os.path.join(HERE, "orderflow_study_results.md")
MIN_EV, ECON, DRAWS = 60, 0.03, 10000


def events(df, hold=6):
    """قائمة الأحداث: (يوم، جهة، تباعد؟، عائد في جهة الارتداد %)."""
    out = []
    for day, g in df.groupby("day", sort=True):
        g = g.sort_values("t").reset_index(drop=True)
        hm = g["t"].dt.hour * 60 + g["t"].dt.minute
        h, l, c = g["h"].to_numpy(float), g["l"].to_numpy(float), g["c"].to_numpy(float)
        cvd = (g["buy"] - g["sell"]).cumsum().to_numpy(float)
        last = {"hi": -99, "lo": -99}
        for i in range(1, len(g)):
            if not (600 <= hm[i] <= 895) or i + hold >= len(g):
                continue
            for side in ("hi", "lo"):
                prev = h[:i] if side == "hi" else l[:i]
                new = h[i] > prev.max() if side == "hi" else l[i] < prev.min()
                if not new or i - last[side] < 6:
                    continue
                j = int(prev.argmax() if side == "hi" else prev.argmin())
                div = cvd[i] < cvd[j] if side == "hi" else cvd[i] > cvd[j]
                sgn = -1 if side == "hi" else 1
                out.append((day, side, bool(div), (c[i + hold] / c[i] - 1) * 100 * sgn))
                last[side] = i
    return pd.DataFrame(out, columns=["day", "side", "div", "r"])


def boot(ev, draws=DRAWS, seed=7):
    """فاصل 95% لمتوسط التباعد وللفرق (تباعد − بلا تباعد) بإعادة معاينة الأيام."""
    rng = np.random.default_rng(seed)
    days = ev["day"].unique()
    by = {d: g for d, g in ev.groupby("day")}
    m, dd = [], []
    for _ in range(draws):
        s = pd.concat([by[d] for d in rng.choice(days, len(days))])
        a, b = s.loc[s["div"], "r"], s.loc[~s["div"], "r"]
        if len(a) and len(b):
            m.append(a.mean())
            dd.append(a.mean() - b.mean())
    q = lambda x: (float(np.percentile(x, 2.5)), float(np.percentile(x, 97.5)))  # noqa: E731
    return q(m), q(dd)


def row(name, ev):
    a, b = ev.loc[ev["div"], "r"], ev.loc[~ev["div"], "r"]
    return (f"| {name} | {len(a)} | {a.mean():+.3f}% | {(a > 0).mean() * 100:.0f}% | {len(b)} | {b.mean():+.3f}% | "
            f"{a.mean() - b.mean():+.3f}% |")


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else DEF_IN
    dst = sys.argv[2] if len(sys.argv) > 2 else DEF_OUT
    df = pd.read_csv(src)
    df["t"] = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York")
    chk = (df["buy"] - df["sell"]).corr(df["c"] - df["o"])
    ev = events(df)
    ev60 = events(df, hold=12)
    (m_lo, m_hi), (d_lo, d_hi) = boot(ev)
    nd = int(ev["div"].sum())
    mean = ev.loc[ev["div"], "r"].mean()
    ok = nd >= MIN_EV and m_lo > 0 and d_lo > 0
    hdr = "| المجموعة | تباعد: عدد | متوسط | رابحة | بلا تباعد: عدد | متوسط | الفرق |\n|---|---|---|---|---|---|---|"
    L = ["# الأوردر فلو على ES: تباعد CVD عند قمة/قاع اليوم (H-ORDERFLOW، نتائج آلية)", "",
         f"- البيانات: {df['day'].nunique()} يوم جلسة ({df['day'].min()} → {df['day'].max()})، صفقات ES من Databento بجهة المنفّذ.",
         f"- فحص سلامة: ارتباط الدلتا بحركة الشمعة = {chk:+.2f}.",
         "- الحدث: قمة/قاع يوم جديد بين 10:00 و15:00؛ التباعد = CVD لا يؤكد. النتيجة: عائد ES في جهة الارتداد.", "",
         "## الأساس: 30 دقيقة", "", hdr, row("الكل", ev), row("القمم (توقع هبوط)", ev[ev["side"] == "hi"]),
         row("القيعان (توقع صعود)", ev[ev["side"] == "lo"]), "",
         f"- فاصل 95% لمتوسط التباعد: [{m_lo:+.3f}%، {m_hi:+.3f}%]؛ وللفرق عن بلا تباعد: [{d_lo:+.3f}%، {d_hi:+.3f}%] (إعادة معاينة الأيام).", "",
         "## وصفي: 60 دقيقة (بلا حكم)", "", hdr, row("الكل", ev60), ""]
    if nd < MIN_EV:
        v = f"⚖️ **لا حكم:** {nd} حدث تباعد فقط (المطلوب {MIN_EV})."
    elif ok and mean >= ECON:
        v = f"✅ **تحققت H-ORDERFLOW** وفوق العتبة الاقتصادية ({mean:+.3f}% ≥ {ECON}%)."
    elif ok:
        v = f"🟡 **ميزة إحصائية بلا قيمة تداول:** تحققت إحصائياً لكن المتوسط {mean:+.3f}% < {ECON}%."
    else:
        v = "❌ **لم تتحقق H-ORDERFLOW:** الفاصل لا يستثني الصفر (للمتوسط أو للفرق)."
    L += ["## الحكم", "", v, "",
          "- تحفظات مسجّلة: 150 يوماً عينة متوسطة؛ ES ليس SPX تماماً؛ لا تعديل للتعريفات بعد رؤية النتيجة."]
    open(dst, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
