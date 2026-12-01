#!/usr/bin/env python3
"""H-VEHICLE (مسجّل مسبقاً في CLAUDE.md 1/12/2026): أربع إشارات × خمس أدوات بأسعار عقود SPXW حقيقية. قراءة فقط.

الجزء أ: S3 (زخم آخر نصف ساعة، Gao et al. 2018) وS4 (منطقة الضجيج، Zarattini et al. 2024) بالنقاط على 7 سنوات.
الجزء ب: S1–S4 بعقود حقيقية من Alpaca (6/2024 →) بالأدوات V0–V4.
تشغيل (الخادم، ALPACA): SPXBOT_DATA=/opt/spxbot/data python research/vehicle.py
"""
import math
import os
import pickle
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import forge as fg  # noqa: E402

DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
OUT = os.path.join(HERE, "vehicle_results.md")
CACHE = os.path.join(DATA, "vehicle_cache.pkl")
TRADES = os.path.join(DATA, "vehicle_trades.csv")
REAL_FROM = "2024-06-01"
HS, COMM = 0.015, 0.0065
M = fg.M
VEH = {"V0": "0DTE خارج المال 3–7$", "V1": "0DTE عند السعر", "V2": "0DTE داخل المال ~70ن",
       "V3": "انتهاء الغد عند السعر", "V4": "انتهاء بعد 7 أيام عند السعر"}
SIG = {"S1": "اتجاه v9 (4 أصوات، ADX≥25)", "S2": "القاعدة C (كسر نطاق 30د)", "S3": "زخم آخر نصف ساعة (Gao 2018)",
       "S4": "منطقة الضجيج (Zarattini 2024)"}


# ---------------------------------------------------------------- الإشارات → صفقات (يوم، جهة، دقيقة دخول، دقيقة خروج، نقاط صافية)
def rec_run(D, rules):
    out, pos, ctx = [], None, {"n": {}, "dirs": set(), "last_exit": -1}
    for i in range(len(D["c"])):
        if pos is not None and i > pos.i:
            x = fg.step_exit(pos, D, i)
            if x is not None:
                hrs = (D["end"][i] - D["end"][pos.i]) / 60
                out.append((pos.d, int(D["end"][pos.i]), int(D["end"][i]), pos.d * (x - pos.px) - fg.COST - fg.THETA * hrs))
                pos = None
        if pos is None and D["end"][i] < M(15, 50):
            for r in rules:
                p = r(D, i, ctx)
                if p is not None:
                    pos = p
                    ctx["n"][p.fam] = ctx["n"].get(p.fam, 0) + 1
                    break
    return out


def s3_day(D, prev):
    if prev is None:
        return []
    pc = prev["c"][-1] / prev["f"] * D["f"]            # إغلاق أمس بمقياس اليوم
    i10 = int(np.where(D["end"] == M(10, 0))[0][0])
    d = 1 if D["c"][i10] > pc else -1
    a = np.where(D["end"] == M(15, 30))[0]
    b = np.where(D["end"] == M(15, 55))[0]
    if not len(a) or not len(b):
        return []
    a, b = int(a[0]), int(b[0])
    pts = d * (D["c"][b] - D["c"][a])
    return [(d, M(15, 30), M(15, 55), pts - fg.COST - fg.THETA * 25 / 60)]


def s4_day(D, prev, sig):
    """منطقة الضجيج. sig: {دقيقة النهاية: σ}."""
    if prev is None or not sig:
        return []
    pc = prev["c"][-1] / prev["f"] * D["f"]
    O = D["O"]
    out, pos = [], None
    for i in range(len(D["c"])):
        e = int(D["end"][i])
        c = D["c"][i]
        s = sig.get(e)
        if s is None:
            continue
        up, lo = max(O, pc) * (1 + s), min(O, pc) * (1 - s)
        if pos is not None and e >= M(15, 55):
            d, ei, ep = pos
            out.append((d, ei, e, d * (c - ep) - fg.COST - fg.THETA * (e - ei) / 60))
            pos = None
            break
        if e % 30 != 0 or e < M(10, 0) or e > M(15, 30):
            continue
        if pos is not None:
            d, ei, ep = pos
            stop = max(up, D["vw"][i]) if d > 0 else min(lo, D["vw"][i])
            if d * (c - stop) < 0:
                out.append((d, ei, e, d * (c - ep) - fg.COST - fg.THETA * (e - ei) / 60))
                pos = None
        if pos is None:
            d = 1 if c > up else (-1 if c < lo else 0)
            if d:
                pos = (d, e, c)
    return out


def sigma_table(days):
    """σ لكل يوم ودقيقة = متوسط |c/O − 1| في الدقيقة نفسها آخر 14 يوماً (قبل اليوم)."""
    rows = [{int(e): abs(c / D["O"] - 1) for e, c in zip(D["end"], D["c"])} for D in days]
    df = pd.DataFrame(rows)
    roll = df.shift(1).rolling(14, min_periods=14).mean()
    return [{k: v for k, v in r.items() if v == v} for r in roll.to_dict("records")]


def all_trades(days):
    s1 = fg.f1(4, 25, (M(9, 45), M(15, 0)), 2, (14, 34, None))
    s2 = fg.f2(0, M(15, 0), "fix", "eod")
    sig = sigma_table(days)
    T = []
    for k, D in enumerate(days):
        prev = days[k - 1] if k else None
        for name, tr in (("S1", rec_run(D, [s1])), ("S2", rec_run(D, [s2])), ("S3", s3_day(D, prev)), ("S4", s4_day(D, prev, sig[k]))):
            for d, a, b, pts in tr:
                T.append({"sig": name, "day": D["day"], "d": d, "a": a, "b": b, "pts": pts, "k": k})
    return pd.DataFrame(T)


# ---------------------------------------------------------------- الأسعار الحقيقية
def spx_ratio():
    import yfinance as yf
    x = yf.download(["^GSPC", "SPY"], start="2024-05-01", interval="1d", progress=False, auto_adjust=False)["Close"].dropna()
    r = x["^GSPC"] / x["SPY"]
    return {d.strftime("%Y-%m-%d"): float(v) for d, v in r.items()}


def occ(exp, side, K):
    return f"SPXW{exp.strftime('%y%m%d')}{'C' if side > 0 else 'P'}{int(round(K * 1000)):08d}"


def plan_symbols(t, days, ratio):
    """لكل صفقة: الرموز المطلوبة لكل أداة."""
    D = days[t.k]
    ia = int(np.where(D["end"] == t.a)[0][0])
    spy = D["c"][ia] / D["f"]
    S = spy * ratio[t.day]
    d = t.d
    day = date.fromisoformat(t.day)
    nxt = date.fromisoformat(days[t.k + 1]["day"]) if t.k + 1 < len(days) else day + timedelta(days=1)
    wk = day + timedelta(days=7)
    atm = round(S / 5) * 5
    v = {"V1": [occ(day, d, atm)], "V2": [occ(day, d, atm - d * 70)], "V3": [occ(nxt, d, atm)], "V4": [occ(wk, d, atm)],
         "V0": [occ(day, d, atm + d * k) for k in range(15, 105, 5)]}
    return S, v


def ny(day, minute):
    h, m = divmod(minute, 60)
    return pd.Timestamp(f"{day} {h:02d}:{m:02d}", tz="America/New_York")


def px_at(b, t, after=True):
    if b is None or b.empty:
        return None
    if after:
        x = b[(b.index >= t) & (b.index <= t + pd.Timedelta(minutes=10))]
        return float(x["o"].iloc[0]) if len(x) else None
    x = b[(b.index >= t) & (b.index <= t + pd.Timedelta(minutes=5))]
    if len(x):
        return float(x["o"].iloc[0])
    x = b[(b.index < t) & (b.index >= t - pd.Timedelta(minutes=15))]
    return float(x["c"].iloc[-1]) if len(x) else None


def fetch_all(plans):
    from stocks_contract_replay import fetch_bars
    cache = pickle.load(open(CACHE, "rb")) if os.path.exists(CACHE) else {}
    by_day = {}
    for day, syms in plans:
        by_day.setdefault(day, set()).update(syms)
    for n, (day, syms) in enumerate(sorted(by_day.items())):
        need = [s for s in syms if s not in cache]
        if not need:
            continue
        a, b = ny(day, M(9, 30)).tz_convert("UTC").isoformat(), ny(day, M(16, 5)).tz_convert("UTC").isoformat()
        try:
            got = fetch_bars(need, a, b)
        except Exception as e:  # noqa: BLE001
            print("فشل", day, type(e).__name__)
            continue
        for s in need:
            cache[s] = got.get(s)
        if n % 25 == 0:
            pickle.dump(cache, open(CACHE, "wb"))
            print("جلب", day, len(cache), flush=True)
    pickle.dump(cache, open(CACHE, "wb"))
    return cache


def ret(pe, px):
    cost = pe * (1 + HS) + COMM
    return (px * (1 - HS) - COMM - cost) / cost


def price_trades(T, days, ratio, cache):
    rows = []
    for t in T.itertuples():
        S, v = plan_symbols(t, days, ratio)
        ta, tb = ny(t.day, t.a), ny(t.day, t.b)
        for veh, syms in v.items():
            if veh == "V0":
                pick = None
                for s in syms:
                    pe = px_at(cache.get(s), ta)
                    if pe is not None and 3.0 <= pe * (1 + HS) <= 7.0:
                        pick = (s, pe)
                        break
                if pick is None:
                    continue
                s, pe = pick
            else:
                s = syms[0]
                pe = px_at(cache.get(s), ta)
                if pe is None or pe <= 0.2:
                    continue
            px = px_at(cache.get(s), tb, after=False)
            if px is None:
                continue
            rows.append({"sig": t.sig, "veh": veh, "day": t.day, "d": t.d, "sym": s, "entry": pe, "exit": px, "r": ret(pe, px)})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- التقرير
def pstats(p):
    p = np.asarray(p, float)
    g, b = p[p > 0].sum(), -p[p < 0].sum()
    return len(p), p.sum(), p.mean() if len(p) else 0, (g / b if b else 9.99), (p > 0).mean() if len(p) else 0


def main():
    days = fg.build_days()
    T = all_trades(days)
    L = ["# H-VEHICLE: الإشارات × الأدوات بأسعار حقيقية — نتائج آلية", "",
         f"- {len(days)} يوماً ({days[0]['day']}…{days[-1]['day']}). الجزء أ بالنقاط بعد خصم {fg.COST:g} نقطة و{fg.THETA:g}/ساعة.", "",
         "## الجزء أ: الإشارات بالنقاط (تدريب ≤2023، تحقق 2024، اختبار 2025→)", "",
         "| الإشارة | المرحلة | صفقات | الصافي | متوسط | عامل الربح | رابحة | المتوسط الخام (بلا تكلفة) |", "|---|---|---|---|---|---|---|---|"]
    for s in SIG:
        x = T[T.sig == s]
        for lab, m in (("تدريب", x.day <= fg.TRAIN_END), ("تحقق", (x.day > fg.TRAIN_END) & (x.day <= fg.VAL_END)), ("اختبار", x.day > fg.VAL_END)):
            y = x[m]
            n, net, avg, pf, win = pstats(y.pts)
            hrs = (y.b - y.a) / 60
            gross = (y.pts + fg.COST + fg.THETA * hrs).mean() if n else 0
            L.append(f"| {s} {SIG[s]} | {lab} | {n} | {net:+,.0f} | {avg:+.2f} | {pf:.2f} | {win:.0%} | {gross:+.2f} |")
    # الجزء ب
    ratio = spx_ratio()
    R = T[(T.day >= REAL_FROM) & T.day.isin(ratio.keys())].reset_index(drop=True)
    plans = []
    for t in R.itertuples():
        _, v = plan_symbols(t, days, ratio)
        plans.append((t.day, [s for ss in v.values() for s in ss]))
    cache = fetch_all(plans)
    P = price_trades(R, days, ratio, cache)
    P.to_csv(TRADES, index=False)
    L += ["", f"## الجزء ب: أسعار SPXW حقيقية ({REAL_FROM} → {R.day.max()})، العائد على قسط ثابت لكل صفقة", "",
          f"- صفقات الإشارات في الفترة: " + "، ".join(f"{s} {int((R.sig == s).sum())}" for s in SIG) + ". الصفقة بلا شموع حقيقية تُحذف من أداتها فقط.", "",
          "| الإشارة | الأداة | صفقات | مجموع العوائد | متوسط الصفقة | عامل الربح | رابحة | 6/2024–2025 | 2026 | قوية؟ |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    strong = []
    for s in SIG:
        for veh in VEH:
            x = P[(P.sig == s) & (P.veh == veh)]
            n, net, avg, pf, win = pstats(x.r)
            h1, h2 = x[x.day < "2026"].r.sum(), x[x.day >= "2026"].r.sum()
            ok = n >= 60 and net > 0 and pf >= 1.2 and h1 > 0 and h2 > 0
            if ok:
                strong.append((s, veh, net))
            L.append(f"| {s} | {veh} {VEH[veh]} | {n} | {net * 100:+,.0f}% | {avg * 100:+.1f}% | {pf:.2f} | {win:.0%} | "
                     f"{h1 * 100:+,.0f}% | {h2 * 100:+,.0f}% | {'✅' if ok else '❌'} |")
    L += ["", "## الحكم المسجّل مسبقاً", ""]
    if strong:
        L.append("قوية (تذهب ظلاً حياً، لا اعتماد مباشر؛ 20 تركيبة = خطر اختيار متعدد): "
                 + "، ".join(f"**{s}×{v}** ({n * 100:+,.0f}%)" for s, v, n in sorted(strong, key=lambda z: -z[2])))
    else:
        L.append("**لا تركيبة قوية** ❌")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
