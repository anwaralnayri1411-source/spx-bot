"""H-V9SIT: التوقف بعد أول خسارة لـV9 على محاكي SPY 5د، 2019-01 → 2024-01. الشروط في CLAUDE.md (14/12/2026)."""
import os
import sys
from datetime import date

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import openrev_study as o  # noqa: E402

START, END = date(2019, 1, 2), date(2024, 1, 31)


def sim(g, sit):
    """نسخة من o.simulate (بلا كاشف) تتوقف عن الدخول بعد أول خسارة إن sit."""
    open_, done, ent = [], [], {1: [], -1: []}
    C, H, L = g["c"].values, g["h"].values, g["l"].values
    stopped = False
    for i in range(len(g)):
        t = g.index[i].time()
        still = []
        for e in open_:
            if e["i"] < i:
                fav = (H[i] if e["d"] > 0 else L[i]) / e["px"] - 1
                adv = (L[i] if e["d"] > 0 else H[i]) / e["px"] - 1
                if e["d"] * adv <= -o.SL:
                    done.append(o.LOSS); stopped = True; continue
                if e["d"] * fav >= o.TP:
                    done.append(o.WIN); continue
            still.append(e)
        open_ = still
        if t >= o.CLOSE:
            done += [o.LOSS] * len(open_)
            break
        if t > o.LAST_ENTRY or (sit and stopped):
            continue
        r = g.iloc[i]
        if r["adx"] != r["adx"] or r["adx"] < o.ADX_MIN or abs(r["score"]) < o.SCORE:
            continue
        d = 1 if r["score"] > 0 else -1
        if open_ and open_[0]["d"] != d:
            continue
        mine = ent[d]
        if len(mine) >= o.CAP or (mine and d * (C[i] / mine[-1] - 1) < o.LADDER):
            continue
        mine.append(C[i])
        open_.append({"i": i, "d": d, "px": C[i]})
    return sum(done), len(done)


def boot(x, n=4000, seed=7):
    rng, x = np.random.default_rng(seed), np.asarray(x, float)
    s = [x[rng.integers(0, len(x), len(x))].sum() for _ in range(n)]
    return float(np.percentile(s, 5)), float(np.percentile(s, 95))


def mdd(s):
    c = np.cumsum(s)
    return float((c - np.maximum.accumulate(c)).min())


def main(out):
    df = o.features(o.load())
    rows = []
    for d, g in o.rth_days(df):
        if START <= d <= END:
            g = o.day_frame(g)
            (b, nb), (s, ns) = sim(g, False), sim(g, True)
            rows.append({"day": d, "base": b, "sit": s, "n_base": nb, "n_sit": ns})
    D = pd.DataFrame(rows)
    D.to_csv(os.path.join(out, "v9_sit_days.csv"), index=False)
    diff = D.sit - D.base
    lo, hi = boot(diff)
    D["year"] = pd.to_datetime(D.day).dt.year
    yr = D.groupby("year").apply(lambda x: (x.sit - x.base).sum())
    pos = int((yr[yr.index <= 2023] > 0).sum())
    ok = diff.sum() > 0 and lo > 0 and D.sit.min() >= D.base.min() and pos >= 3
    m = lambda x: f"{x:+,.0f}"  # noqa: E731
    L = ["# التوقف بعد أول خسارة لـV9 (H-V9SIT) — الاختبار 1", "",
         f"محاكي V9 على SPY 5د، {D.day.min()} → {D.day.max()} ({len(D)} يوماً). هدف +500$، وقف −300$ لكل صفقة.", "",
         "| | V9 | التوقف بعد أول خسارة |", "|---|---|---|",
         f"| الصافي | {m(D.base.sum())} | {m(D.sit.sum())} |", f"| أسوأ يوم | {m(D.base.min())} | {m(D.sit.min())} |",
         f"| أسوأ تراجع متتالٍ | {m(mdd(D.base))} | {m(mdd(D.sit))} |", f"| الصفقات | {int(D.n_base.sum())} | {int(D.n_sit.sum())} |", "",
         f"الفرق {m(diff.sum())}، فاصل 90% {m(lo)} … {m(hi)}.", "", "حسب السنة: " + "، ".join(f"{y}: {m(v)}" for y, v in yr.items()), "",
         f"## الحكم: **{'نجحت' if ok else 'لم تنجح'}** (سنوات موجبة {pos}/5)."]
    open(os.path.join(out, "v9_sit_results.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1])
