#!/usr/bin/env python3
"""اختبار H-STACK و H-UNFINISHED (مسجّلان في CLAUDE.md 13/12/2026 قبل الكود والتشغيل).

فوتبرنت 5د من صفقات ES الخام (Databento، side=B شراء عدواني، side=A بيع عدواني) بخانات التيك.
H-STACK: 3 اختلالات قطرية متتالية (≥3× والحد الأدنى للمقام 10) مع اتجاه الساعة ⇒ دخول بالإغلاق، وقف خلف التراكم، هدف 2R.
H-UNFINISHED: قمة/قاع الجلسة بتداول الطرفين عند السعر الأقصى ⇒ هل تعود جلسة الغد إليه أكثر من المكتمل؟
تشغيل: python research/footprint_study.py rawdir1,rawdir2 bars1.csv,bars2.csv [ملف النتائج]
"""
import glob
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cvd_matar_study as cm  # noqa: E402

DEF_OUT = os.path.join(HERE, "footprint_results.md")
TICK, RATIO, FLOOR, STACK, MIN_N, SPLIT = 0.25, 3.0, 10, 3, 50, "2026-05-18"
ALPHA = 1 - 0.05 / 3


def runs(mask):
    """قائمة (بداية، نهاية) لكل تتابع True طوله ≥ STACK."""
    out, s = [], None
    for i, m in enumerate(list(mask) + [False]):
        if m and s is None:
            s = i
        elif not m and s is not None:
            if i - s >= STACK:
                out.append((s, i - 1))
            s = None
    return out


def day_footprint(path, tf=5):
    """(إشارات الشمعات، ملخص اليوم). الإشارة: (بداية الشمعة، +1/−1، سعر الوقف قبل التيك)."""
    import databento as db
    df = db.DBNStore.from_file(path).to_df().reset_index()
    df = df[df["side"].isin(["A", "B"])]
    if df.empty:
        return [], None
    t = pd.to_datetime(df["ts_event"], utc=True).dt.tz_convert("America/New_York")
    k = np.rint(df["price"].to_numpy() / TICK).astype(np.int64)
    sz = df["size"].astype("int64").to_numpy()
    buy = np.where(df["side"].to_numpy() == "B", sz, 0)
    sell = np.where(df["side"].to_numpy() == "A", sz, 0)
    x = pd.DataFrame({"k": k, "buy": buy, "sell": sell})
    x["bar"] = t.dt.floor(f"{tf}min").reset_index(drop=True)
    sig = []
    for bar, g in x.groupby("bar", sort=True):
        f = g.groupby("k")[["buy", "sell"]].sum()
        k0, k1 = f.index.min(), f.index.max()
        f = f.reindex(range(k0, k1 + 1), fill_value=0)
        b, s = f["buy"].to_numpy(), f["sell"].to_numpy()
        # اختلال شراء عند p: شراء[p] مقابل بيع[p−1]؛ اختلال بيع عند p: بيع[p] مقابل شراء[p+1]
        s_below = np.concatenate([[0], s[:-1]])
        b_above = np.concatenate([b[1:], [0]])
        bi = (b >= RATIO * np.maximum(s_below, FLOOR))
        si = (s >= RATIO * np.maximum(b_above, FLOOR))
        rb, rs = runs(bi), runs(si)
        if rb and not rs:
            sig.append((bar, 1, (k0 + min(a for a, _ in rb)) * TICK))
        elif rs and not rb:
            sig.append((bar, -1, (k0 + max(e for _, e in rs)) * TICK))
    f = x.groupby("k")[["buy", "sell"]].sum()
    kh, kl = f.index.max(), f.index.min()
    summ = {"hi": kh * TICK, "lo": kl * TICK,
            "hi_unf": bool(f.at[kh, "buy"] > 0 and f.at[kh, "sell"] > 0),
            "lo_unf": bool(f.at[kl, "buy"] > 0 and f.at[kl, "sell"] > 0)}
    return sig, summ


def stack_trades(b5, h1, sigs, use_trend):
    rows, busy_until = [], None
    for day, bar, d, lvl in sigs:
        end = bar + pd.Timedelta(minutes=5)
        m = end.hour * 60 + end.minute
        if m < 585 or m > 900:                   # إغلاق الشمعة بين 09:45 و15:00
            continue
        if busy_until is not None and end < busy_until:
            continue
        up = d == 1
        if use_trend and cm.trend_at(h1, end) != d:
            continue
        row = b5[b5["t"] == bar]
        if row.empty:
            continue
        entry = float(row["c"].iat[0])
        stop = lvl - TICK if up else lvl + TICK
        if (up and entry <= stop) or (not up and entry >= stop):
            continue
        risk = abs(entry - stop)
        r = cm.simulate(b5, end, entry, stop, up) - TICK / risk
        rows.append((day, d, risk, r))
        busy_until = exit_time(b5, end, entry, stop, up)
    return pd.DataFrame(rows, columns=["day", "dir", "risk", "r"])


def exit_time(b5, entry_t, entry, stop, up):
    r = abs(entry - stop)
    tgt = entry + cm.RR * r if up else entry - cm.RR * r
    day = entry_t.strftime("%Y-%m-%d")
    seg = b5[(b5["t"] >= entry_t) & (b5["day"] == day)]
    for _, x in seg.iterrows():
        if (up and (x["l"] <= stop or x["h"] >= tgt)) or (not up and (x["h"] >= stop or x["l"] <= tgt)):
            return x["t"] + pd.Timedelta(minutes=5)
    return pd.Timestamp(f"{day} 16:00", tz="America/New_York")


def boot_days(ev, col, draws=10000, seed=7):
    rng = np.random.default_rng(seed)
    days = ev["day"].unique()
    by = {d: g[col].to_numpy() for d, g in ev.groupby("day")}
    m = [np.concatenate([by[d] for d in rng.choice(days, len(days))]).mean() for _ in range(draws)]
    return np.percentile(m, (1 - ALPHA) / 2 * 100), np.percentile(m, (1 + ALPHA) / 2 * 100)


def boot_diff(u, f, draws=10000, seed=7):
    rng = np.random.default_rng(seed)
    u, f = np.asarray(u, float), np.asarray(f, float)
    d = [u[rng.integers(0, len(u), len(u))].mean() - f[rng.integers(0, len(f), len(f))].mean() for _ in range(draws)]
    return np.percentile(d, (1 - ALPHA) / 2 * 100), np.percentile(d, (1 + ALPHA) / 2 * 100)


def main():
    a = sys.argv[1:]
    raws, bars = a[0].split(","), a[1]
    out = a[2] if len(a) > 2 else DEF_OUT
    b5 = cm.load(bars)
    h1 = cm.resample(b5, 60)
    h1["sma"] = h1["c"].rolling(50).mean()
    files = sorted(p for r in raws for p in glob.glob(os.path.join(r, "*.dbn.zst")))
    sigs, summ = [], {}
    for i, p in enumerate(files, 1):
        day = os.path.basename(p)[:10]
        s, sm = day_footprint(p)
        sigs += [(day, bar, d, lvl) for bar, d, lvl in s]
        if sm:
            summ[day] = sm
        if i % 25 == 0:
            print(f"{i}/{len(files)}", flush=True)
    sigs.sort(key=lambda z: z[1])
    ev = stack_trades(b5, h1, sigs, True)
    allv = stack_trades(b5, h1, sigs, False)
    L = [f"# H-STACK و H-UNFINISHED — فوتبرنت ES ({len(summ)} يوماً، {min(summ)} → {max(summ)})", "",
         f"- إشارات تراكم (شمعات 5د بتراكم من جهة واحدة): {len(sigs)}", ""]
    if len(ev) >= 2:
        lo, hi = boot_days(ev, "r")
        e1, e2 = ev[ev["day"] < SPLIT]["r"].mean(), ev[ev["day"] >= SPLIT]["r"].mean()
        ok = len(ev) >= MIN_N and lo > 0 and e1 > 0 and e2 > 0
        L += [f"## H-STACK: {'✅' if ok else '❌'}",
              f"- مع اتجاه الساعة: {len(ev)} صفقة، {ev['r'].mean():+.3f}R، فاصل 98.33% [{lo:+.3f}، {hi:+.3f}]، رابحة {(ev['r'] > 0).mean():.0%}",
              f"- الفترة الأولى (قبل 18/5): {e1:+.3f}R ({(ev['day'] < SPLIT).sum()}) | الثانية: {e2:+.3f}R ({(ev['day'] >= SPLIT).sum()})",
              f"- شراء {ev[ev['dir'] == 1]['r'].mean():+.3f}R ({(ev['dir'] == 1).sum()}) | بيع {ev[ev['dir'] == -1]['r'].mean():+.3f}R ({(ev['dir'] == -1).sum()})",
              f"- وسيط المخاطرة: {ev['risk'].median():.2f} نقطة ES",
              f"- وصفي، كل التراكمات بلا اتجاه: {len(allv)} صفقة، {allv['r'].mean():+.3f}R، رابحة {(allv['r'] > 0).mean():.0%}", ""]
    days = sorted(summ)
    rows = []
    for d0, d1 in zip(days, days[1:]):
        s0, s1 = summ[d0], summ[d1]
        rows.append((d0, "hi", s0["hi_unf"], s1["hi"] >= s0["hi"]))
        rows.append((d0, "lo", s0["lo_unf"], s1["lo"] <= s0["lo"]))
    u = pd.DataFrame(rows, columns=["day", "side", "unf", "back"])
    uu, ff = u[u["unf"]]["back"], u[~u["unf"]]["back"]
    L.append("## H-UNFINISHED")
    if len(uu) >= 30 and len(ff) >= 30:
        lo, hi = boot_diff(uu, ff)
        L.append(f"- الحكم: {'✅' if lo > 0 else '❌'} — الفرق {uu.mean() - ff.mean():+.1%}، فاصل 98.33% [{lo:+.1%}، {hi:+.1%}]")
    else:
        L.append(f"- الحكم: ⚖️ عينة غير كافية (غير مكتمل {len(uu)}، مكتمل {len(ff)}؛ الحد 30 لكل مجموعة)")
    L += [f"- غير مكتمل: {len(uu)} طرفاً، عادت جلسة الغد إليه {uu.mean():.0%}",
          f"- مكتمل: {len(ff)} طرفاً، عادت إليه {ff.mean() if len(ff) else float('nan'):.0%}"]
    for sd, nm in (("hi", "القمم"), ("lo", "القيعان")):
        g = u[u["side"] == sd]
        L.append(f"  - {nm}: غير مكتمل {g[g['unf']]['back'].mean():.0%} ({g['unf'].sum()}) | مكتمل "
                 f"{g[~g['unf']]['back'].mean() if (~g['unf']).any() else float('nan'):.0%} ({(~g['unf']).sum()})")
    L += ["", "- تحفظات: ES لا SPX؛ R على ES بتكلفة تيك واحد؛ لا تعديل بعد رؤية النتيجة."]
    txt = "\n".join(L) + "\n"
    open(out, "w", encoding="utf-8").write(txt)
    print(txt)


if __name__ == "__main__":
    main()
