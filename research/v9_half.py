"""H-V9HALF: بعد خروج أول صفقة خاسرة تعمل V9 بشروط مخففة للنصف (فكرة المستخدم). الشروط في CLAUDE.md (15/12/2026).

الأذرع: base = V9.1 طوال اليوم؛ SIT = لا دخول بعد أول خسارة؛ HALF = نصف العتبات؛ HALFF = نصف العتبات + مؤشرات أسرع.
الاستعمال: python v9_half.py <مجلد الإخراج>
"""
import os
import sys
from datetime import timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import v9_trail as vt  # noqa: E402
from v9_chop import trade  # noqa: E402
from v9_trail import orv  # noqa: E402

ARMS = ["base", "SIT", "HALF", "HALFF"]
H_SCORE, H_ADX, H_LADDER = 2, 7.5, orv.LADDER / 2


def htf(df, minutes, span, back):
    b = df.index.floor(f"{minutes}min")
    g = df["c"].groupby(b).last()
    a = 2 / (span + 1)
    E = g.ewm(span=span, adjust=False).mean()
    pos = pd.Index(g.index).get_indexer(b)
    e_now = E.shift(1).values[pos] * (1 - a) + a * df["c"].values
    return orv.vote(df["c"].values, e_now, E.shift(back).values[pos])


def fast_features(df):
    """نسخة أسرع بالنصف من orv.features."""
    df = df.copy()
    e = df["c"].ewm(span=10, adjust=False).mean()
    df["M5"] = orv.vote(df["c"].values, e.values, e.shift(2).values)
    df["M15"] = htf(df, 10, 10, 2)
    df["M30"] = htf(df, 15, 10, 2)
    df["adx"] = orv.adx_series(df, 7).values
    return df


def fast_score(g):
    o = float(g["o"].iloc[0])
    vw = (g["c"] * g["v"]).cumsum() / g["v"].cumsum().replace(0, np.nan)
    sess = np.sign(np.sign(g["c"] - o) + np.sign(g["c"] - vw)).astype(int)
    press = np.sign((np.sign(g["c"] - g["o"]) * g["v"]).rolling(3, min_periods=1).sum()).astype(int)
    return (g["M5"] + g["M15"] + g["M30"] + sess + press).values


def half_trades(g, score, B, d, start, held):
    """دخولات V9 بنصف الشروط بعد اللحظة start. held = مراكز مفتوحة سابقة [(جهة، وقت خروج)]."""
    pos = [(x["side"], x["xt"]) for x in held]
    ent, out = {"CALL": [], "PUT": []}, []
    C, A = g["c"].values, g["adx"].values
    for i in range(len(g)):
        ct = g.index[i] + timedelta(minutes=5)
        if ct <= start:
            continue
        if ct.time() > orv.LAST_ENTRY:
            break
        if A[i] != A[i] or A[i] < H_ADX or abs(score[i]) < H_SCORE:
            continue
        side = "CALL" if score[i] > 0 else "PUT"
        m = ct.replace(second=0, microsecond=0)
        live = [s for s, xt in pos if xt > m]
        if any(s != side for s in live):              # القيد الشرعي
            continue
        mine = ent[side]
        k = 1 if side == "CALL" else -1
        if len(mine) >= orv.CAP or (mine and k * (C[i] / mine[-1] - 1) < H_LADDER):
            continue
        tr = trade(B, d, m, side)
        if tr is None:
            continue
        mine.append(C[i])
        pos.append((side, tr["xt"]))
        out.append(tr)
    return out


def run(log=print):
    raw = orv.load()
    df, fdf = orv.features(raw), fast_features(raw)
    days = [(d, g) for d, g in orv.rth_days(df) if vt.H_START <= d <= vt.H_END]
    rows, extra = [], []
    for n_, (d, g) in enumerate(days):
        g = orv.day_frame(g)
        E_ = vt.entries(g)
        if not E_:
            continue
        try:
            B = vt.day_bars(d, float(g["o"].iloc[0]) * vt.RATIO)
        except Exception as e:  # noqa: BLE001
            log(f"{d}: تعذر جلب العقود {e}")
            continue
        base = [x for x in (trade(B, d, t.replace(second=0, microsecond=0), "CALL" if k > 0 else "PUT") for t, k in E_) if x]
        if not base:
            continue
        losses = [x["xt"] for x in base if x["usd"] < 0]
        fl = min(losses) if losses else None
        sit = [x for x in base if fl is None or x["t"] < fl]
        held = [x for x in sit if fl is not None and x["xt"] > fl]
        h = f = []
        if fl:
            h = half_trades(g, g["score"].values, B, d, fl, held)
            fg = fdf.loc[g.index]
            f = half_trades(fg, fast_score(fg), B, d, fl, held)
        typ = "اتجاه" if abs(g["c"].iloc[-1] - g["o"].iloc[0]) >= 0.5 * (g["h"].max() - g["l"].min()) else "تذبذب"
        s = lambda xs: sum(x["usd"] for x in xs)  # noqa: E731
        rows.append({"day": d, "type": typ, "loss_at": fl.strftime("%H:%M") if fl else "",
                     "base": s(base), "SIT": s(sit), "HALF": s(sit) + s(h), "HALFF": s(sit) + s(f),
                     "n_base": len(base), "n_sit": len(sit), "n_half": len(h), "n_halff": len(f)})
        extra += [{"day": d, "arm": a, "type": typ, "t": x["t"].strftime("%H:%M"), "side": x["side"], "E": x["E"], "usd": x["usd"], "why": x["why"]}
                  for a, xs in (("HALF", h), ("HALFF", f)) for x in xs]
        if n_ % 50 == 0:
            log(f"{d} | أيام {n_ + 1}/{len(days)} | أيام بصفقات {len(rows)}", flush=True)
    return pd.DataFrame(rows), pd.DataFrame(extra)


def block(D, title, L):
    L += [f"### {title} ({len(D)} يوماً)", "", "| الذراع | صافي | أسوأ يوم | فرق عن base | فاصل 90% للفرق | فرق عن SIT |", "|---|---|---|---|---|---|"]
    for a in ARMS:
        lo, hi = vt.boot(D[a] - D["base"]) if a != "base" else (0, 0)
        L.append(f"| {a} | {vt.money(D[a].sum())} | {vt.money(D[a].min())} | {vt.money((D[a] - D['base']).sum())} | "
                 f"{vt.money(lo)} … {vt.money(hi)} | {vt.money((D[a] - D['SIT']).sum())} |")
    L.append("")


def main(out):
    os.makedirs(out, exist_ok=True)
    D, T = run()
    D.to_csv(os.path.join(out, "v9_half_days.csv"), index=False)
    T.to_csv(os.path.join(out, "v9_half_trades.csv"), index=False)
    disc, conf = D[D.day < vt.SPLIT], D[D.day >= vt.SPLIT]
    ch = lambda x: x[x.type == "تذبذب"]  # noqa: E731
    tr = lambda x: x[x.type == "اتجاه"]  # noqa: E731
    L = ["# نصف الشروط بعد انعكاس أول صفقة (H-V9HALF)", "",
         "الشروط في CLAUDE.md (15/12/2026). V9.1، عقد واحد لكل دخول، العرض = إغلاق الدقيقة − 0.10$. نوع اليوم يُعرف بعد الإغلاق.", "",
         "## أيام التذبذب (الحكم)", ""]
    block(ch(disc), "الاكتشاف — تذبذب", L)
    best = max(["HALF", "HALFF"], key=lambda a: (ch(disc)[a] - ch(disc)["base"]).sum())
    block(ch(conf), "التأكيد — تذبذب", L)
    c = ch(conf)
    diff = c[best] - c["base"]
    lo, hi = vt.boot(diff)
    ok = diff.sum() > 0 and lo > 0 and c[best].min() >= c["base"].min()
    L += [f"**الحكم:** المختارة على الاكتشاف {best}. في أيام التذبذب بالتأكيد: فرق {vt.money(diff.sum())}، فاصل 90% {vt.money(lo)} … {vt.money(hi)}، "
          f"أسوأ يوم {vt.money(c[best].min())} مقابل {vt.money(c['base'].min())} → **{'نجحت' if ok else 'لم تنجح'}**.", "",
          "## أيام الاتجاه (إلزامي للعرض)", ""]
    block(tr(disc), "الاكتشاف — اتجاه", L)
    block(tr(conf), "التأكيد — اتجاه", L)
    L += ["## كل الأيام", ""]
    block(disc, "الاكتشاف — الكل", L)
    block(conf, "التأكيد — الكل", L)
    for a in ("HALF", "HALFF"):
        x = T[T.arm == a] if len(T) else T
        if len(x):
            L.append(f"- صفقات {a} الإضافية: {len(x)}، فوز {(x.usd > 0).mean():.0%}، هدف {(x.why == 'هدف').sum()}، وقف {(x.why == 'وقف').sum()}؛ "
                     f"في التذبذب {vt.money(x[x.type == 'تذبذب'].usd.sum())}، في الاتجاه {vt.money(x[x.type == 'اتجاه'].usd.sum())}")
    L += ["", "تحفظات: إشارات المحاكي تقريبية (SPY لا SPX)؛ الفحص بالدقيقة؛ تسعير c10 يقلّل ربح V9 الحقيقي؛ نوع اليوم بعد الإغلاق."]
    open(os.path.join(out, "v9_half_results.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1])
