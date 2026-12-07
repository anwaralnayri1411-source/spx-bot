"""H-ASIAEU (مسجّل مسبقاً 7/12/2026 في CLAUDE.md): هل تتوقع آسيا وأوروبا قبل الافتتاح اتجاه SPY في الجلسة؟
الإشارات بتعريف شاشات الليل (screens.py): sgn بعتبة 0.1%. النتيجة: SPY من الافتتاح للإغلاق ومن الافتتاح حتى 10:30.
التشغيل: python research/asia_europe.py [ملف_النتائج.md]"""
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yfinance as yf

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import trader_context as tc  # noqa: E402

NY = "America/New_York"
EPS, NEUTRAL_GAP = 0.001, 0.004
ASIA, EUROPE = ["^N225", "^HSI"], ["^GDAXI", "^FTSE", "^STOXX50E"]


def sgn(x):
    return 0 if x != x or abs(x) <= EPS else (1 if x > 0 else -1)


def spy_outcomes():
    rows = {}
    for day, a, pc in tc.load_hist():
        o = a[0, 0]
        rows[pd.Timestamp(day).date()] = {"gap": o / pc - 1, "day": np.sign(a[77, 3] / o - 1), "h1": np.sign(a[11, 3] / o - 1)}
    out = pd.DataFrame(rows).T
    # ما بعد نهاية الكتالوج: شموع 5د من ياهو (آخر 60 يوماً)
    b = yf.download("SPY", period="60d", interval="5m", progress=False, auto_adjust=False)
    b.columns = [c[0] for c in b.columns]
    b.index = b.index.tz_convert(NY)
    d1 = yf.download("SPY", period="90d", interval="1d", progress=False, auto_adjust=False)
    d1.columns = [c[0] for c in d1.columns]
    pcs = d1.Close.shift(1)
    for d, g in b.groupby(b.index.date):
        g = g.between_time("09:30", "15:55")
        if d in out.index or len(g) < 70 or pd.Timestamp(d) not in pcs.index:
            continue
        o = float(g.Open.iloc[0])
        out.loc[d] = {"gap": o / float(pcs.loc[pd.Timestamp(d)]) - 1, "day": np.sign(float(g.Close.iloc[-1]) / o - 1),
                      "h1": np.sign(float(g.Close[g.index.time <= datetime.strptime("10:25", "%H:%M").time()].iloc[-1]) / o - 1)}
    out.index = pd.to_datetime(out.index)
    return out.sort_index().astype(float)


def asia_signal():
    d = yf.download(ASIA, start="2018-12-01", interval="1d", progress=False, auto_adjust=False)["Close"]
    ch = pd.concat({t: d[t].dropna().pct_change() for t in ASIA}, axis=1, sort=True)
    ch.index = pd.to_datetime(ch.index).tz_localize(None).normalize()
    return ch.mean(axis=1, skipna=True).dropna().map(sgn)


def europe_signal():
    """تغير كل مؤشر من إغلاق آخر يوم تداول سابق حتى آخر شمعة ساعة تنتهي ≤ 09:00 نيويورك."""
    h = yf.download(EUROPE, period="730d", interval="1h", progress=False, auto_adjust=False)["Close"]
    h.index = h.index.tz_convert(NY)
    dl = yf.download(EUROPE, start="2023-01-01", interval="1d", progress=False, auto_adjust=False)["Close"]
    dl.index = pd.to_datetime(dl.index).tz_localize(None).normalize()
    res = {}
    for t in EUROPE:
        s, dc = h[t].dropna(), dl[t].dropna()
        early = s[(s.index + pd.Timedelta(hours=1)).time <= datetime.strptime("09:00", "%H:%M").time()]
        last = early.groupby(early.index.date).last()
        vals = {}
        for d, px in last.items():
            prev = dc[dc.index < pd.Timestamp(d)]
            if len(prev):
                vals[pd.Timestamp(d)] = px / float(prev.iloc[-1]) - 1
        res[t] = pd.Series(vals)
    return pd.concat(res, axis=1, sort=True).mean(axis=1, skipna=True).dropna().map(sgn)


def evaluate(sig, out, name):
    """جدول: لكل هدف (day/h1): n، الدقة، دقة الصعود، دقة الهبوط، النصفان، السنوات الموجبة، والفجوة المحايدة."""
    x = out.join(sig.rename("s"), how="inner")
    x = x[x.s != 0]
    L = [f"### {name}", f"- الأيام بإشارة: **{len(x)}** ({x.index.min():%Y-%m-%d} → {x.index.max():%Y-%m-%d})",
         f"- أساس المقارنة: نسبة الجلسات الصاعدة **{(x.day > 0).mean():.1%}**", "",
         "| الهدف | n | الدقة | دقة إشارة الصعود | دقة إشارة الهبوط | النصف الأول | النصف الثاني | سنوات ≥57% | فجوة محايدة (n، الدقة) |",
         "|---|---|---|---|---|---|---|---|---|"]
    verdict = {}
    for k, lab in (("day", "الافتتاح→الإغلاق"), ("h1", "الافتتاح→10:30")):
        y = x[x[k] != 0]
        hit = (y.s == y[k])
        up, dn = hit[y.s > 0].mean(), hit[y.s < 0].mean()
        half = len(y) // 2
        h1_, h2_ = hit.iloc[:half].mean(), hit.iloc[half:].mean()
        yrs = hit.groupby(y.index.year).mean()
        nz = y[y.gap.abs() <= NEUTRAL_GAP]
        nzh = (nz.s == nz[k]).mean()
        L.append(f"| {lab} | {len(y)} | {hit.mean():.1%} | {up:.1%} | {dn:.1%} | {h1_:.1%} | {h2_:.1%} | "
                 f"{(yrs >= 0.57).sum()}/{len(yrs)} | {len(nz)}، {nzh:.1%} |")
        verdict[k] = (len(y) >= 300 and hit.mean() >= 0.57 and up > 0.5 and dn > 0.5 and h1_ >= 0.57 and h2_ >= 0.57
                      and (yrs >= 0.57).sum() > len(yrs) / 2 and nzh >= 0.55)
    L.append("")
    L.append("- **الحكم بالمعيار المسجّل:** " + " · ".join(f"{'الجلسة' if k == 'day' else 'حتى 10:30'}: {'✅ نجح' if v else '❌ لم ينجح'}"
                                                         for k, v in verdict.items()))
    return L, verdict


def main(path=None):
    out = spy_outcomes()
    asia, eu = asia_signal(), europe_signal()
    agree = pd.concat([asia.rename("a"), eu.rename("e")], axis=1, join="inner")
    agree = agree.a.where(agree.a == agree.e, 0)
    L = ["# آسيا وأوروبا قبل الافتتاح (H-ASIAEU)", f"_شُغّل {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC_", "",
         "المعيار (مسجّل قبل الحساب): دقة ≥ 57% على ≥ 300 يوم، ودقة الصعود والهبوط كل منهما > 50%، والنصفان ≥ 57%، "
         "وأغلب السنوات ≥ 57%، وفي أيام الفجوة المحايدة (±0.4%) ≥ 55%.", ""]
    res = {}
    for sig, name in ((asia, "آسيا وحدها (2019–2026)"), (eu, "أوروبا وحدها حتى 09:00 نيويورك"),
                      (agree, "آسيا وأوروبا متفقتان")):
        part, v = evaluate(sig, out, name)
        L += part + [""]
        res[name] = v
    L += ["## ملاحظات منهجية",
          "- الإشارة بعتبة 0.1% كما في الشاشة؛ الأيام بلا إشارة (صفر) مستبعدة. الجلسة المستوية تماماً مستبعدة.",
          "- أوروبا من شموع ساعة ياهو (نحو سنتين)، فعينتها أقصر من آسيا.",
          "- قياس لاتجاه المؤشر فقط، وليس ربح عقود."]
    txt = "\n".join(L)
    print(txt)
    if path:
        open(path, "w", encoding="utf-8").write(txt + "\n")
    return res


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
