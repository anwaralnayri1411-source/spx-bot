#!/usr/bin/env python3
"""H-TOOLMAP (مسجّلة في CLAUDE.md 14/12/2026 قبل الكود): خريطة الأداة — أين تعمل وأين لا.

الأدوات: منطقة القيمة (قبول/رفض، فريمات 5/15/30/60) على 153 ملفاً في DATA/bars_5m،
والاختلالات المتراكمة (5/15/30) والمزاد غير المكتمل على صفقات ES الخام.
القياس بلا وقف ولا هدف: صحة الاتجاه بعد 30د/60د/الإغلاق، وأقصى ربح > أقصى خسارة.
تشغيل:
  python research/tool_map.py va  [bars_dir] [out.csv]
  python research/tool_map.py es  rawdir1,rawdir2 bars1.csv,bars2.csv [out.csv]
  python research/tool_map.py report va.csv es.csv es_unf.csv [results.md]
"""
import glob
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from valuearea_study import value_area  # noqa: E402

DATA = "/opt/spxbot/data"
END_DATE = "2026-12-11"
FOMC = set(("2019-01-30 2019-03-20 2019-05-01 2019-06-19 2019-07-31 2019-09-18 2019-10-30 2019-12-11 "
            "2020-01-29 2020-04-29 2020-06-10 2020-07-29 2020-09-16 2020-11-05 2020-12-16 "
            "2021-01-27 2021-03-17 2021-04-28 2021-06-16 2021-07-28 2021-09-22 2021-11-03 2021-12-15 "
            "2022-01-26 2022-03-16 2022-05-04 2022-06-15 2022-07-27 2022-09-21 2022-11-02 2022-12-14 "
            "2023-02-01 2023-03-22 2023-05-03 2023-06-14 2023-07-26 2023-09-20 2023-11-01 2023-12-13 "
            "2024-01-31 2024-03-20 2024-05-01 2024-06-12 2024-07-31 2024-09-18 2024-11-07 2024-12-18 "
            "2025-01-29 2025-03-19 2025-05-07 2025-06-18 2025-07-30 2025-09-17 2025-10-29 2025-12-10 "
            "2026-01-28 2026-03-18 2026-04-29 2026-06-17 2026-07-29 2026-09-16 2026-10-28 2026-12-09").split())
# تواريخ نشر CPI من أرشيف BLS (bls.gov/bls/news-release/cpi.htm)؛ أكتوبر 2025 لم يُنشر (إغلاق حكومي).
CPI = set(("2019-01-11 2019-02-13 2019-03-12 2019-04-10 2019-05-10 2019-06-12 2019-07-11 2019-08-13 2019-09-12 "
           "2019-10-10 2019-11-13 2019-12-11 2020-01-14 2020-02-13 2020-03-11 2020-04-10 2020-05-12 2020-06-10 "
           "2020-07-14 2020-08-12 2020-09-11 2020-10-13 2020-11-12 2020-12-10 2021-01-13 2021-02-10 2021-03-10 "
           "2021-04-13 2021-05-12 2021-06-10 2021-07-13 2021-08-11 2021-09-14 2021-10-13 2021-11-10 2021-12-10 "
           "2022-01-12 2022-02-10 2022-03-10 2022-04-12 2022-05-11 2022-06-10 2022-07-13 2022-08-10 2022-09-13 "
           "2022-10-13 2022-11-10 2022-12-13 2023-01-12 2023-02-14 2023-03-14 2023-04-12 2023-05-10 2023-06-13 "
           "2023-07-12 2023-08-10 2023-09-13 2023-10-12 2023-11-14 2023-12-12 2024-01-11 2024-02-13 2024-03-12 "
           "2024-04-10 2024-05-15 2024-06-12 2024-07-11 2024-08-14 2024-09-11 2024-10-10 2024-11-13 2024-12-11 "
           "2025-01-15 2025-02-12 2025-03-12 2025-04-10 2025-05-13 2025-06-11 2025-07-15 2025-08-12 2025-09-11 "
           "2025-10-24 2025-12-18 2026-01-13 2026-02-13 2026-03-11 2026-04-10 2026-05-12 2026-06-10 2026-07-14 "
           "2026-08-12 2026-09-11 2026-10-14 2026-11-10 2026-12-10").split())
INDEX = {"SPY", "QQQ", "IWM", "DIA"}
FUNDS = {"XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY", "SMH", "GLD", "TLT", "IEF",
         "SHY", "USO", "IBIT"}
LAST_SIG = 65            # آخر شمعة 5د تنتهي 15:00
FIRST_SIG = 0            # أول شمعة 5د تنتهي 09:35
PERIOD_SPLIT = {"stock": "2024-01-01", "es": "2026-05-18"}
COLS = ["tool", "tf", "sym", "group", "day", "dir", "typ", "gap", "event", "h30", "h60", "hclose", "mfe"]


def group_of(sym):
    return "مؤشرات" if sym in INDEX else ("صناديق" if sym in FUNDS else ("ES" if sym == "ES" else "أسهم"))


def event_of(day):
    return "فيدرالي" if day in FOMC else ("CPI" if day in CPI else "عادي")


def labels(day, a, prev_close):
    o, c, h, l = a[0, 0], a[-1, 3], a[:, 1].max(), a[:, 2].min()
    typ = "اتجاه" if h > l and abs(c - o) >= 0.5 * (h - l) else "تذبذب"
    gap = "فجوة" if prev_close and abs(o / prev_close - 1) >= 0.005 else "بلا فجوة"
    return typ, gap, event_of(day)


def outcomes(a, e, d):
    """من إغلاق الشمعة 5د رقم e باتجاه d: (صح30، صح60، صح الإغلاق، ربح>خسارة). None = تعادل/خارج اليوم."""
    c0 = a[e, 3]

    def ok(j):
        if j >= len(a):
            return None
        r = (a[j, 3] - c0) * d
        return None if r == 0 else bool(r > 0)
    rest = a[e + 1:]
    if len(rest):
        up, dn = rest[:, 1].max() - c0, c0 - rest[:, 2].min()
        mfe, mae = (up, dn) if d > 0 else (dn, up)
        m = None if mfe == mae else bool(mfe > mae)
    else:
        m = None
    return ok(e + 6), ok(e + 12), ok(len(a) - 1), m


def load_rth(path):
    df = pd.read_csv(path)
    t = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York")
    m = t.dt.hour * 60 + t.dt.minute
    keep = (m >= 570) & (m < 960)
    df, t = df[keep], t[keep]
    df = df.assign(day=t.dt.strftime("%Y-%m-%d").to_numpy(), k=((t.dt.hour * 60 + t.dt.minute - 570) // 5).to_numpy())
    df = df[df["day"] <= END_DATE]
    out = []
    for d, g in df.groupby("day", sort=True):
        if len(g) != 78 or not (g["k"].to_numpy() == np.arange(78)).all():
            continue
        out.append((d, g[["o", "h", "l", "c", "v"]].to_numpy(float)))
    return out


def va_signals(prev, a, tf):
    """إشارات قبول/رفض يوم واحد على فريم tf: [(الأداة، e، اتجاه)]."""
    val, vah, _ = value_area(prev)
    op = a[0, 0]
    if val <= op <= vah:
        return []
    above = op > vah
    step = tf // 5
    out, touched, inside_run, rejected = [], False, 0, False
    for s in range(0, 78, step):
        e = min(s + step, 78) - 1
        seg = a[s:e + 1]
        if (above and seg[:, 2].min() <= vah) or (not above and seg[:, 1].max() >= val):
            touched = True
        c = a[e, 3]
        if e > LAST_SIG:
            break
        if val <= c <= vah:
            inside_run += 1
            if inside_run == 2:
                out.append(("قبول منطقة القيمة", e, -1 if above else 1))
                break
        else:
            inside_run = 0
            if touched and not rejected and ((above and c > vah) or (not above and c < val)):
                out.append(("رفض منطقة القيمة", e, 1 if above else -1))
                rejected = True
    return out


def run_va(bars_dir, out_csv):
    rows = []
    files = sorted(glob.glob(os.path.join(bars_dir, "*.csv.gz")))
    for n, p in enumerate(files, 1):
        sym = os.path.basename(p).split(".")[0]
        days = load_rth(p)
        for (d0, prev), (d, a) in zip(days, days[1:]):
            typ, gap, ev = labels(d, a, prev[-1, 3])
            for tf in (5, 15, 30, 60):
                for tool, e, dr in va_signals(prev, a, tf):
                    rows.append((tool, tf, sym, group_of(sym), d, dr, typ, gap, ev, *outcomes(a, e, dr)))
        print(f"{n}/{len(files)} {sym} {len(rows)}", flush=True)
    pd.DataFrame(rows, columns=COLS).to_csv(out_csv, index=False)


def run_es(raws, bars, out_csv):
    import cvd_matar_study as cm
    import footprint_study as fs
    b5 = cm.load(bars)
    days = {d: g[["o", "h", "l", "c"]].to_numpy(float) for d, g in b5.groupby("day")}
    times = {d: list(g["t"]) for d, g in b5.groupby("day")}
    order = sorted(days)
    prev_close = {d1: days[d0][-1, 3] for d0, d1 in zip(order, order[1:])}
    rows, summ = [], {}
    files = sorted(p for r in raws.split(",") for p in glob.glob(os.path.join(r, "*.dbn.zst")))
    for n, p in enumerate(files, 1):
        day = os.path.basename(p)[:10]
        if day not in days or len(days[day]) != 78:
            continue
        a = np.column_stack([days[day], np.zeros(78)])
        typ, gap, ev = labels(day, a, prev_close.get(day))
        for tf in (5, 15, 30):
            sig, sm = fs.day_footprint(p, tf)
            for bar, d, _ in sig:
                end = bar + pd.Timedelta(minutes=tf)
                try:
                    e = times[day].index(end - pd.Timedelta(minutes=5))
                except ValueError:
                    continue
                if e < FIRST_SIG or e > LAST_SIG:
                    continue
                rows.append(("الاختلالات المتراكمة", tf, "ES", "ES", day, d, typ, gap, ev, *outcomes(a, e, d)))
            if tf == 5 and sm:
                summ[day] = dict(sm, typ=typ, gap=gap, event=ev)
        print(f"{n}/{len(files)} {day} {len(rows)}", flush=True)
    pd.DataFrame(rows, columns=COLS).to_csv(out_csv, index=False)
    u = []
    ds = sorted(summ)
    for d0, d1 in zip(ds, ds[1:]):
        s0, s1 = summ[d0], summ[d1]
        for side in ("hi", "lo"):
            back = s1["hi"] >= s0["hi"] if side == "hi" else s1["lo"] <= s0["lo"]
            u.append((d0, side, s0[side + "_unf"], back, s0["typ"], s0["gap"], s0["event"]))
    pd.DataFrame(u, columns=["day", "side", "unf", "back", "typ", "gap", "event"]).to_csv(
        out_csv.replace(".csv", "_unf.csv"), index=False)


# ---------------- الحكم ----------------
Z90 = 1.645


def ci(k, n):
    p = k / n
    w = Z90 * math.sqrt(p * (1 - p) / n) if n else 0
    return p, p - w, p + w


def verdict(x, split):
    """x: سلسلة h60 (True/False) مع day. يرجع (حكم، نص)."""
    x = x.dropna().astype(str)
    x = x[x.isin(["True", "False"])].eq("True")
    a, b = x[x.index < split], x[x.index >= split]
    if len(a) < 30 or len(b) < 30:
        return "قليلة", f"{len(a)}/{len(b)}"
    pa, la, ha = ci(a.sum(), len(a))
    pb, lb, hb = ci(b.sum(), len(b))
    txt = f"{pa:.0%} ({len(a)}) ← {pb:.0%} ({len(b)})"
    if la > 0.5 and lb > 0.5 and pa >= 0.53 and pb >= 0.53:
        return "تعمل", txt
    if ha < 0.5 and hb < 0.5 and pa <= 0.47 and pb <= 0.47:
        return "عكسية", txt
    return "لا فرق", txt


def report(va_csv, es_csv, unf_csv, out_md):
    va = pd.read_csv(va_csv)
    es = pd.read_csv(es_csv)
    allr = pd.concat([va, es], ignore_index=True)
    cells, res = [], []
    for (tool, tf, grp), g in allr.groupby(["tool", "tf", "group"]):
        split = PERIOD_SPLIT["es" if grp == "ES" else "stock"]
        for dim, vals in (("الكل", [None]), ("typ", g["typ"].unique()), ("gap", g["gap"].unique()),
                          ("event", g["event"].unique())):
            for v in vals:
                s = g if v is None else g[g[dim] == v]
                vd, txt = verdict(s.set_index("day")["h60"], split)
                h30 = s["h30"].astype(str).eq("True").sum() / max(s["h30"].notna().sum(), 1)
                hc = s["hclose"].astype(str).eq("True").sum() / max(s["hclose"].notna().sum(), 1)
                mf = s["mfe"].astype(str).eq("True").sum() / max(s["mfe"].notna().sum(), 1)
                res.append((tool, tf, grp, "كل الأيام" if v is None else v, vd, txt, h30, hc, mf, len(s)))
    for (tool, tf, sym), g in va.groupby(["tool", "tf", "sym"]):
        vd, txt = verdict(g.set_index("day")["h60"], PERIOD_SPLIT["stock"])
        cells.append((tool, tf, sym, vd, txt))
    R = pd.DataFrame(res, columns=["tool", "tf", "grp", "cell", "v", "txt", "h30", "hc", "mfe", "n"])
    C = pd.DataFrame(cells, columns=["tool", "tf", "sym", "v", "txt"])
    ntot = len(R) + len(C) - (R["v"] == "قليلة").sum() - (C["v"] == "قليلة").sum()
    L = ["# H-TOOLMAP — خريطة الأداة (نتائج آلية)", "",
         "المقياس الأساسي: صحة الاتجاه بعد 60 دقيقة من إغلاق شمعة الإشارة، في فترتين (الأسهم: 2019–2023 ← 2024–2026؛ ES: قبل 18/5 ← بعده).",
         "«تعمل» = حد 90% الأدنى > 50% ونسبة ≥53% في الفترتين. «عكسية» = بالمقلوب.", "",
         f"- خانات بعينة كافية: {ntot}. المتوقع صدفةً ≈ {ntot * 0.05 * 0.05 * 2:.1f} «تعمل» ومثلها «عكسية» (لو لا أثر إطلاقاً).",
         f"- المجموعات: تعمل {(R['v'] == 'تعمل').sum()}، عكسية {(R['v'] == 'عكسية').sum()}، لا فرق {(R['v'] == 'لا فرق').sum()}، قليلة {(R['v'] == 'قليلة').sum()}.",
         f"- الأدوات المالية منفردة: تعمل {(C['v'] == 'تعمل').sum()}، عكسية {(C['v'] == 'عكسية').sum()}، لا فرق {(C['v'] == 'لا فرق').sum()}، قليلة {(C['v'] == 'قليلة').sum()}.", ""]
    for vd in ("تعمل", "عكسية"):
        sel = R[R["v"] == vd]
        L += [f"## خانات «{vd}» (مجموعات)", ""]
        if sel.empty:
            L.append("- لا شيء.")
        else:
            L += ["| الأداة | الفريم | المجموعة | الخانة | صحة 60د (فترة1 ← فترة2) | صحة 30د | صحة الإغلاق | ربح>خسارة |", "|---|---|---|---|---|---|---|---|"]
            for r in sel.itertuples():
                L.append(f"| {r.tool} | {r.tf}د | {r.grp} | {r.cell} | {r.txt} | {r.h30:.0%} | {r.hc:.0%} | {r.mfe:.0%} |")
        sel = C[C["v"] == vd]
        L += ["", f"### أدوات مالية منفردة «{vd}»: " + ("، ".join(f"{r.sym} ({r.tool} {r.tf}د: {r.txt})" for r in sel.itertuples()) or "لا شيء"), ""]
    L += ["## الجدول الكامل للمجموعات", "", "| الأداة | الفريم | المجموعة | الخانة | الحكم | صحة 60د | 30د | الإغلاق | ربح>خسارة | n |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in R.itertuples():
        L.append(f"| {r.tool} | {r.tf}د | {r.grp} | {r.cell} | {r.v} | {r.txt} | {r.h30:.0%} | {r.hc:.0%} | {r.mfe:.0%} | {r.n} |")
    u = pd.read_csv(unf_csv)
    u["back"] = u["back"].astype(str).eq("True")
    u["unf"] = u["unf"].astype(str).eq("True")
    L += ["", "## المزاد غير المكتمل (ES، عودة جلسة الغد)", "", "| الخانة | غير مكتمل | مكتمل | الفرق | حكم |", "|---|---|---|---|---|"]
    for dim, vals in (("الكل", [None]), ("typ", u["typ"].unique()), ("gap", u["gap"].unique()), ("event", u["event"].unique())):
        for v in vals:
            s = u if v is None else u[u[dim] == v]
            ok = True
            for part in (s[s["day"] < PERIOD_SPLIT["es"]], s[s["day"] >= PERIOD_SPLIT["es"]]):
                a, b = part[part["unf"]]["back"], part[~part["unf"]]["back"]
                if len(a) < 30 or len(b) < 30:
                    ok = None
                    break
                d = a.mean() - b.mean()
                se = math.sqrt(a.mean() * (1 - a.mean()) / len(a) + b.mean() * (1 - b.mean()) / len(b))
                ok = ok and (d - Z90 * se > 0)
            a, b = s[s["unf"]]["back"], s[~s["unf"]]["back"]
            vd = "قليلة" if ok is None else ("تعمل" if ok else "لا فرق")
            L.append(f"| {'كل الأيام' if v is None else v} | {a.mean():.0%} ({len(a)}) | {b.mean():.0%} ({len(b)}) | {a.mean() - b.mean():+.0%} | {vd} |")
    L += ["", "- تحفظات: «اتجاه/تذبذب» يُعرف بعد الإغلاق (وصفي)؛ صحة الاتجاه ليست ربحاً بعد التكلفة؛ الخانات كثيرة فالمفرد منها يُعامل بحذر."]
    open(out_md, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L[:40]))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "va":
        run_va(a[1] if len(a) > 1 else os.path.join(DATA, "bars_5m"), a[2] if len(a) > 2 else "toolmap_va.csv")
    elif a[0] == "es":
        run_es(a[1], a[2], a[3] if len(a) > 3 else "toolmap_es.csv")
    else:
        report(a[1], a[2], a[3], a[4] if len(a) > 4 else os.path.join(HERE, "tool_map_results.md"))
