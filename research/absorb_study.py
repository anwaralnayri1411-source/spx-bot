#!/usr/bin/env python3
"""اختبار H-ABSORB (مسجّل في CLAUDE.md 13/12/2026 قبل التشغيل): الامتصاص عند المستويات على ES.

المدخل: bars_5m.csv (research/orderflow_pull.py). المستويات: قاع/قمة اليوم حتى الشمعة السابقة، وقاع/قمة جلسة أمس.
اختبار الدعم: low ≤ L×1.0005 وclose ≥ L. الامتصاص: دلتا الشمعة ≤ العشر الأدنى لدلتا شموع الأيام العشرين السابقة.
المقاومة معكوسة. النتيجة: عائد 30 دقيقة في جهة الارتداد. حدث واحد لكل 30 دقيقة في كل جهة.
تشغيل: python research/absorb_study.py [bars_5m.csv] [ملف النتائج]
"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from orderflow_study import boot  # noqa: E402  (إعادة معاينة الأيام نفسها)

DEF_IN = "/opt/spxbot/data/research/orderflow/bars_5m.csv"
DEF_OUT = os.path.join(HERE, "absorb_study_results.md")
TOL, WARM, Q, MIN_EV, ECON = 0.0005, 20, 0.10, 60, 0.03


def events(df, hold=6):
    out = []
    days = sorted(df["day"].unique())
    by = {d: g.sort_values("t").reset_index(drop=True) for d, g in df.groupby("day")}
    for k in range(WARM, len(days)):
        d = days[k]
        g = by[d]
        past = np.concatenate([(by[x]["buy"] - by[x]["sell"]).to_numpy(float) for x in days[k - WARM:k]])
        lo_q, hi_q = np.quantile(past, Q), np.quantile(past, 1 - Q)
        y = by[days[k - 1]]
        pdh, pdl = float(y["h"].max()), float(y["l"].min())
        hm = (g["t"].dt.hour * 60 + g["t"].dt.minute).to_numpy()
        h, l, c = g["h"].to_numpy(float), g["l"].to_numpy(float), g["c"].to_numpy(float)
        dl = (g["buy"] - g["sell"]).to_numpy(float)
        last = {"sup": -99, "res": -99}
        for i in range(1, len(g)):
            if not (600 <= hm[i] <= 895) or i + hold >= len(g):
                continue
            sup = {"day": l[:i].min(), "prev": pdl}
            res = {"day": h[:i].max(), "prev": pdh}
            for side, levels in (("sup", sup), ("res", res)):
                if i - last[side] < 6:
                    continue
                hit = None
                for name, L in levels.items():
                    if side == "sup" and l[i] <= L * (1 + TOL) and c[i] >= L:
                        hit = name
                    if side == "res" and h[i] >= L * (1 - TOL) and c[i] <= L:
                        hit = name
                    if hit:
                        break
                if not hit:
                    continue
                absorb = dl[i] <= lo_q if side == "sup" else dl[i] >= hi_q
                sgn = 1 if side == "sup" else -1
                out.append((d, side, hit, bool(absorb), (c[i + hold] / c[i] - 1) * 100 * sgn))
                last[side] = i
    return pd.DataFrame(out, columns=["day", "side", "level", "div", "r"])   # div = امتصاص (اسم العمود لدالة boot)


def row(name, ev):
    a, b = ev.loc[ev["div"], "r"], ev.loc[~ev["div"], "r"]
    if not len(a):
        return f"| {name} | 0 | - | - | {len(b)} | {b.mean():+.3f}% | - |"
    return (f"| {name} | {len(a)} | {a.mean():+.3f}% | {(a > 0).mean() * 100:.0f}% | {len(b)} | {b.mean():+.3f}% | "
            f"{a.mean() - b.mean():+.3f}% |")


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else DEF_IN
    dst = sys.argv[2] if len(sys.argv) > 2 else DEF_OUT
    global MIN_EV
    MIN_EV = int(sys.argv[3]) if len(sys.argv) > 3 else MIN_EV       # H-ABSORB-REP: 40 للعينة الأقصر (مسجّل مسبقاً)
    df = pd.concat([pd.read_csv(x) for x in src.split(",")], ignore_index=True)
    df["t"] = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York")
    ev, ev60 = events(df), events(df, hold=12)
    na = int(ev["div"].sum())
    hdr = "| المجموعة | امتصاص: عدد | متوسط | رابحة | بلا امتصاص: عدد | متوسط | الفرق |\n|---|---|---|---|---|---|---|"
    L = ["# الامتصاص عند المستويات على ES (H-ABSORB، نتائج آلية)", "",
         f"- البيانات: {ev['day'].nunique()} يوماً بعد إحماء {WARM} يوماً، شموع 5د بدلتا الصفقات العدوانية (Databento).",
         "- الامتصاص: دلتا الشمعة في العُشر المتطرف ضد المستوى (بيع ثقيل عند الدعم، شراء ثقيل عند المقاومة) ولم تُغلق بعده.", "",
         "## الأساس: 30 دقيقة", "", hdr, row("الكل", ev), row("الدعم (توقع صعود)", ev[ev["side"] == "sup"]),
         row("المقاومة (توقع هبوط)", ev[ev["side"] == "res"]), row("مستويات أمس", ev[ev["level"] == "prev"]),
         row("مستويات اليوم", ev[ev["level"] == "day"]), ""]
    if na >= 2 and (~ev["div"]).sum() >= 2:
        (m_lo, m_hi), (d_lo, d_hi) = boot(ev)
        L.append(f"- فاصل 95% لمتوسط الامتصاص: [{m_lo:+.3f}%، {m_hi:+.3f}%]؛ وللفرق عن بلا امتصاص: [{d_lo:+.3f}%، {d_hi:+.3f}%].")
    else:
        m_lo = d_lo = -1
    L += ["", "## وصفي: 60 دقيقة (بلا حكم)", "", hdr, row("الكل", ev60), ""]
    mean = ev.loc[ev["div"], "r"].mean() if na else 0
    if na < MIN_EV:
        v = f"⚖️ **لا حكم:** {na} حدث امتصاص فقط (المطلوب {MIN_EV})."
    elif m_lo > 0 and d_lo > 0 and mean >= ECON:
        v = f"✅ **تحققت H-ABSORB** وفوق العتبة الاقتصادية ({mean:+.3f}%)."
    elif m_lo > 0 and d_lo > 0:
        v = f"🟡 **ميزة إحصائية بلا قيمة تداول:** المتوسط {mean:+.3f}% < {ECON}%."
    else:
        v = "❌ **لم تتحقق H-ABSORB:** الفاصل لا يستثني الصفر (للمتوسط أو للفرق)."
    L += ["## الحكم", "", v, "", "- تحفظات مسجّلة: نحو 130 يوماً؛ ES ليس SPX تماماً؛ لا تعديل للعتبات بعد رؤية النتيجة."]
    open(dst, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
