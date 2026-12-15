"""H-V9CAP: سقف صفقات V9 في الجهة الواحدة يومياً، والانعكاس مع الإشارة (فكرة المستخدم). الشروط في CLAUDE.md (15/12/2026).

الأذرع: base = V9.1 الحالي؛ CAP2 / CAP3 = أول صفقتين / ثلاث في كل جهة يومياً؛
CAP3F = CAP3 + إغلاق كل المراكز وفتح الجهة المعاكسة عند إشارة معاكسة؛ SIT = التوقف بعد أول خسارة (مرجع).
الاستعمال: python v9_cap.py <مجلد الإخراج>
"""
import os
import sys
from datetime import timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import v9_chop as vc  # noqa: E402
import v9_trail as vt  # noqa: E402
from v9_trail import orv  # noqa: E402

ARMS = ["base", "CAP2", "CAP3", "CAP3F", "SIT"]


def first_n(E_, n):
    cnt, out = {1: 0, -1: 0}, []
    for t, d in E_:
        if cnt[d] < n:
            cnt[d] += 1
            out.append((t, d))
    return out


def entries_flip(g, cap):
    """مثل vt.entries لكن: سقف cap لكل جهة، وإشارة معاكسة والمراكز مفتوحة = انعكاس (تُغلق وتُفتح المعاكسة).
    يرجع (الدخولات [(وقت، جهة)]، أوقات الانعكاس [(وقت، الجهة الجديدة)])."""
    open_, out, flips = [], [], []
    cnt, last = {1: 0, -1: 0}, {1: None, -1: None}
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
        ct = g.index[i] + timedelta(minutes=5)
        if open_ and open_[0]["d"] != d:
            if cnt[d] >= cap:
                continue                       # لا انعكاس إن استُنفد سقف الجهة الجديدة
            flips.append((ct, d))
            open_, last[d] = [], None
        if cnt[d] >= cap or (last[d] is not None and d * (C[i] / last[d] - 1) < orv.LADDER):
            continue
        cnt[d] += 1
        last[d] = C[i]
        open_.append({"i": i, "d": d, "px": C[i]})
        out.append((ct, d))
    return out, flips


def play_until(b, t0, E, tend):
    """V9.1 بالدقيقة مع خروج إجباري عند tend (الانعكاس)."""
    fn, stop, gg, hi, last, lt, pf = vt.RULES[vc.RULE], 0.4, 0.0, 1.0, None, t0, vt.PRICES[vc.MODEL]
    for ts, r in b[b.index > t0].iterrows():
        bid = float(pf(r))
        last, lt = bid, ts
        if tend is not None and ts >= tend:
            return (bid - E) * 100, "انعكاس", ts
        if ts.time() >= vt.END:
            return (bid - E) * 100, "وقت", ts
        if bid <= E * stop:
            return (bid - E) * 100, "وقف" if stop <= 0.4 else "وقف مرفوع", ts
        if bid >= 2 * E:
            return (bid - E) * 100, "هدف", ts
        gg, hi = max(gg, bid / E - 1), max(hi, bid / E)
        stop = max(stop, fn(gg, hi))
    return ((last if last is not None else E - 2 * vt.SLIP) - E) * 100, "نهاية البيانات", lt


def trade_until(B, d, m, side, tend):
    S = vt.spot_at(B, d, m)
    pk = vt.pick(B, d, m, side, S) if S else None
    if not pk:
        return None
    usd, why, xt = play_until(B[pk[0]], m, pk[1], tend)
    return {"t": m, "side": side, "E": pk[1], "usd": usd, "why": why, "xt": xt}


def run(log=print):
    df = orv.features(orv.load())
    days = [(d, g) for d, g in orv.rth_days(df) if vt.H_START <= d <= vt.H_END]
    rows, trades = [], []
    for n_, (d, g) in enumerate(days):
        g = orv.day_frame(g)
        E_ = vt.entries(g)
        EF, flips = entries_flip(g, 3)
        if not E_ and not EF:
            continue
        try:
            B = vt.day_bars(d, float(g["o"].iloc[0]) * vt.RATIO)
        except Exception as e:  # noqa: BLE001
            log(f"{d}: تعذر جلب العقود {e}")
            continue
        m_ = lambda t: t.replace(second=0, microsecond=0)  # noqa: E731
        sd = lambda k: "CALL" if k > 0 else "PUT"  # noqa: E731
        cache = {}

        def tr(t, k):
            key = (m_(t), k)
            if key not in cache:
                cache[key] = vc.trade(B, d, m_(t), sd(k))
            return cache[key]
        base = [x for x in (tr(t, k) for t, k in E_) if x]
        if not base:
            continue
        cap2 = [x for x in (tr(t, k) for t, k in first_n(E_, 2)) if x]
        cap3 = [x for x in (tr(t, k) for t, k in first_n(E_, 3)) if x]
        capf = []
        for t, k in EF:
            nxt = next((m_(ft) for ft, fk in flips if ft > t and fk != k), None)
            x = trade_until(B, d, m_(t), sd(k), nxt)
            if x:
                capf.append(x)
        losses = [x["xt"] for x in base if x["usd"] < 0]
        fl = min(losses) if losses else None
        sit = [x for x in base if fl is None or x["t"] < fl]
        typ = "اتجاه" if abs(g["c"].iloc[-1] - g["o"].iloc[0]) >= 0.5 * (g["h"].max() - g["l"].min()) else "تذبذب"
        s = lambda xs: sum(x["usd"] for x in xs)  # noqa: E731
        rows.append({"day": d, "type": typ, "base": s(base), "CAP2": s(cap2), "CAP3": s(cap3), "CAP3F": s(capf), "SIT": s(sit),
                     "n_base": len(base), "n_CAP2": len(cap2), "n_CAP3": len(cap3), "n_CAP3F": len(capf), "n_SIT": len(sit),
                     "flips": len(flips)})
        trades += [{"day": d, "arm": a, "t": x["t"].strftime("%H:%M"), "side": x["side"], "E": x["E"], "usd": x["usd"], "why": x["why"]}
                   for a, xs in (("CAP3F", capf),) for x in xs]
        if n_ % 25 == 0:
            log(f"{d} | أيام {n_ + 1}/{len(days)} | أيام بصفقات {len(rows)}")
    return pd.DataFrame(rows), pd.DataFrame(trades)


def block(D, title, L):
    L += [f"### {title} ({len(D)} يوماً بصفقات)", "",
          "| الذراع | صافي | أسوأ يوم | فرق عن base | فاصل 90% للفرق | تذبذب: فرق | اتجاه: فرق | صفقات |", "|---|---|---|---|---|---|---|---|"]
    for a in ARMS:
        diff = D[a] - D["base"]
        lo, hi = vt.boot(diff) if a != "base" else (0, 0)
        ch, tr_ = diff[D.type == "تذبذب"].sum(), diff[D.type == "اتجاه"].sum()
        L.append(f"| {a} | {vt.money(D[a].sum())} | {vt.money(D[a].min())} | {vt.money(diff.sum())} | {vt.money(lo)} … {vt.money(hi)} | "
                 f"{vt.money(ch)} | {vt.money(tr_)} | {int(D['n_' + a].sum())} |")
    L.append("")


def main(out):
    os.makedirs(out, exist_ok=True)
    D, T = run()
    D.to_csv(os.path.join(out, "v9_cap_days.csv"), index=False)
    T.to_csv(os.path.join(out, "v9_cap_trades.csv"), index=False)
    disc, conf = D[D.day < vt.SPLIT], D[D.day >= vt.SPLIT]
    L = ["# سقف صفقات V9 في الجهة الواحدة والانعكاس (H-V9CAP)", "",
         "الشروط في CLAUDE.md (15/12/2026). V9.1 (صيغة أ + هدف +100%)، عقد واحد لكل دخول، العرض = إغلاق الدقيقة − 0.10$.", ""]
    block(disc, f"الاكتشاف {vt.H_START} → {vt.SPLIT - timedelta(days=1)}", L)
    block(conf, f"التأكيد {vt.SPLIT} → {D.day.max()}", L)
    L += ["## الحكم", ""]
    for a in ARMS[1:]:
        dd, cd = (disc[a] - disc["base"]).sum(), conf[a] - conf["base"]
        lo, hi = vt.boot(cd)
        ok = dd > 0 and cd.sum() > 0 and lo > 0
        L.append(f"- {a}: الاكتشاف {vt.money(dd)}، التأكيد {vt.money(cd.sum())} (فاصل 90% {vt.money(lo)} … {vt.money(hi)})، "
                 f"أسوأ يوم في التأكيد {vt.money(conf[a].min())} مقابل {vt.money(conf['base'].min())} → **{'نجحت' if ok else 'لم تنجح'}**")
    if len(T):
        x = T[T.arm == "CAP3F"]
        L.append(f"- صفقات CAP3F: {len(x)}، فوز {(x.usd > 0).mean():.0%}، خروج بالانعكاس {(x.why == 'انعكاس').sum()} "
                 f"(صافيها {vt.money(x[x.why == 'انعكاس'].usd.sum())})؛ أيام فيها انعكاس {(D.flips > 0).sum()}")
    L += ["", "تحفظات: إشارات المحاكي تقريبية (SPY لا SPX)؛ الفحص بالدقيقة؛ نوع اليوم يُعرف بعد الإغلاق فقط؛ تسعير c10."]
    open(os.path.join(out, "v9_cap_results.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[1])
