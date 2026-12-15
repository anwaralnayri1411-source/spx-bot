"""H-V9RESUME: توقف بعد كل خسارة ثم استئناف (وقت / كسر المدى / كسر + نصف الشروط). الشروط في CLAUDE.md (14/12/2026).

الاستعمال: python v9_resume.py <مجلد الإخراج>
"""
import os
import sys
from datetime import timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import v9_trail as vt  # noqa: E402
from v9_chop import trade  # noqa: E402
from v9_half import H_ADX, H_LADDER, H_SCORE  # noqa: E402
from v9_trail import orv  # noqa: E402

METHODS = ["T30", "T60", "BRK", "BRKH"]
ARMS = ["base", "SIT"] + METHODS


def sim_day(g, E_, B, d, method):
    """قائمة صفقات اليوم بالطريقة method."""
    sig = {t.replace(second=0, microsecond=0): ("CALL" if k > 0 else "PUT") for t, k in E_}
    C, H, L, S, A = g["c"].values, g["h"].values, g["l"].values, g["score"].values, g["adx"].values
    closes = [g.index[i] + timedelta(minutes=5) for i in range(len(g))]
    taken, seen = [], set()
    paused, until, hi, lo, mode, hent = False, None, None, None, "normal", {"CALL": [], "PUT": []}

    def take(m, side, px):
        live = [x["side"] for x in taken if x["xt"] > m]
        if any(s != side for s in live):              # القيد الشرعي
            return
        tr = trade(B, d, m, side)
        if tr:
            taken.append(tr)
            if mode == "half":
                hent[side].append(px)

    for i, ct in enumerate(closes):
        m = ct.replace(second=0, microsecond=0)
        for j, x in enumerate(taken):                 # خسارة جديدة أُغلقت ← توقف
            if j not in seen and x["xt"] <= m and x["usd"] < 0:
                seen.add(j)
                paused, mode = True, "normal"
                if method.startswith("T"):
                    until = x["xt"] + timedelta(minutes=int(method[1:]))
                else:
                    k = [n for n, c in enumerate(closes) if c <= x["xt"]]
                    k = (k[-1] + 1) if k else 1
                    hi, lo = H[:k].max(), L[:k].min()
        if ct.time() > orv.LAST_ENTRY:
            break
        if paused:
            if method.startswith("T"):
                if m < until:
                    continue
                paused = False
            else:
                side = "CALL" if C[i] > hi else "PUT" if C[i] < lo else None
                if side is None:
                    continue
                paused = False
                if method == "BRKH":
                    mode, hent = "half", {"CALL": [], "PUT": []}
                take(m, side, C[i])
                continue
        if mode == "normal":
            side = sig.get(m)
        else:
            side = None
            if A[i] == A[i] and A[i] >= H_ADX and abs(S[i]) >= H_SCORE:
                side = "CALL" if S[i] > 0 else "PUT"
                k = 1 if side == "CALL" else -1
                mine = hent[side]
                if len(mine) >= orv.CAP or (mine and k * (C[i] / mine[-1] - 1) < H_LADDER):
                    side = None
        if side:
            take(m, side, C[i])
    return taken


def run(log=print):
    df = orv.features(orv.load())
    days = [(d, g) for d, g in orv.rth_days(df) if vt.H_START <= d <= vt.H_END]
    rows = []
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
        typ = "اتجاه" if abs(g["c"].iloc[-1] - g["o"].iloc[0]) >= 0.5 * (g["h"].max() - g["l"].min()) else "تذبذب"
        r = {"day": d, "type": typ, "base": sum(x["usd"] for x in base), "SIT": sum(x["usd"] for x in sit),
             "n_base": len(base), "n_SIT": len(sit)}
        for mt in METHODS:
            xs = sim_day(g, E_, B, d, mt)
            r[mt], r["n_" + mt] = sum(x["usd"] for x in xs), len(xs)
        rows.append(r)
        if n_ % 50 == 0:
            log(f"{d} | أيام {n_ + 1}/{len(days)}", flush=True)
    return pd.DataFrame(rows)


def block(D, title, L):
    L += [f"### {title} ({len(D)} يوماً)", "", "| الذراع | صافي | أسوأ يوم | صفقات | فرق عن base | فرق عن SIT | فاصل 90% للفرق عن SIT |",
          "|---|---|---|---|---|---|---|"]
    for a in ARMS:
        lo, hi = vt.boot(D[a] - D["SIT"]) if a not in ("base", "SIT") else (0, 0)
        L.append(f"| {a} | {vt.money(D[a].sum())} | {vt.money(D[a].min())} | {int(D['n_' + a].sum())} | {vt.money((D[a] - D['base']).sum())} | "
                 f"{vt.money((D[a] - D['SIT']).sum())} | {vt.money(lo)} … {vt.money(hi)} |")
    L.append("")


def main(out):
    os.makedirs(out, exist_ok=True)
    D = run()
    D.to_csv(os.path.join(out, "v9_resume_days.csv"), index=False)
    disc, conf = D[D.day < vt.SPLIT], D[D.day >= vt.SPLIT]
    L = ["# التوقف ثم إعادة الحساب (H-V9RESUME)", "",
         "الشروط في CLAUDE.md (14/12/2026). V9.1، عقد واحد لكل دخول، العرض = إغلاق الدقيقة − 0.10$.", ""]
    block(disc, "الاكتشاف — كل الأيام", L)
    best = max(METHODS, key=lambda a: disc[a].sum())
    block(conf, "التأكيد — كل الأيام", L)
    ds, db = conf[best] - conf["SIT"], conf[best] - conf["base"]
    lo, hi = vt.boot(ds)
    ok = ds.sum() > 0 and lo > 0 and db.sum() > 0 and conf[best].min() >= conf["base"].min()
    L += [f"**الحكم:** المختارة على الاكتشاف {best}. في التأكيد: عن SIT {vt.money(ds.sum())} (فاصل 90% {vt.money(lo)} … {vt.money(hi)})، "
          f"عن base {vt.money(db.sum())}، أسوأ يوم {vt.money(conf[best].min())} مقابل {vt.money(conf['base'].min())} → **{'نجحت' if ok else 'لم تنجح'}**.", ""]
    for typ in ("تذبذب", "اتجاه"):
        block(disc[disc.type == typ], f"الاكتشاف — {typ}", L)
        block(conf[conf.type == typ], f"التأكيد — {typ}", L)
    L += ["تحفظات: إشارات المحاكي تقريبية (SPY لا SPX)؛ الفحص بالدقيقة؛ تسعير c10 يقلّل ربح V9 الحقيقي؛ دخولات V9 بعد الاستئناف من قائمة اليوم الكاملة."]
    open(os.path.join(out, "v9_resume_results.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1])
