#!/usr/bin/env python3
"""H-DAYTYPE (مسجّلة مسبقاً في CLAUDE.md 1/12/2026): هل نعرف عند 10:15 أن اليوم يوم تذبذب؟ قراءة فقط.

شموع SPY 5د منذ 2019 (spy_5m.csv.gz)، ثلاث طبقات: قبل الافتتاح، أول 30 دقيقة، 10:00–10:15.
انحدار لوجستي (numpy): تدريب 2019–2023، اختبار 2024 وما بعدها. الهدف: كفاءة اليوم ≤0.30.
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/daytype_study.py
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import levels_study as ls  # noqa: E402
from fomc_study import FOMC  # noqa: E402

OUT = os.path.join(HERE, "daytype_results.md")
CHOP = 0.30
TRAIN_END = "2023-12-31"
PRE = ["gap", "open_inside", "nr7", "eff_prev", "mv5", "vix", "vix_chg", "fomc", "pre_fomc", "nfp", "mon", "fri"]
A30 = ["ib_w", "eff30", "vwap_x", "drive"]
B15 = ["broke", "agree", "eff1015", "ext"]
NAMES = {"gap": "حجم الفجوة", "open_inside": "الافتتاح داخل مدى الأمس", "nr7": "أمس أضيق يوم في 7", "eff_prev": "كفاءة الأمس",
         "mv5": "حركة آخر 5 أيام", "vix": "VIX", "vix_chg": "تغيّر VIX", "fomc": "يوم الفيدرالي", "pre_fomc": "أسبوع قبل الفيدرالي",
         "nfp": "يوم الوظائف", "mon": "الاثنين", "fri": "الجمعة", "ib_w": "عرض أول 30 دقيقة ÷ متوسط المدى",
         "eff30": "كفاءة أول 30 دقيقة", "vwap_x": "عبور VWAP في 30 دقيقة", "drive": "اندفاع الافتتاح",
         "broke": "كسر مدى الـ30 دقيقة حتى 10:15", "agree": "اتجاه الـ15 يطابق الـ30", "eff1015": "الكفاءة حتى 10:15",
         "ext": "امتداد الـ15 دقيقة ÷ مدى الـ30"}


def load_vix():
    import yfinance as yf
    v = yf.download("^VIX", period="10y", interval="1d", auto_adjust=False, progress=False)
    c = v["Close"].iloc[:, 0] if isinstance(v.columns, pd.MultiIndex) else v["Close"]
    c = c.dropna()
    c.index = pd.to_datetime(c.index).tz_localize(None).normalize()
    return c


def days_table(d):
    rows = []
    for day, g in d.groupby(d["t"].dt.date):
        g, half = ls.trim_half_day(g)
        if half or len(g) < 75:
            continue
        o, h, l, c, v = (g[k].to_numpy(float) for k in ("o", "h", "l", "c", "v"))
        if len(c) < 9:
            continue
        O, H, L, C = o[0], h.max(), l.min(), c[-1]
        tp = (h + l + c) / 3
        vw = np.cumsum(tp * v) / np.maximum(np.cumsum(v), 1)
        ibh, ibl = h[:6].max(), l[:6].min()
        ib = max(ibh - ibl, 1e-6)
        c30, c1015 = c[5], c[8]
        h15, l15 = h[6:9].max(), l[6:9].min()
        x = np.sign(c[:6] - vw[:6])
        rng1015 = max(h[:9].max() - l[:9].min(), 1e-6)
        rows.append({"day": pd.Timestamp(day), "O": O, "H": H, "L": L, "C": C, "eff": abs(C - O) / max(H - L, 1e-6),
                     "ib": ib, "eff30": abs(c30 - O) / ib, "vwap_x": int((x[1:] != x[:-1]).sum()),
                     "drive": abs(c30 - O) / ib, "broke": int(h15 > ibh or l15 < ibl),
                     "agree": int(np.sign(c1015 - c30) == np.sign(c30 - O)), "eff1015": abs(c1015 - O) / rng1015,
                     "ext": (max(h15 - ibh, 0) + max(ibl - l15, 0)) / ib})
    t = pd.DataFrame(rows).set_index("day").sort_index()
    t["drive"] = (t["drive"] >= 0.7).astype(int)   # أغلق الـ30 دقيقة قرب طرف المدى = اندفاع
    rng = t["H"] - t["L"]
    t["atr20"] = rng.shift(1).rolling(20).mean()
    t["ib_w"] = t["ib"] / t["atr20"]
    pc, ph, pl = t["C"].shift(1), t["H"].shift(1), t["L"].shift(1)
    t["gap"] = (t["O"] / pc - 1).abs() * 100
    t["open_inside"] = ((t["O"] >= pl) & (t["O"] <= ph)).astype(int)
    t["nr7"] = (rng.shift(1) <= rng.shift(1).rolling(7).min()).astype(int)
    t["eff_prev"] = t["eff"].shift(1)
    t["mv5"] = (pc / t["C"].shift(6) - 1).abs() * 100
    fomc = pd.to_datetime(FOMC)
    t["fomc"] = t.index.isin(fomc).astype(int)
    idx = list(t.index)
    pre = set()
    for f in fomc:
        if f in t.index:
            i = idx.index(f)
            pre.update(idx[max(0, i - 5):i])
    t["pre_fomc"] = t.index.isin(pre).astype(int)
    t["nfp"] = ((t.index.weekday == 4) & (t.index.day <= 7)).astype(int)
    t["mon"] = (t.index.weekday == 0).astype(int)
    t["fri"] = (t.index.weekday == 4).astype(int)
    return t


def fit(X, y, lam=1e-2, it=4000, lr=0.1):
    w, b = np.zeros(X.shape[1]), 0.0
    for _ in range(it):
        p = 1 / (1 + np.exp(-(X @ w + b)))
        g = p - y
        w -= lr * (X.T @ g / len(y) + lam * w)
        b -= lr * g.mean()
    return w, b


def auc(p, y):
    r = pd.Series(p).rank().to_numpy()
    n1, n0 = y.sum(), len(y) - y.sum()
    return (r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)


def main():
    d = ls.load(ls.DATA)
    t = days_table(d)
    vix = load_vix()
    t["vix"] = vix.shift(1).reindex(t.index, method="ffill")
    t["vix_chg"] = vix.diff().shift(1).reindex(t.index, method="ffill")
    t["y"] = (t["eff"] <= CHOP).astype(int)
    feats = PRE + A30 + B15
    t = t.dropna(subset=feats + ["y"])
    tr, te = t[t.index <= TRAIN_END], t[t.index > TRAIN_END]
    base = te["y"].mean()
    L = ["# دراسة نوع اليوم (H-DAYTYPE) — نتائج آلية", "",
         f"- أيام التدريب {len(tr)} ({tr.index[0].date()}…{tr.index[-1].date()})، أيام الاختبار {len(te)} "
         f"({te.index[0].date()}…{te.index[-1].date()}). نسبة أيام التذبذب (كفاءة ≤{CHOP}): تدريب {tr['y'].mean():.0%}، اختبار {base:.0%}.", "",
         "| النموذج | وقت القرار | AUC اختبار | التذبذب الفعلي في أعلى خُمس توقّعاً | ÷ النسبة العامة | التذبذب في أدنى خُمس |",
         "|---|---|---|---|---|---|"]
    res = {}
    for name, when, cols in (("قبل الافتتاح", "9:30", PRE), ("+ أول 30 دقيقة", "10:00", PRE + A30),
                             ("+ تأكيد 15 دقيقة", "10:15", PRE + A30 + B15)):
        mu, sd = tr[cols].mean(), tr[cols].std().replace(0, 1)
        w, b = fit(((tr[cols] - mu) / sd).to_numpy(), tr["y"].to_numpy())
        p = 1 / (1 + np.exp(-(((te[cols] - mu) / sd).to_numpy() @ w + b)))
        a = auc(p, te["y"].to_numpy())
        q80, q20 = np.quantile(p, 0.8), np.quantile(p, 0.2)
        top, bot = te["y"][p >= q80].mean(), te["y"][p <= q20].mean()
        res[name] = (cols, w, mu, sd, b, p, a, top)
        L.append(f"| {name} | {when} | {a:.3f} | {top:.0%} | {top / base:.2f}× | {bot:.0%} |")
    cols, w, mu, sd, b, p, a, top = res["+ تأكيد 15 دقيقة"]
    ok = a >= 0.65 and top >= 1.5 * base
    L += ["", "## أوزان نموذج 10:15 (موجب = يرجّح التذبذب، بعد التوحيد)", "", "| العامل | الوزن |", "|---|---|"]
    for c, x in sorted(zip(cols, w), key=lambda z: -abs(z[1])):
        L.append(f"| {NAMES[c]} | {x:+.2f} |")
    L += ["", "## الحكم المسجّل مسبقاً", "",
          f"AUC {a:.3f} (الحد 0.65)، أعلى خُمس {top:.0%} مقابل {1.5 * base:.0%} المطلوب → " + ("**نجح** ✅" if ok else "**لم ينجح** ❌")]
    nov = te[te.index >= "2026-11-01"]
    pn = p[-len(nov):] if len(nov) else []
    L += ["", "## نوفمبر 2026 (احتمال التذبذب عند 10:15 مقابل الحقيقة)", "", "| اليوم | الاحتمال | الكفاءة الفعلية | تذبذب؟ |", "|---|---|---|---|"]
    for (day, r), pp in zip(nov.iterrows(), pn):
        L.append(f"| {day.date()} | {pp:.0%} | {r['eff']:.2f} | {'نعم' if r['y'] else 'لا'} |")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
