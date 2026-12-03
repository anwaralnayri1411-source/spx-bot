#!/usr/bin/env python3
"""H-SYS1 (مسجّل مسبقاً في CLAUDE.md 3/12/2026): «التقويم الصاعد» على SPY اليومي 1993–2026.
البيانات: yfinance محفوظة في C:/Users/sa/spxbot/yf_daily.pkl (أو مسار SYS1_PKL). لا يستدعي Alpaca.
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fomc_study import FOMC  # noqa: E402

PKL = os.environ.get("SYS1_PKL", r"C:\Users\sa\spxbot\yf_daily.pkl")
OUT = os.path.join(HERE, "sys1_results.md")
COST = 0.0001
PERIODS = [("1993", "2000"), ("2001", "2008"), ("2009", "2018"), ("2019", "2026")]


def flags(idx):
    """يعيد DataFrame بأعمدة C1..C4 منطقية: هل نمتلك SPY خلال يوم d (إغلاق d−1 ← إغلاق d)."""
    n = len(idx)
    F = pd.DataFrame(False, index=idx, columns=["C1", "C2", "C3", "C4"])
    ym = idx.year * 12 + idx.month
    for i in range(n):
        last_of_month = i + 1 < n and ym[i + 1] != ym[i]
        j = i
        while j > 0 and ym[j - 1] == ym[i]:
            j -= 1
        if last_of_month or i - j < 3:
            F.iloc[i, 0] = True
        if i + 1 < n and np.busday_offset(idx[i].date(), 1, roll="forward") < np.datetime64(idx[i + 1].date()):
            F.iloc[i, 1] = True
    F["C4"] = idx.strftime("%Y-%m-%d").isin(set(FOMC))
    return F


def stats(r):
    r = r[r != 0] if len(r) else r
    g, b = r[r > 0].sum(), -r[r < 0].sum()
    return len(r), (g / b if b else np.inf), r.mean() if len(r) else 0.0


def mdd(eq):
    return (eq / eq.cummax() - 1).min()


def main():
    d = pd.read_pickle(PKL)
    c, o = d["Close"]["SPY"].dropna(), d["Open"]["SPY"].dropna()
    idx = c.index
    ret = c.pct_change().fillna(0.0)
    F = flags(idx)
    down = (c.diff() < 0)
    F["C3"] = (down.shift(1) & down.shift(2) & down.shift(3)).fillna(False).astype(bool)
    L = ["# H-SYS1: التقويم الصاعد على SPY — نتائج آلية", "",
         f"- البيانات: {idx[0].date()} → {idx[-1].date()}، {len(idx)} يوماً. الحكم على 1993–2018 (خارج العينة).", ""]

    def strat(cols, lo, hi):
        m = (idx.year >= int(lo)) & (idx.year <= int(hi))
        hold = F[cols].any(axis=1)[m]
        entry = hold & ~hold.shift(1, fill_value=False)
        r = ret[m] * hold - COST * entry
        return r, hold

    L += ["| المكوّن | الفترة | أيام الامتلاك | % من الأيام | عامل الربح | متوسط يوم الامتلاك | متوسط كل الأيام | النسبة |", "|---|---|---|---|---|---|---|---|"]
    comp_ok = True
    for name, cols in [("C1 بداية الشهر", ["C1"]), ("C2 قبل العطلة", ["C2"]), ("C3 بعد 3 هبوط", ["C3"]),
                       ("C4 الفيدرالي", ["C4"]), ("الاتحاد C1–C3", ["C1", "C2", "C3"]), ("الاتحاد C1–C4", ["C1", "C2", "C3", "C4"])]:
        for lo, hi in [("1993", "2018")] + PERIODS:
            if cols == ["C4"] and lo < "2019":
                continue
            r, hold = strat(cols, lo, hi)
            m = (idx.year >= int(lo)) & (idx.year <= int(hi))
            rh = r[hold.values]
            g, b = rh[rh > 0].sum(), -rh[rh < 0].sum()
            pf = g / b if b else np.inf
            base = ret[m].mean()
            L.append(f"| {name} | {lo}–{hi} | {hold.sum()} | {hold.mean():.0%} | {pf:.2f} | {rh.mean() * 1e4:+.1f} ن.أساس | {base * 1e4:+.1f} | {rh.mean() / base if base else 0:.1f}× |")
            if len(cols) == 1 and cols != ["C4"] and (lo, hi) == ("1993", "2018") and pf < 1.1:
                comp_ok = False
    # الحكم على الاتحاد C1–C3
    r, hold = strat(["C1", "C2", "C3"], "1993", "2018")
    m = (idx.year <= 2018)
    rh = r[hold.values]
    k1 = rh.mean() >= 2 * ret[m].mean()
    pfs = []
    for lo, hi in PERIODS:
        rr, hh = strat(["C1", "C2", "C3"], lo, hi)
        x = rr[hh.values]
        pfs.append(x[x > 0].sum() / -x[x < 0].sum())
    k2 = all(p >= 1.2 for p in pfs)
    yr = r.groupby(r.index.year).sum()
    k3 = (yr > 0).mean() >= 0.75
    eq, bh = (1 + r).cumprod(), (1 + ret[m]).cumprod()
    k4 = abs(mdd(eq)) <= abs(mdd(bh)) / 2
    k5 = comp_ok
    ok = all([k1, k2, k3, k4, k5])
    ann = lambda x: x.mean() * 252  # noqa: E731
    shp = lambda x: x.mean() / x.std() * np.sqrt(252)  # noqa: E731
    L += ["", "## الحكم (الاتحاد C1–C3، 1993–2018)",
          f"- (1) متوسط يوم الامتلاك ≥ 2× العادي: {rh.mean() * 1e4:+.1f} مقابل {ret[m].mean() * 1e4:+.1f} ← {'✅' if k1 else '❌'}",
          f"- (2) عامل ≥ 1.2 في كل فترة: {', '.join(f'{p:.2f}' for p in pfs)} ← {'✅' if k2 else '❌'}",
          f"- (3) سنوات موجبة: {(yr > 0).sum()} من {len(yr)} ({(yr > 0).mean():.0%}) ← {'✅' if k3 else '❌'}",
          f"- (4) أقصى تراجع: {mdd(eq):.1%} مقابل الاحتفاظ {mdd(bh):.1%} ← {'✅' if k4 else '❌'}",
          f"- (5) كل مكوّن عامل ≥ 1.1: {'✅' if k5 else '❌'}",
          f"- **النتيجة: {'قوية ✅' if ok else 'غير قوية ❌'}**", "",
          "## وصفي: العائد والمخاطرة",
          "| الفترة | العائد السنوي للاستراتيجية | الاحتفاظ | شارب الاستراتيجية | شارب الاحتفاظ | تراجع الاستراتيجية | تراجع الاحتفاظ |", "|---|---|---|---|---|---|---|"]
    for lo, hi in [("1993", "2018"), ("2019", "2026")]:
        for cols in (["C1", "C2", "C3"], ["C1", "C2", "C3", "C4"]):
            if lo < "2019" and "C4" in cols:
                continue
            rr, _ = strat(cols, lo, hi)
            mm = (idx.year >= int(lo)) & (idx.year <= int(hi))
            L.append(f"| {lo}–{hi} {'+C4' if 'C4' in cols else ''} | {ann(rr):.1%} | {ann(ret[mm]):.1%} | {shp(rr):.2f} | {shp(ret[mm]):.2f} | "
                     f"{mdd((1 + rr).cumprod()):.1%} | {mdd((1 + ret[mm]).cumprod()):.1%} |")
    r_all, _ = strat(["C1", "C2", "C3", "C4"], "1993", "2026")
    yr = r_all.groupby(r_all.index.year).sum()
    byr = ret.groupby(ret.index.year).sum()
    L += ["", "## سنة بسنة (C1–C4)", "| السنة | الاستراتيجية | الاحتفاظ |", "|---|---|---|"]
    L += [f"| {y} | {yr[y]:+.1%} | {byr[y]:+.1%} |" for y in yr.index]
    pd.DataFrame({"ret": r_all, **{k: F[k] for k in F}}).to_csv(os.path.join(os.path.dirname(PKL), "sys1_daily.csv"))
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
