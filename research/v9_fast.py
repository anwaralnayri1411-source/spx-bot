"""H-V9FAST: تسريع أول دخول لـV9 (نصف الشروط) مع حمايتي V9.2. الشروط في CLAUDE.md (15/12/2026).

الأذرع (كلها: V9.1 صيغة أ، سقف 3 لكل جهة، لا دخول بعد أول خسارة، جهة واحدة مفتوحة، سلّم 10 نقاط):
V92 = إشارة V9 الحالية (عتبة 3، ADX 15 في المحاكي)؛ FAST = الإشارة نفسها بنصف الشروط (عتبة 2، ADX 7.5)؛
FASTF = مؤشرات أسرع بالنصف (fast_features) بنصف الشروط.
الاستعمال: python v9_fast.py <مجلد الإخراج>
"""
import os
import sys
from datetime import timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import v9_chop as vc  # noqa: E402
import v9_half as vh  # noqa: E402
import v9_trail as vt  # noqa: E402
from v9_trail import orv  # noqa: E402

ARMS = ["V92", "FAST", "FASTF"]
CAP = 3


def sim(g, score, adx, thr, adx_min, B, d):
    """دخولات بحمايتي V9.2 على إشارة (score، adx) بالعتبتين. يرجع قائمة الصفقات."""
    out, cnt, last = [], {"CALL": 0, "PUT": 0}, {"CALL": None, "PUT": None}
    C = g["c"].values
    for i in range(len(g)):
        ct = g.index[i] + timedelta(minutes=5)
        if ct.time() > orv.LAST_ENTRY:
            break
        if adx[i] != adx[i] or adx[i] < adx_min or abs(score[i]) < thr:
            continue
        side = "CALL" if score[i] > 0 else "PUT"
        m = ct.replace(second=0, microsecond=0)
        if any(x["usd"] < 0 and x["xt"] <= m for x in out):       # توقف بعد أول خسارة محققة
            break
        if any(x["side"] != side and x["xt"] > m for x in out):  # القيد الشرعي
            continue
        k = 1 if side == "CALL" else -1
        if cnt[side] >= CAP or (last[side] is not None and k * (C[i] / last[side] - 1) < orv.LADDER):
            continue
        tr = vc.trade(B, d, m, side)
        if tr is None:
            continue
        cnt[side] += 1
        last[side] = C[i]
        out.append(tr)
    return out


def run(log=print):
    raw = orv.load()
    df, fdf = orv.features(raw), vh.fast_features(raw)
    days = [(d, g) for d, g in orv.rth_days(df) if vt.H_START <= d <= vt.H_END]
    rows, trades = [], []
    for n_, (d, g) in enumerate(days):
        g = orv.day_frame(g)
        try:
            B = vt.day_bars(d, float(g["o"].iloc[0]) * vt.RATIO)
        except Exception as e:  # noqa: BLE001
            log(f"{d}: تعذر جلب العقود {e}")
            continue
        fg = fdf.loc[g.index]
        arms = {"V92": sim(g, g["score"].values, g["adx"].values, orv.SCORE, orv.ADX_MIN, B, d),
                "FAST": sim(g, g["score"].values, g["adx"].values, vh.H_SCORE, vh.H_ADX, B, d),
                "FASTF": sim(fg, vh.fast_score(fg), fg["adx"].values, vh.H_SCORE, vh.H_ADX, B, d)}
        if not any(arms.values()):
            continue
        typ = "اتجاه" if abs(g["c"].iloc[-1] - g["o"].iloc[0]) >= 0.5 * (g["h"].max() - g["l"].min()) else "تذبذب"
        row = {"day": d, "type": typ}
        for a, xs in arms.items():
            row[a], row["n_" + a] = sum(x["usd"] for x in xs), len(xs)
            row["first_" + a] = xs[0]["t"].strftime("%H:%M") if xs else ""
            trades += [{"day": d, "arm": a, "type": typ, "t": x["t"].strftime("%H:%M"), "side": x["side"], "E": x["E"],
                        "usd": x["usd"], "why": x["why"]} for x in xs]
        rows.append(row)
        if n_ % 50 == 0:
            log(f"{d} | أيام {n_ + 1}/{len(days)} | أيام بصفقات {len(rows)}")
    return pd.DataFrame(rows), pd.DataFrame(trades)


def block(D, title, L):
    L += [f"### {title} ({len(D)} يوماً بصفقات)", "",
          "| الذراع | صافي | أسوأ يوم | فرق عن V92 | فاصل 90% للفرق | تذبذب: فرق | اتجاه: فرق | صفقات |", "|---|---|---|---|---|---|---|---|"]
    for a in ARMS:
        diff = D[a] - D["V92"]
        lo, hi = vt.boot(diff) if a != "V92" else (0, 0)
        L.append(f"| {a} | {vt.money(D[a].sum())} | {vt.money(D[a].min())} | {vt.money(diff.sum())} | {vt.money(lo)} … {vt.money(hi)} | "
                 f"{vt.money(diff[D.type == 'تذبذب'].sum())} | {vt.money(diff[D.type == 'اتجاه'].sum())} | {int(D['n_' + a].sum())} |")
    L.append("")


def main(out):
    os.makedirs(out, exist_ok=True)
    D, T = run()
    D.to_csv(os.path.join(out, "v9_fast_days.csv"), index=False)
    T.to_csv(os.path.join(out, "v9_fast_trades.csv"), index=False)
    disc, conf = D[D.day < vt.SPLIT], D[D.day >= vt.SPLIT]
    L = ["# تسريع أول دخول لـV9 مع حمايتي V9.2 (H-V9FAST)", "",
         "الشروط في CLAUDE.md (15/12/2026). كل الأذرع: V9.1 صيغة أ + هدف +100%، سقف 3 لكل جهة، توقف بعد أول خسارة، عقد واحد، العرض = إغلاق الدقيقة − 0.10$.", ""]
    block(disc, f"الاكتشاف {vt.H_START} → {vt.SPLIT - timedelta(days=1)}", L)
    block(conf, f"التأكيد {vt.SPLIT} → {D.day.max()}", L)
    L += ["## الحكم", ""]
    for a in ARMS[1:]:
        dd, cd = (disc[a] - disc["V92"]).sum(), conf[a] - conf["V92"]
        lo, hi = vt.boot(cd)
        ok = dd > 0 and cd.sum() > 0 and lo > 0
        L.append(f"- {a}: الاكتشاف {vt.money(dd)}، التأكيد {vt.money(cd.sum())} (فاصل 90% {vt.money(lo)} … {vt.money(hi)})، "
                 f"أسوأ يوم في التأكيد {vt.money(conf[a].min())} مقابل {vt.money(conf['V92'].min())} → **{'نجحت' if ok else 'لم تنجح'}**")
    for a in ARMS:
        x = T[T.arm == a] if len(T) else T
        if len(x):
            ft = pd.to_datetime(D["first_" + a][D["first_" + a] != ""], format="%H:%M")
            L.append(f"- {a}: صفقات {len(x)}، فوز {(x.usd > 0).mean():.0%}، متوسط أول دخول {ft.dt.hour.mean() * 60 + ft.dt.minute.mean():.0f} دقيقة من منتصف الليل "
                     f"({int((ft.dt.hour * 60 + ft.dt.minute).median()) // 60:02d}:{int((ft.dt.hour * 60 + ft.dt.minute).median()) % 60:02d} وسيطاً)")
    L += ["", "تحفظات: إشارات المحاكي تقريبية (SPY لا SPX)؛ الفحص بالدقيقة؛ نوع اليوم يُعرف بعد الإغلاق؛ تسعير c10."]
    open(os.path.join(out, "v9_fast_results.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1])
