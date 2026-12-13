#!/usr/bin/env python3
"""اختبار H-VALUEAREA (قاعدة 80% من ماركت بروفايل؛ مسجّل في CLAUDE.md 13/12/2026 قبل الكود والتشغيل).

بروفايل الأمس من شموع SPY 5د (حجم كل شمعة موزع بالتساوي على خانات 0.05$)، منطقة قيمة 70% حول POC.
افتتاح خارج المنطقة ثم شمعتا 30د متتاليتان تغلقان داخلها ⇒ صفقة نحو الطرف الآخر، وقف خلف أقصى سعر منذ الافتتاح.
تشغيل: python research/valuearea_study.py [spy_5m.csv.gz] [ملف النتائج]
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DEF_IN = "/opt/spxbot/data/spy_5m.csv.gz"
DEF_OUT = os.path.join(HERE, "valuearea_results.md")
BIN, VA, COST, TICK = 0.05, 0.70, 0.02, 0.01
END_DATE, SPLIT = "2026-12-11", "2023-01-01"
ALPHA = 1 - 0.05 / 3


def load(path):
    df = pd.read_csv(path)
    t = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York")
    m = t.dt.hour * 60 + t.dt.minute
    df = df[(m >= 570) & (m < 960)].copy()
    df["day"] = t[df.index].dt.strftime("%Y-%m-%d")
    df = df[df["day"] <= END_DATE]
    out = []
    for d, g in df.groupby("day", sort=True):
        if len(g) < 70:                       # أيام ناقصة أو مختصرة
            continue
        out.append((d, g[["o", "h", "l", "c", "v"]].to_numpy(float)))
    return out


def value_area(a):
    """(VAL, VAH, POC) من شموع يوم: الحجم موزع بالتساوي على خانات BIN بين الأدنى والأعلى."""
    base = np.floor(a[:, 3].min() / BIN)
    lo_i = (np.floor(a[:, 3] / BIN) - base).astype(int)
    hi_i = (np.floor(a[:, 1] / BIN) - base).astype(int)
    prof = np.zeros(hi_i.max() + 1)
    for lo, hi, v in zip(lo_i, hi_i, a[:, 4]):
        prof[lo:hi + 1] += v / (hi - lo + 1)
    poc = int(prof.argmax())
    lo = hi = poc
    tot, goal = prof[poc], VA * prof.sum()
    while tot < goal:
        up = prof[hi + 1] if hi + 1 < len(prof) else -1.0
        dn = prof[lo - 1] if lo > 0 else -1.0
        if up < 0 and dn < 0:
            break
        if up >= dn:
            hi += 1
            tot += up
        else:
            lo -= 1
            tot += dn
    return (base + lo) * BIN, (base + hi + 1) * BIN, (base + poc + 0.5) * BIN


def sim(a, i0, entry, stop, tgt, up):
    """من الشمعة i0 حتى 16:00. يرجع (R، بلغ الهدف؟)."""
    risk = abs(entry - stop)
    for o, h, l, c, v in a[i0:]:
        if (up and l <= stop) or (not up and h >= stop):
            return (-risk - COST) / risk, False
        if (up and h >= tgt) or (not up and l <= tgt):
            return (abs(tgt - entry) - COST) / risk, True
    last = a[-1, 3]
    return ((last - entry if up else entry - last) - COST) / risk, False


def day_trades(prev, a):
    """(قاعدة، ضابطة): كل منهما None أو (R، هدف، اتجاه)."""
    val, vah, _ = value_area(prev)
    op = a[0, 0]
    if val <= op <= vah:
        return None, None
    up = op < val                              # افتتاح تحت ⇒ شراء نحو VAH
    tgt = vah if up else val
    n30 = len(a) // 6
    c30 = [a[6 * k + 5, 3] for k in range(n30)]
    rule = None
    for k in range(n30 - 1):
        end_bar = 6 * (k + 2)                  # أول شمعة 5د بعد إغلاق الثانية
        if end_bar > 66:                       # إغلاق الثانية بعد 15:00
            break
        if val <= c30[k] <= vah and val <= c30[k + 1] <= vah:
            entry = c30[k + 1]
            seg = a[:end_bar]
            stop = seg[:, 3].min() - TICK if up else seg[:, 1].max() + TICK
            if (up and (tgt <= entry or entry <= stop)) or (not up and (tgt >= entry or entry >= stop)):
                break
            r, hit = sim(a, end_bar, entry, stop, tgt, up)
            rule = (r, hit, up)
            break
    ctrl = None
    if rule is None:
        for i in range(len(a)):
            if i + 1 > 66:
                break
            if (up and a[i, 1] >= val) or (not up and a[i, 2] <= vah):
                entry = val if up else vah
                seg = a[:i + 1]
                stop = seg[:, 2].min() - TICK if up else seg[:, 1].max() + TICK
                if (up and entry > stop) or (not up and entry < stop):
                    r, hit = sim(a, i + 1, entry, stop, tgt, up)
                    ctrl = (r, hit, up)
                break
    return rule, ctrl


def boot(x, draws=10000, seed=7):
    rng = np.random.default_rng(seed)
    x = np.asarray(x)
    m = x[rng.integers(0, len(x), (draws, len(x)))].mean(1)
    return np.percentile(m, (1 - ALPHA) / 2 * 100), np.percentile(m, (1 + ALPHA) / 2 * 100)


def main():
    a = sys.argv[1:]
    days = load(a[0] if a else DEF_IN)
    out = a[1] if len(a) > 1 else DEF_OUT
    rows, ctrl = [], []
    for (d0, p), (d, x) in zip(days, days[1:]):
        r, c = day_trades(p, x)
        if r:
            rows.append((d, *r))
        if c:
            ctrl.append((d, *c))
    ev = pd.DataFrame(rows, columns=["day", "r", "hit", "up"])
    cv = pd.DataFrame(ctrl, columns=["day", "r", "hit", "up"])
    lo, hi = boot(ev["r"])
    h1 = ev[ev["day"] < SPLIT]["r"].mean()
    h2 = ev[ev["day"] >= SPLIT]["r"].mean()
    ok = lo > 0 and h1 > 0 and h2 > 0
    L = [f"# H-VALUEAREA — قاعدة 80% (SPY 5د، {days[0][0]} → {days[-1][0]}، {len(days)} يوماً)", "",
         f"- **الحكم: {'✅' if ok else '❌'}** — صفقات القاعدة {len(ev)}: متوسط {ev['r'].mean():+.3f}R، فاصل 98.33% [{lo:+.3f}، {hi:+.3f}]",
         f"- 2019–2022: {h1:+.3f}R ({(ev['day'] < SPLIT).sum()}) | 2023–2026: {h2:+.3f}R ({(ev['day'] >= SPLIT).sum()})",
         f"- بلوغ الطرف الآخر: {ev['hit'].mean():.0%} (الادعاء 80%) | نسبة الربح: {(ev['r'] > 0).mean():.0%}",
         f"- شراء (افتتاح تحت): {ev[ev['up']]['r'].mean():+.3f}R ({ev['up'].sum()}) | بيع (افتتاح فوق): {ev[~ev['up']]['r'].mean():+.3f}R ({(~ev['up']).sum()})",
         f"- الضابطة (لمس بلا قبول، دخول عند الطرف): {len(cv)} صفقة، {cv['r'].mean():+.3f}R، بلوغ {cv['hit'].mean():.0%}",
         f"- التكلفة المطروحة {COST}$ للصفقة. النتيجة بـR على سهم SPY لا على عقد خيار."]
    for y, g in ev.groupby(ev["day"].str[:4]):
        L.append(f"  - {y}: {len(g)} صفقة، {g['r'].mean():+.3f}R، بلوغ {g['hit'].mean():.0%}")
    txt = "\n".join(L) + "\n"
    open(out, "w", encoding="utf-8").write(txt)
    print(txt)


if __name__ == "__main__":
    main()
