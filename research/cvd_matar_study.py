#!/usr/bin/env python3
"""اختبار H-CVDMATAR (مسجّل في CLAUDE.md 13/12/2026 قبل التشغيل): تباعد CVD مع اتجاه الساعة عند قاع/قمة تصحيح قرب دعم/مقاومة.

المدخل: ملفات bars_5m.csv (مفصولة بفاصلة) من research/orderflow_pull.py.
الاتجاه: آخر شمعة ساعة مكتملة فوق/تحت SMA50 ساعة. إطار الدخول 5د/15د/30د: قاع حقيقي (2 قبل و2 بعد) أدنى من السابق،
قرب (0.1%) قاع أحد الأيام العشرة السابقة، وCVD عند إغلاقه > CVD عند القاع السابق = تباعد. الضابطة: بلا تباعد.
الصفقة: دخول بإغلاق i+2، وقف خلف القاع بتيك، هدف 2R، وإلا إغلاق الجلسة. النتيجة بـR.
تشغيل: python research/cvd_matar_study.py a.csv,b.csv [ملف النتائج]
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DEF_OUT = os.path.join(HERE, "cvd_matar_study_results.md")
TICK, NEAR, LOOK, RR, MIN_N, ECON, SPLIT = 0.25, 0.001, 10, 2.0, 30, 0.10, "2026-05-18"
TFS = (5, 15, 30)
ALPHA = 1 - 0.05 / 3                         # 98.33%


def load(paths):
    df = pd.concat([pd.read_csv(p) for p in paths.split(",")], ignore_index=True)
    df["t"] = pd.to_datetime(df["t"], utc=True, format="ISO8601").dt.tz_convert("America/New_York")   # صيغ مختلطة (تاريخ + تسجيل حي)
    df = df.drop_duplicates("t").sort_values("t").reset_index(drop=True)
    df["d"] = (df["buy"].astype("int64") - df["sell"].astype("int64")).astype(float)
    return df


def resample(df, m):
    """شموع m دقيقة داخل كل جلسة بدءاً من 09:30. CVD متصل: مجموع الدلتا حتى إغلاق الشمعة."""
    if m == 5:
        out = df[["t", "day", "o", "h", "l", "c", "d"]].copy()
    else:
        x = df.copy()
        mins = (x["t"].dt.hour * 60 + x["t"].dt.minute - 570) // m * m + 570
        x["k"] = x["day"] + " " + mins.astype(str)
        g = x.groupby("k", sort=False)
        out = pd.DataFrame({"t": g["t"].first(), "day": g["day"].first(), "o": g["o"].first(), "h": g["h"].max(),
                            "l": g["l"].min(), "c": g["c"].last(), "d": g["d"].sum()}).reset_index(drop=True)
    out["end"] = out["t"] + pd.Timedelta(minutes=m)
    out["cvd"] = out["d"].cumsum()
    return out.sort_values("t").reset_index(drop=True)


def trend_at(h1, when):
    """+1/−1/0 من آخر شمعة ساعة مكتملة (end ≤ when)."""
    k = h1["end"].searchsorted(when, side="right") - 1
    if k < 0 or np.isnan(h1["sma"].iat[k]):
        return 0
    return 1 if h1["c"].iat[k] > h1["sma"].iat[k] else -1


def simulate(b5, entry_t, entry, stop, up):
    """مسار 5د بعد الدخول حتى إغلاق الجلسة. يرجع R."""
    r = abs(entry - stop)
    tgt = entry + RR * r if up else entry - RR * r
    day = entry_t.tz_convert("America/New_York").strftime("%Y-%m-%d")
    seg = b5[(b5["t"] >= entry_t) & (b5["day"] == day)]
    for _, x in seg.iterrows():
        if (up and x["l"] <= stop) or (not up and x["h"] >= stop):
            return -1.0
        if (up and x["h"] >= tgt) or (not up and x["l"] <= tgt):
            return RR
    if seg.empty:
        return 0.0
    last = seg["c"].iat[-1]
    return ((last - entry) if up else (entry - last)) / r


def events(b5, tf, h1, daily):
    b = resample(b5, tf)
    days = sorted(daily.index)
    di = {d: i for i, d in enumerate(days)}
    L, H, C, CV = b["l"].to_numpy(), b["h"].to_numpy(), b["c"].to_numpy(), b["cvd"].to_numpy()
    out = []
    prev = {"lo": None, "hi": None}
    for i in range(2, len(b) - 2):
        for side in ("lo", "hi"):
            if side == "lo":
                piv = L[i] < min(L[i - 2], L[i - 1], L[i + 1], L[i + 2])
            else:
                piv = H[i] > max(H[i - 2], H[i - 1], H[i + 1], H[i + 2])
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
            if k < LOOK:
                continue
            ref = daily.iloc[k - LOOK:k]
            up = side == "lo"
            if up:
                if not (L[i] < L[p]) or not np.any(np.abs(L[i] / ref["l"].to_numpy() - 1) <= NEAR):
                    continue
                div = CV[i] > CV[p]
                stop = L[i] - TICK
            else:
                if not (H[i] > H[p]) or not np.any(np.abs(H[i] / ref["h"].to_numpy() - 1) <= NEAR):
                    continue
                div = CV[i] < CV[p]
                stop = H[i] + TICK
            tr = trend_at(h1, b["end"].iat[conf])
            if tr != (1 if up else -1):
                continue
            entry = C[conf]
            if (up and entry <= stop) or (not up and entry >= stop):
                continue
            r = simulate(b5, b["end"].iat[conf], entry, stop, up)
            out.append((day, side, bool(div), r))
    return pd.DataFrame(out, columns=["day", "side", "div", "r"])


def boot(ev, draws=10000, seed=7):
    rng = np.random.default_rng(seed)
    days = ev["day"].unique()
    by = {d: g for d, g in ev.groupby("day")}
    m, dd = [], []
    for _ in range(draws):
        s = pd.concat([by[d] for d in rng.choice(days, len(days))])
        a, c = s.loc[s["div"], "r"], s.loc[~s["div"], "r"]
        if len(a) and len(c):
            m.append(a.mean())
            dd.append(a.mean() - c.mean())
    lo, hi = (1 - ALPHA) / 2 * 100, (1 + ALPHA) / 2 * 100
    return (np.percentile(m, lo), np.percentile(m, hi)), (np.percentile(dd, lo), np.percentile(dd, hi))


def main():
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else DEF_OUT
    b5 = load(src)
    h1 = resample(b5, 60)
    h1["sma"] = h1["c"].rolling(50).mean()
    daily = b5.groupby("day").agg(h=("h", "max"), l=("l", "min"))
    L = ["# تباعد الدلتا على طريقة مطر (H-CVDMATAR، نتائج آلية)", "",
         f"- البيانات: {b5['day'].nunique()} يوماً ({b5['day'].min()} → {b5['day'].max()})، صفقات ES بجهة المنفّذ (Databento).",
         "- اتجاه الساعة (SMA50) + قاع/قمة تصحيح قرب مستوى الأيام العشرة + تباعد CVD؛ وقف بتيك خلف الطرف وهدف 2R. النتيجة بوحدات R.", "",
         "| الإطار | تباعد: صفقات | متوسط R | رابحة | الضابطة: صفقات | متوسط R | الفرق | قبل 18/5 | بعد 18/5 | فاصل 98.33% للمتوسط | للفرق | الحكم |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    verdicts = []
    for tf in TFS:
        ev = events(b5, tf, h1, daily)
        a, c = ev.loc[ev["div"], "r"], ev.loc[~ev["div"], "r"]
        if len(a) < 2 or len(c) < 2:
            L.append(f"| {tf}د | {len(a)} | - | - | {len(c)} | - | - | - | - | - | - | ⚖️ لا عينة |")
            verdicts.append((tf, "none"))
            continue
        (m_lo, m_hi), (d_lo, d_hi) = boot(ev)
        e1 = ev[(ev["div"]) & (ev["day"] < SPLIT)]["r"].mean()
        e2 = ev[(ev["div"]) & (ev["day"] >= SPLIT)]["r"].mean()
        if len(a) < MIN_N:
            v = f"⚖️ لا حكم ({len(a)}<{MIN_N})"
        elif m_lo > 0 and d_lo > 0 and e1 > 0 and e2 > 0 and a.mean() >= ECON:
            v = "✅ تحققت"
        elif m_lo > 0 and d_lo > 0 and e1 > 0 and e2 > 0:
            v = "🟡 إحصائية بلا قيمة"
        else:
            v = "❌ لم تتحقق"
        verdicts.append((tf, v))
        L.append(f"| {tf}د | {len(a)} | {a.mean():+.2f} | {(a > 0).mean() * 100:.0f}% | {len(c)} | {c.mean():+.2f} | "
                 f"{a.mean() - c.mean():+.2f} | {e1:+.2f} | {e2:+.2f} | [{m_lo:+.2f}، {m_hi:+.2f}] | [{d_lo:+.2f}، {d_hi:+.2f}] | {v} |")
        for side, nm in (("lo", "شراء عند القاع"), ("hi", "بيع عند القمة")):
            s = ev[ev["side"] == side]
            sa, sc = s.loc[s["div"], "r"], s.loc[~s["div"], "r"]
            L.append(f"| ↳ {nm} | {len(sa)} | {sa.mean() if len(sa) else float('nan'):+.2f} | "
                     f"{(sa > 0).mean() * 100 if len(sa) else 0:.0f}% | {len(sc)} | {sc.mean() if len(sc) else float('nan'):+.2f} | | | | | | |")
    L += ["", "## الحكم", ""]
    L += [f"- {tf}د: {v}" for tf, v in verdicts]
    L += ["", "- معيار مسجّل: ≥30 صفقة، فاصل 98.33% للمتوسط وللفرق فوق الصفر، موجب في الفترتين، ومتوسط ≥0.10R.",
          "- تحفظات: ES ليس SPX؛ لا تكلفة عقد محسوبة (R على ES)؛ لا تعديل بعد رؤية النتيجة."]
    open(dst, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
