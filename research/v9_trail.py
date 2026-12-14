"""H-V9TRAIL: الوقف المتحرك بدرجات لـV9 (s0)، بأسعار عقود SPXW الحقيقية بالدقيقة. الشروط في CLAUDE.md (14/12/2026).
الجزء 1: صفقات s0 الحقيقية من سجل المختبر. الجزء 2: إشارات محاكي V9 التقريبي على SPY 5د منذ 2/2024.
يعمل على الخادم، قراءة فقط. التشغيل: python research/v9_trail.py <مجلد الإخراج> [--part1]"""
import json
import math
import os
import pickle
import sys
from datetime import date, datetime, timedelta, time as dtime

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import openrev_study as orv  # noqa: E402
from v9_flip_replay import DATA, NY, fetch, occ  # noqa: E402

SLIP, END, MIN1 = 0.10, dtime(15, 55), timedelta(minutes=1)
H_START, SPLIT, H_END = date(2024, 2, 1), date(2025, 5, 1), date(2026, 12, 11)
CACHE = os.path.join(DATA, "v9_trail_cache")
RATIO = 10.03                                  # SPX ÷ SPY تقريباً: لاختيار شبكة السترايكات فقط
GRID = 150                                     # ± نقاط حول التقدير


# ---------------------------- الصيغ ----------------------------
def f_base(g, hi):
    return 0.4


def f_be30(g, hi):
    return 1.0 if g >= 0.3 else 0.4


def _steps(first):
    def f(g, hi):
        if g >= 0.5:
            return first + 0.25 * math.floor((g - 0.5) / 0.25 + 1e-9)
        return 1.0 if g >= 0.3 else 0.4
    return f


def f_c(g, hi):
    if g >= 0.5:
        return max(1.0, 0.7 * hi)
    return 1.0 if g >= 0.3 else 0.4


def f_d(g, hi):
    """د (تعديل 2): بلا خطوة +30%؛ من +50% ← 1.3E ثم +0.25E لكل +25%."""
    return 1.3 + 0.25 * math.floor((g - 0.5) / 0.25 + 1e-9) if g >= 0.5 else 0.4


RULES = {"base": f_base, "BE30": f_be30, "A": _steps(1.2), "B": _steps(1.3), "C": f_c, "D": f_d}
VARIANTS = [(n, t) for n in RULES for t in (True, False)]          # (الصيغة، مع هدف؟)
NAME = lambda n, t: f"{n}_{'T' if t else 'N'}"  # noqa: E731
PICK = [NAME(n, t) for n, t in VARIANTS if n != "base"]           # الثماني المرشحة


# طرق التسعير (تعديل 1): العرض المقدّر من شمعة الدقيقة
PRICES = {"c10": lambda r: r.c - 0.10, "c05": lambda r: r.c - 0.05, "c0": lambda r: r.c,
          "mid05": lambda r: (r.h + r.l) / 2 - 0.05, "med05": lambda r: float(np.median([r.o, r.h, r.l, r.c])) - 0.05}
MODEL = "c10"


def play(b, t0, E, rule, target, model=None):
    """(دولار لعقد واحد، السبب) من شموع الدقيقة بعد الدخول. العرض حسب طريقة التسعير. الوقف يُفحص ثم يُرفع."""
    fn, stop, g, hi, last, pf = RULES[rule], 0.4, 0.0, 1.0, None, PRICES[model or MODEL]
    for ts, r in b[b.index > t0].iterrows():
        bid = float(pf(r))
        last = bid
        if ts.time() >= END:
            return (bid - E) * 100, "وقت"
        if bid <= E * stop:
            return (bid - E) * 100, "وقف" if stop <= 0.4 else "وقف مرفوع"
        if target and bid >= 2 * E:
            return (bid - E) * 100, "هدف"
        g, hi = max(g, bid / E - 1), max(hi, bid / E)
        stop = max(stop, fn(g, hi))
    return ((last if last is not None else E - 2 * SLIP) - E) * 100, "نهاية البيانات"


def run_all(b, t0, E, model=None):
    out = {}
    for n, t in VARIANTS:
        out[NAME(n, t)], out[NAME(n, t) + "_why"] = play(b, t0, E, n, t, model)
    return out


# ---------------------------- الجزء 1 ----------------------------
def part1():
    st = json.load(open(os.path.join(DATA, "mgt_lab", "state.json"), encoding="utf-8"))
    s0 = next(v for v in st["strat"] if v["vid"] == "s0")
    T = sorted((e for e in s0["closed"] if e.get("sess", "rth") == "rth" and "usd" in e), key=lambda e: e["t"])
    rows, bars = [], []
    for day in sorted({e["tdate"] for e in T}):
        g, d = [e for e in T if e["tdate"] == day], date.fromisoformat(day)
        try:
            B = fetch({e["symbol"].replace(" ", "") for e in g}, d)
        except Exception as x:  # noqa: BLE001
            print(f"{day}: تعذر جلب العقود ({x}); {len(g)} صفقة متروكة")
            continue
        for e in g:
            b = B.get(e["symbol"].replace(" ", ""))
            if b is None or not len(b):
                continue
            t0 = datetime.fromisoformat(e["t"]).astimezone(NY)
            r = {"day": d, "t": e["t"][11:16], "side": e["side"], "E": e["entry"], "rec": e["usd"]}
            for m in PRICES:
                r["fid_" + m] = play(b, t0, e["entry"], "base", True, m)[0]
            rows.append(r)
            bars.append((b, t0, e["entry"]))
    D = pd.DataFrame(rows)
    gaps = {m: float((D["fid_" + m] - D.rec).abs().sum()) for m in PRICES}
    best = min(gaps, key=gaps.get)
    for m, tag in ((best, ""), ("c10", "_c10")):
        R = [run_all(*x, m) for x in bars]
        for k in R[0]:
            D[k + tag] = [x[k] for x in R]
    return D, gaps, best


# ---------------------------- الجزء 2 ----------------------------
def entries(g):
    """دخولات محاكي V9 التقريبي ليوم: [(وقت إغلاق شمعة الإشارة، الجهة)]. نسخة من openrev_study.simulate تسجّل الدخول."""
    open_, out, ent = [], [], {1: [], -1: []}
    C, H, L = g["c"].values, g["h"].values, g["l"].values
    for i in range(len(g)):
        t = g.index[i].time()
        still = []
        for e in open_:
            if e["i"] < i:
                fav = (H[i] if e["d"] > 0 else L[i]) / e["px"] - 1
                adv = (L[i] if e["d"] > 0 else H[i]) / e["px"] - 1
                if e["d"] * adv <= -orv.SL or e["d"] * fav >= orv.TP:
                    continue
            still.append(e)
        open_ = still
        if t >= orv.CLOSE:
            break
        if t > orv.LAST_ENTRY:
            continue
        r = g.iloc[i]
        if r["adx"] != r["adx"] or r["adx"] < orv.ADX_MIN or abs(r["score"]) < orv.SCORE:
            continue
        d = 1 if r["score"] > 0 else -1
        if open_ and open_[0]["d"] != d:
            continue
        mine = ent[d]
        if len(mine) >= orv.CAP or (mine and d * (C[i] / mine[-1] - 1) < orv.LADDER):
            continue
        mine.append(C[i])
        open_.append({"i": i, "d": d, "px": C[i]})
        out.append((g.index[i] + timedelta(minutes=5), d))
    return out


def day_bars(d, est):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f"{d}.pkl")
    if os.path.exists(p):
        return pickle.load(open(p, "rb"))
    c = int(round(est / 5) * 5)
    B = fetch({occ(d, s, k) for k in range(c - GRID, c + GRID + 5, 5) for s in ("CALL", "PUT")}, d)
    pickle.dump(B, open(p, "wb"))
    return B


def spot_at(B, d, m):
    """SPX بتكافؤ الكول والبوت عند السترايك الأقرب (أصغر |C − P|) في الدقيقة m."""
    best = None
    for s, b in B.items():
        if s[10] != "C" or m not in b.index:
            continue
        p = B.get(s[:10] + "P" + s[11:])
        if p is None or m not in p.index:
            continue
        C, P = float(b.c[m]), float(p.c[m])
        if best is None or abs(C - P) < best[0]:
            best = (abs(C - P), int(s[11:]) / 1000 + C - P)
    return best[1] if best else None


def pick(B, d, m, side, S):
    """العقد خارج السعر الأقرب إلى 5$ (الإغلاق + SLIP ضمن 4–6): (الرمز، السعر) أو None."""
    best = None
    for s, b in B.items():
        if s[10] != side[0] or m not in b.index:
            continue
        K = int(s[11:]) / 1000
        if (K - S) * (1 if side == "CALL" else -1) <= 0:
            continue
        E = float(b.c[m]) + SLIP
        if 4 <= E <= 6 and (best is None or abs(E - 5) < abs(best[1] - 5)):
            best = (s, E)
    return best


def part2(log=print):
    df = orv.features(orv.load())
    rows, skipped = [], 0
    days = [(d, g) for d, g in orv.rth_days(df) if H_START <= d <= H_END]
    for n_, (d, g) in enumerate(days):
        g = orv.day_frame(g)
        E_ = entries(g)
        if not E_:
            continue
        try:
            B = day_bars(d, float(g["o"].iloc[0]) * RATIO)
        except Exception as e:  # noqa: BLE001
            log(f"{d}: تعذر جلب العقود {e}")
            continue
        typ = "اتجاه" if abs(g["c"].iloc[-1] - g["o"].iloc[0]) >= 0.5 * (g["h"].max() - g["l"].min()) else "تذبذب"
        for t, dirn in E_:
            m = t.replace(second=0, microsecond=0)
            S = spot_at(B, d, m)
            side = "CALL" if dirn > 0 else "PUT"
            pk = pick(B, d, m, side, S) if S else None
            if not pk:
                skipped += 1
                continue
            r = {"day": d, "t": m.strftime("%H:%M"), "side": side, "sym": pk[0], "E": pk[1], "S": S, "type": typ}
            r.update(run_all(B[pk[0]], m, pk[1]))
            for n, tt in VARIANTS:
                r[NAME(n, tt) + "_c10"] = play(B[pk[0]], m, pk[1], n, tt, "c10")[0]
            rows.append(r)
        if n_ % 25 == 0:
            log(f"{d} | أيام {n_ + 1}/{len(days)} | صفقات {len(rows)} | متروكة {skipped}")
    return pd.DataFrame(rows), skipped


# ---------------------------- التقرير ----------------------------
def boot(diff, n=4000, seed=7):
    rng, x = np.random.default_rng(seed), np.asarray(diff, float)
    if not len(x):
        return (0.0, 0.0)
    s = [x[rng.integers(0, len(x), len(x))].sum() for _ in range(n)]
    return float(np.percentile(s, 5)), float(np.percentile(s, 95))


def money(x):
    return f"{x:+,.0f}"


def table(D, cols, L, title):
    daily = D.groupby("day")[cols].sum()
    L += [f"### {title}", "", "| النسخة | صافي | أسوأ يوم | فرق عن الأساس T | فاصل 90% للفرق | رابحة | وقف مرفوع | هدف |", "|---|---|---|---|---|---|---|---|"]
    base = daily["base_T"]
    for c in cols:
        lo, hi = boot(daily[c] - base) if c != "base_T" else (0, 0)
        why = D[c + "_why"] if c + "_why" in D else pd.Series(dtype=str)
        L.append(f"| {c} | {money(daily[c].sum())} | {money(daily[c].min())} | {money((daily[c] - base).sum())} | "
                 f"{money(lo)} … {money(hi)} | {(D[c] > 0).mean():.0%} | {(why == 'وقف مرفوع').sum()} | {(why == 'هدف').sum()} |")
    L.append("")
    return daily


def main(out):
    os.makedirs(out, exist_ok=True)
    cols = [NAME(n, t) for n, t in VARIANTS]
    L = ["# الوقف المتحرك بدرجات لـV9 (H-V9TRAIL)", "",
         "الشروط في CLAUDE.md (14/12/2026). عقد واحد لكل دخول. العرض = إغلاق الدقيقة − 0.10$. T = مع هدف +100%، N = بلا هدف.", ""]
    global MODEL
    P1, gaps, MODEL = part1()
    P1.to_csv(os.path.join(out, "v9_trail_part1.csv"), index=False)
    L += [f"## الجزء 1: صفقات V9 الحقيقية ({len(P1)} صفقة، {P1.day.nunique()} يوماً، {P1.day.min()} → {P1.day.max()})", "",
          f"المسجّل فعلاً {money(P1.rec.sum())}. دقة طرق التسعير على الأساس (مجموع |المحاكى − المسجّل|، والصافي المحاكى):", ""]
    L += [f"- {m}: فجوة {gaps[m]:,.0f}، صافي {money(P1['fid_' + m].sum())}" + (" ← **المختارة**" if m == MODEL else "") for m in PRICES]
    L.append("")
    table(P1, cols, L, f"كل الصفقات الحقيقية، بالطريقة المختارة {MODEL}")
    c10 = pd.DataFrame({"day": P1.day, **{c: P1[c + "_c10"] for c in cols}, **{c + "_why": P1[c + "_why_c10"] for c in cols}})
    table(c10, cols, L, "للمقارنة: الطريقة الأولى c10 (الإغلاق − 0.10)")
    if "--part1" in sys.argv:
        open(os.path.join(out, "v9_trail_results.md"), "w", encoding="utf-8").write("\n".join(L))
        print("\n".join(L))
        return
    P2, skipped = part2()
    P2.to_csv(os.path.join(out, "v9_trail_part2.csv"), index=False)
    disc, conf = P2[P2.day < SPLIT], P2[P2.day >= SPLIT]
    L += [f"## الجزء 2: إشارات المحاكي بأسعار العقود الحقيقية ({len(P2)} صفقة، {P2.day.nunique()} يوماً؛ متروكة بلا عقد مناسب {skipped})", ""]
    dd = table(disc, cols, L, f"الاكتشاف {H_START} → {SPLIT - timedelta(days=1)} ({disc.day.nunique()} يوماً)")
    best = max(PICK, key=lambda c: dd[c].sum())
    cd = table(conf, cols, L, f"التأكيد {SPLIT} → {P2.day.max()} ({conf.day.nunique()} يوماً)")
    diff = cd[best] - cd["base_T"]
    lo, hi = boot(diff)
    ok = diff.sum() > 0 and lo > 0 and cd[best].min() >= cd["base_T"].min()
    L += [f"## الحكم", "", f"المختارة على الاكتشاف: **{best}**. في التأكيد: فرق {money(diff.sum())}، فاصل 90% {money(lo)} … {money(hi)}، "
          f"أسوأ يوم {money(cd[best].min())} مقابل {money(cd['base_T'].min())} → **{'نجحت' if ok else 'لم تنجح'}**.", ""]
    for typ in ("اتجاه", "تذبذب"):
        x = P2[P2.type == typ]
        L.append(f"- أيام {typ} ({x.day.nunique()}): " + "، ".join(f"{c} {money(x[c].sum())}" for c in cols))
    L.append(f"- حساسية بالطريقة c10 بدل {MODEL} (الكل): " + "، ".join(f"{c} {money(P2[c + '_c10'].sum())}" for c in cols))
    L += ["", "تحفظات: إشارات المحاكي تقريبية (SPY لا SPX، وقيد الجهة الواحدة بخروج المحاكي)؛ الفحص بالدقيقة لا لحظياً؛ نحو 10 مقارنات."]
    open(os.path.join(out, "v9_trail_results.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main([a for a in sys.argv[1:] if not a.startswith("--")][0])
