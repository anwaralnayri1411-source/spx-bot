#!/usr/bin/env python3
"""H-EDGEVETO وH-CHOPSWITCH (مسجّلتان 11/12/2026، CLAUDE.md): إصلاح V9 في أيام التذبذب، على شموع SPY 5د منذ 2019.

يستعمل محاكي V9 التقريبي من openrev_study.py نفسه (الهدف 0.45% = +500$، الوقف 0.20% = −300$، السلّم والسقف 12).
"""
import os
import sys
from datetime import time as dtime

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import openrev_study as orv  # noqa: E402

OUT_MD = os.path.join(HERE, "v9_chop_fix_results.md")
SPLIT = pd.Timestamp("2024-01-01").date()
VETO_FROM, SWITCH_AT = dtime(10, 0), dtime(11, 30)
F_TP, F_SL, F_WIN, F_LOSS, F_MAX, EDGE = 0.0025, 0.0015, 278.0, -225.0, 3, 0.2


def sim(g, mode="base", k=EDGE):
    """mode: base (V9)، veto (فيتو الطرف بنسبة k)، switch (التحول عند 11:30). يرجع نتائج الصفقات بالدولار."""
    open_, done, entries = [], [], {1: [], -1: []}
    C, H, L = g["c"].values, g["h"].values, g["l"].values
    HI, LO, O = g["hi"].values, g["lo"].values, float(g["o"].iloc[0])
    fade, decided, fades, stops = False, False, 0, 0
    for i in range(len(g)):
        t = g.index[i].time()
        still = []
        for e in open_:
            if e["i"] < i:
                tp, sl, w, lo_ = (F_TP, F_SL, F_WIN, F_LOSS) if e["f"] else (orv.TP, orv.SL, orv.WIN, orv.LOSS)
                fav = (H[i] if e["d"] > 0 else L[i]) / e["px"] - 1
                adv = (L[i] if e["d"] > 0 else H[i]) / e["px"] - 1
                if e["d"] * adv <= -sl:
                    done.append(lo_)
                    stops += not e["f"]
                    continue
                if e["d"] * fav >= tp:
                    done.append(w)
                    continue
            still.append(e)
        open_ = still
        if t >= orv.CLOSE:
            done += [F_LOSS if e["f"] else orv.LOSS for e in open_]
            break
        rng = HI[i] - LO[i]
        if mode == "switch":
            if not decided and t >= SWITCH_AT:
                decided = True
                fade = abs(C[i] - O) < 0.5 * rng or stops >= 2
            elif fade and i > 0 and (C[i] > HI[i - 1] or C[i] < LO[i - 1]):
                fade = False                                   # كسر حقيقي: عودة إلى V9
        if t > orv.LAST_ENTRY:
            continue
        side = open_[0]["d"] if open_ else 0
        if fade:
            if fades >= F_MAX or any(e["f"] for e in open_) or rng <= 0:
                continue
            d = -1 if HI[i] - C[i] <= EDGE * rng else 1 if C[i] - LO[i] <= EDGE * rng else 0
            if d and (not side or side == d):
                fades += 1
                open_.append({"i": i, "d": d, "px": C[i], "f": True})
            continue
        r = g.iloc[i]
        if r["adx"] != r["adx"] or r["adx"] < orv.ADX_MIN or abs(r["score"]) < orv.SCORE:
            continue
        d = 1 if r["score"] > 0 else -1
        if side and side != d:
            continue
        if mode == "veto" and t >= VETO_FROM and rng > 0 and (HI[i] - C[i] if d > 0 else C[i] - LO[i]) <= k * rng:
            continue
        mine = entries[d]
        if len(mine) >= orv.CAP or (mine and d * (C[i] / mine[-1] - 1) < orv.LADDER):
            continue
        mine.append(C[i])
        open_.append({"i": i, "d": d, "px": C[i], "f": False})
    return done


def day_type(g):
    o, c = float(g["o"].iloc[0]), float(g["c"].iloc[-1])
    return "اتجاه" if abs(c - o) >= 0.5 * (float(g["h"].max()) - float(g["l"].min())) else "تذبذب"


def boot(diff, n=4000, seed=7):
    rng, a = np.random.default_rng(seed), np.asarray(diff, float)
    s = a[rng.integers(0, len(a), (n, len(a)))].sum(1)
    return np.percentile(s, [2.5, 97.5])


def main():
    df = orv.features(orv.load())
    days = [(d, orv.day_frame(g)) for d, g in orv.rth_days(df)]
    variants = {"base": ("base", None), "veto": ("veto", 0.2), "veto10": ("veto", 0.1), "veto30": ("veto", 0.3), "switch": ("switch", None)}
    rows = []
    for d, g in days:
        r = {"day": d, "type": day_type(g)}
        for name, (m, k) in variants.items():
            res = sim(g, m, k if k else EDGE)
            r[name], r[name + "_n"] = sum(res), len(res)
        rows.append(r)
    t = pd.DataFrame(rows)
    t["half"] = np.where(t["day"] < SPLIT, "اكتشاف", "تأكيد")
    L = ["# إصلاح V9 في أيام التذبذب: فيتو الطرف والتحول (H-EDGEVETO / H-CHOPSWITCH)", "",
         f"شموع SPY 5د، {len(t)} يوماً ({t['day'].min()} – {t['day'].max()})؛ الاكتشاف حتى 2023 ({(t['half'] == 'اكتشاف').sum()} يوماً) "
         f"والتأكيد 2024+ ({(t['half'] == 'تأكيد').sum()}). أيام التذبذب {(t['type'] == 'تذبذب').mean():.0%}.", "",
         "| النسخة | الاكتشاف | التأكيد | الكل | أسوأ يوم | صفقات | اتجاه | تذبذب | فرق الكل [95%] | الحكم |", "|---|---|---|---|---|---|---|---|---|---|"]
    base_worst = t["base"].min()
    verdicts = {}
    for name in variants:
        a, b = t.loc[t.half == "اكتشاف", name].sum(), t.loc[t.half == "تأكيد", name].sum()
        a0, b0 = t.loc[t.half == "اكتشاف", "base"].sum(), t.loc[t.half == "تأكيد", "base"].sum()
        diff = t[name] - t["base"]
        lo, hi = boot(diff) if name != "base" else (0, 0)
        worst = t[name].min()
        ok = name != "base" and a > a0 and b > b0 and worst >= base_worst * 1.1 and lo > 0
        verdicts[name] = ok
        tr, ch = t.loc[t.type == "اتجاه", name].sum(), t.loc[t.type == "تذبذب", name].sum()
        L.append(f"| {name} | {a:+,.0f} | {b:+,.0f} | {t[name].sum():+,.0f} | {worst:+,.0f} | {t[name + '_n'].sum():,} | {tr:+,.0f} | {ch:+,.0f} | "
                 + ("—" if name == "base" else f"{diff.sum():+,.0f} [{lo:+,.0f}، {hi:+,.0f}]") + " | "
                 + ("—" if name == "base" else ("✅ نجح" if ok else "❌ لم ينجح")) + " |")
    sw = t["switch"] - t["base"]
    L += ["", "**الأساسي المسجّل:** veto (0.2) وswitch؛ veto10 وveto30 للحساسية فقط.",
          f"**التحول:** غيّر نتيجة {int((sw != 0).sum())} يوماً؛ في أيام التذبذب {sw[t.type == 'تذبذب'].sum():+,.0f}$، وفي أيام الاتجاه {sw[t.type == 'اتجاه'].sum():+,.0f}$.",
          f"**الفيتو 0.2:** في أيام التذبذب {(t['veto'] - t['base'])[t.type == 'تذبذب'].sum():+,.0f}$، وفي أيام الاتجاه {(t['veto'] - t['base'])[t.type == 'اتجاه'].sum():+,.0f}$.",
          "", "الأرقام تقريبية: SPY بدل SPX، وعائد العقد محوّل خطياً من حركة السهم كما في openrev_study."]
    md = "\n".join(L) + "\n"
    open(OUT_MD, "w", encoding="utf-8").write(md)
    print(md)


if __name__ == "__main__":
    main()
