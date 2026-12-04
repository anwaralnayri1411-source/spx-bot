#!/usr/bin/env python3
"""فك طريقة دخول MGT (H-MGTSECRET، مسجّل مسبقاً في CLAUDE.md 5/12/2026). قراءة فقط.

المرحلة 1 (collect، على الخادم): لكل صفقة SPXW لهم: وقت الدخول من شموع العقد بالدقيقة، وحالة السوق عنده،
و10 لحظات ضابطة عشوائية من اليوم نفسه والجلسة نفسها والجهة نفسها → SPXBOT_DATA/mgt_secret_rows.csv.
المرحلة 2 (analyze): الفروق، وقواعد الجهة، وأفضل قاعدة بشرطين (تدريب 70% من الأيام، اختبار الباقي) →
research/mgt_secret_results.md.
تشغيل: SPXBOT_DATA=/opt/spxbot/data python research/mgt_secret.py collect|analyze
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mgt_reverse as mr  # noqa: E402

NY, UTC = mr.NY, mr.UTC
DATA = mr.DATA
ROWS = os.path.join(DATA, "mgt_secret_rows.csv")
OUT = os.path.join(HERE, "mgt_secret_results.md")
FLOW = os.path.join(mr.ROOT, "spx_flow_log.csv")
N_CTRL = 10
MURREY = 156.25 / 16
RNG = np.random.default_rng(7)


# ====================== الجلب ======================
def _alp(url):
    req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": os.getenv("ALPACA_KEY", "").strip(),
                                               "APCA-API-SECRET-KEY": os.getenv("ALPACA_SECRET", "").strip()})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def opt_bars(syms, day):
    """شموع العقود بالدقيقة من 20:00 الليلة السابقة حتى 16:15."""
    a = datetime.fromisoformat(day).replace(tzinfo=NY)
    start, end = (a - timedelta(hours=4)).astimezone(UTC).isoformat(), (a + timedelta(hours=16, minutes=15)).astimezone(UTC).isoformat()
    out = {}
    syms = list(dict.fromkeys(syms))
    for i in range(0, len(syms), 25):
        page = None
        while True:
            q = {"symbols": ",".join(syms[i:i + 25]), "timeframe": "1Min", "start": start, "end": end, "limit": 10000}
            if page:
                q["page_token"] = page
            j = _alp("https://data.alpaca.markets/v1beta1/options/bars?" + urllib.parse.urlencode(q))
            for s, bb in (j.get("bars") or {}).items():
                df = pd.DataFrame(bb)
                df.index = pd.to_datetime(df["t"]).dt.tz_convert(NY)
                out[s] = pd.concat([out.get(s, pd.DataFrame()), df[["o", "h", "l", "c", "v"]].astype(float)])
            page = j.get("next_page_token")
            if not page:
                break
    return {k: v[~v.index.duplicated()].sort_index() for k, v in out.items()}


def spy_1m(day):
    """SPY بالدقيقة (IEX) 04:00–20:00 لليوم واليوم السابق."""
    a = datetime.fromisoformat(day).replace(tzinfo=NY)
    q = {"timeframe": "1Min", "start": (a - timedelta(days=4)).astimezone(UTC).isoformat(),
         "end": (a + timedelta(hours=20)).astimezone(UTC).isoformat(), "limit": 10000, "feed": "iex", "adjustment": "raw"}
    rows, page = [], None
    while True:
        if page:
            q["page_token"] = page
        j = _alp("https://data.alpaca.markets/v2/stocks/SPY/bars?" + urllib.parse.urlencode(q))
        rows += j.get("bars") or []
        page = j.get("next_page_token")
        if not page:
            break
    df = pd.DataFrame(rows)
    df.index = pd.to_datetime(df["t"]).dt.tz_convert(NY)
    return df[["o", "h", "l", "c", "v"]].astype(float).sort_index()


def load_es():
    import yfinance as yf
    es = yf.Ticker("ES=F").history(period="60d", interval="5m", auto_adjust=False)[["Open", "High", "Low", "Close"]]
    es.index = es.index.tz_convert(NY)
    es.columns = ["o", "h", "l", "c"]
    spx = yf.Ticker("^GSPC").history(period="60d", interval="5m", auto_adjust=False)[["Close"]]
    spx.index = spx.index.tz_convert(NY)
    return es, spx["Close"]


def load_flow():
    try:
        f = pd.read_csv(FLOW)
    except Exception:  # noqa: BLE001
        return None
    f.index = pd.to_datetime(f["date"] + " " + f["time"]).dt.tz_localize(NY)
    return f.sort_index()


# ====================== وقت الدخول ======================
def window(b, entry, peak):
    """دقائق يقع فيها سعر الدخول ثم تبلغ القمة بعدها."""
    lo, hi = b["l"].values, b["h"].values
    hi_after = np.maximum.accumulate(hi[::-1])[::-1]
    tol = max(mr.PX_TOL * entry, 0.05)
    return [b.index[i] for i in range(len(b)) if lo[i] - tol <= entry <= hi[i] + tol and abs(hi_after[i] / peak - 1) <= mr.PEAK_TOL]


def session_of(t):
    hm = t.strftime("%H:%M")
    return "rth" if "09:30" <= hm < "16:00" else ("pre" if "04:00" <= hm < "09:30" else "night")


# ====================== حالة السوق ======================
def _ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def _rsi(c, n=14):
    return mr.rsi(c, n)


def _adx(df, n=14):
    h, l, c = df["h"], df["l"], df["c"]
    up, dn = h.diff(), -l.diff()
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    ndm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / n).mean()
    pdi = 100 * pd.Series(pdm, index=df.index).ewm(alpha=1 / n).mean() / atr
    ndi = 100 * pd.Series(ndm, index=df.index).ewm(alpha=1 / n).mean() / atr
    dx = 100 * (pdi - ndi).abs() / (pdi + ndi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n).mean(), pdi - ndi


def state(t, sgn, es, spx5, spy, flow, prev_close_es):
    """حالة السوق عند t من بيانات منتهية قبله. sgn=+1 للكول و−1 للبوت: القيمة الموجبة = في اتجاه الصفقة."""
    f = {}
    e = es[es.index + pd.Timedelta(minutes=5) <= t]
    if len(e) < 40:
        return f
    c = e["c"]
    px = float(c.iloc[-1])
    for m in (5, 15, 30, 60):
        k = m // 5
        f[f"mom{m}"] = sgn * (px / float(c.iloc[-1 - k]) - 1) * 100
    if prev_close_es:
        f["es_from_close"] = sgn * (px / prev_close_es - 1) * 100
    rs = _rsi(c).iloc[-1]
    f["rsi_dir"] = sgn * (rs - 50)
    adx, di = _adx(e)
    f["adx"] = float(adx.iloc[-1])
    f["di_dir"] = sgn * float(di.iloc[-1])
    vote = 0
    for rule in ("5min", "15min", "30min"):
        r = e["c"].resample(rule, label="right", closed="right").last().dropna()
        if len(r) > 21:
            vote += 1 if r.iloc[-1] > _ema(r, 20).iloc[-1] else -1
    f["vote_dir"] = sgn * vote
    # SPX المكافئ: ES − الفرق الأساسي (آخر إغلاق 16:00 لـSPX)
    s_prev = spx5[spx5.index < t.normalize() + pd.Timedelta(hours=16)]
    basis = np.nan
    if len(s_prev):
        ts = s_prev.index[-1]
        ee = es[es.index <= ts]
        if len(ee):
            basis = float(ee["c"].iloc[-1]) - float(s_prev.iloc[-1])
    if not np.isnan(basis):
        S = px - basis
        f["S"] = S
        pos = (S / MURREY) % 1
        f["murrey_dist"] = min(pos, 1 - pos) * MURREY                 # نقاط عن أقرب خط 1/16
        f["murrey_side"] = sgn * ((pos - 0.5) * 2)                     # +: السعر عبر الخط في اتجاه الصفقة
    # RTH: VWAP ومدى اليوم ونطاق أول 30د (من SPY)
    if spy is not None and session_of(t) == "rth":
        d = spy[(spy.index.date == t.date()) & (spy.index.strftime("%H:%M") >= "09:30") & (spy.index + pd.Timedelta(minutes=1) <= t)]
        if len(d) >= 5:
            p = float(d["c"].iloc[-1])
            vw = float((d["c"] * d["v"]).sum() / max(d["v"].sum(), 1))
            hi, lo = float(d["h"].max()), float(d["l"].min())
            f["vwap_dist"] = sgn * (p / vw - 1) * 100
            f["range_pos"] = ((p - lo) / (hi - lo) if hi > lo else 0.5)
            f["range_pos_dir"] = f["range_pos"] if sgn > 0 else 1 - f["range_pos"]   # 1 = عند الطرف في اتجاه الصفقة
            f["from_open"] = sgn * (p / float(d["o"].iloc[0]) - 1) * 100
            orb = d[d.index.strftime("%H:%M") < "10:00"]
            if len(orb) >= 25 and t.strftime("%H:%M") >= "10:00":
                oh, ol = float(orb["h"].max()), float(orb["l"].min())
                f["orb_break_dir"] = sgn * (1 if p > oh else (-1 if p < ol else 0))
            f["mins_from_open"] = (t - t.normalize() - pd.Timedelta(hours=9, minutes=30)).total_seconds() / 60
    if flow is not None and session_of(t) == "rth":
        x = flow[(flow.index <= t) & (flow.index >= t - pd.Timedelta(minutes=15))]
        if len(x):
            r = x.iloc[-1]
            cp, pp = float(r["call_prem"] or 0), float(r["put_prem"] or 0)
            if cp + pp > 0:
                f["prem_dir"] = sgn * ((cp - pp) / (cp + pp))
            f["net_delta_dir"] = sgn * np.sign(float(r["net_delta"] or 0))
            f["gex_pos"] = 1.0 if float(r["net_gex_m"] or 0) > 0 else 0.0
            sp = float(r["spot"])
            if r["flip"] == r["flip"]:
                f["flip_dir"] = sgn * (sp - float(r["flip"]))
            f["to_call_wall"] = float(r["call_wall"]) - sp
            f["to_put_wall"] = sp - float(r["put_wall"])
    return f


# ====================== المرحلة 1 ======================
def collect():
    trades = mr.parse_trades()
    trades = trades[trades["day"] >= "2026-10-14"]
    es, spx5 = load_es()
    flow = load_flow()
    recs = pd.read_csv(mr.RECS, dtype=str, keep_default_na=False)
    known = {(r.date_ny, r.contract.split()[1], r.contract.split()[2], r.entry): r.time_ny for r in recs.itertuples()
             if r.time_ny and r.contract.startswith("SPXW ")}
    rows = []
    for day, g in trades.groupby("day"):
        try:
            bars = opt_bars([mr.occ(day, r.side, r.strike) for r in g.itertuples()], day)
            spy = spy_1m(day)
        except Exception as e:  # noqa: BLE001
            print("فشل الجلب", day, type(e).__name__, e, flush=True)
            continue
        d0 = pd.Timestamp(day, tz=NY)
        pc = es[es.index <= d0 - pd.Timedelta(hours=8)]                  # إغلاق ES 16:00 لليوم السابق تقريباً
        prev_close_es = float(pc["c"].iloc[-1]) if len(pc) else None
        for r in g.itertuples():
            b = bars.get(mr.occ(day, r.side, r.strike))
            base = {"day": day, "side": r.side, "strike": r.strike, "entry": r.entry, "peak": r.peak}
            kt = known.get((day, str(int(r.strike)), r.side, f"{r.entry:.2f}")) or known.get((day, str(int(r.strike)), r.side, str(r.entry)))
            if b is None or b.empty:
                rows.append(dict(base, kind="entry", ok=0))
                continue
            w = window(b, r.entry, r.peak)
            if not w:
                rows.append(dict(base, kind="entry", ok=0))
                continue
            picks = {"early": w[0], "mid": w[len(w) // 2], "late": w[-1]}
            sgn = 1 if r.side == "CALL" else -1
            for tag, t0 in picks.items():
                row = dict(base, kind="entry", ok=1, pick=tag, t=t0.isoformat(), sess=session_of(t0), n_win=len(w),
                           known=kt or "")
                row.update(state(t0, sgn, es, spx5, spy, flow, prev_close_es))
                if "S" in row:
                    row["otm_pts"] = sgn * (r.strike - row["S"])
                rows.append(row)
            # الضابطة: لحظات عشوائية من الجلسة نفسها (بحسب الدخول المبكر)
            sess = session_of(w[0])
            lo_hm, hi_hm = {"rth": ("09:35", "15:50"), "pre": ("04:00", "09:29"), "night": ("20:15", "23:59")}[sess]
            dd = d0 - pd.Timedelta(days=1) if sess == "night" else d0
            a, z = pd.Timestamp(f"{dd.date()} {lo_hm}", tz=NY), pd.Timestamp(f"{dd.date()} {hi_hm}", tz=NY)
            for _ in range(N_CTRL):
                tc = a + pd.Timedelta(minutes=int(RNG.integers(0, max(int((z - a).total_seconds() // 60), 1))))
                row = dict(base, kind="ctrl", ok=1, pick="ctrl", t=tc.isoformat(), sess=sess)
                row.update(state(tc, sgn, es, spx5, spy, flow, prev_close_es))
                rows.append(row)
        print(day, len(g), flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(ROWS, index=False)
    print("rows", len(df), ROWS)
    return df


# ====================== المرحلة 2 ======================
FEATS = ["mom5", "mom15", "mom30", "mom60", "es_from_close", "rsi_dir", "adx", "di_dir", "vote_dir", "murrey_dist", "murrey_side",
         "vwap_dist", "range_pos_dir", "from_open", "orb_break_dir", "mins_from_open", "prem_dir", "net_delta_dir", "gex_pos",
         "flip_dir", "otm_pts"]


def _hm(s):
    return pd.to_datetime(s.str[:19]).dt.strftime("%H:%M")


def analyze():
    df = pd.read_csv(ROWS)
    L = ["# فك طريقة دخول MGT (H-MGTSECRET)", "", f"المصدر: `research/mgt_secret.py`، {datetime.now():%Y-%m-%d}. قراءة فقط؛ حساب الأرباح خارج السؤال.", ""]
    ent = df[(df.kind == "entry") & (df.ok == 1)]
    n_all = df[df.kind == "entry"].drop_duplicates(["day", "side", "strike", "entry", "peak"]).shape[0]
    L += [f"- صفقات: {n_all}، وُجد لها وقت دخول من شموع العقد: {ent.drop_duplicates(['day','side','strike','entry','peak']).shape[0]}.", ""]
    # 1) أي اختيار للوقت يطابق الأوقات المعلنة
    k = ent[ent["known"].fillna("") != ""].copy()
    best = "early"
    if len(k):
        def kt(r):
            hm = str(r["known"])[:5]
            d = pd.Timestamp(r["day"]) - pd.Timedelta(days=1 if "(" in str(r["known"]) else 0)
            return pd.Timestamp(f"{d.date()} {hm}", tz=NY)
        k["err"] = k.apply(lambda r: abs((pd.Timestamp(r["t"]).tz_convert(NY) - kt(r)).total_seconds() / 60), axis=1)
        e = k.groupby("pick")["err"].median()
        best = e.idxmin()
        L += ["## 1) وقت الدخول", f"على {k.drop_duplicates(['day','strike','side']).shape[0]} صفقة بوقت معلن، وسيط الخطأ بالدقائق: "
              + "، ".join(f"{p} {v:.0f}" for p, v in e.items()) + f". المعتمد: **{best}**.", ""]
    E = ent[ent.pick == best].copy()
    C = df[df.kind == "ctrl"].copy()
    L += ["## 2) متى يدخلون (الجلسة والساعة)", ""]
    E["hm"] = _hm(E["t"])
    L.append("| الجلسة | الصفقات | النسبة |")
    L.append("|---|---|---|")
    for s, n in E["sess"].value_counts().items():
        L.append(f"| {s} | {n} | {n / len(E):.0%} |")
    rth = E[E.sess == "rth"]
    if len(rth):
        hrs = pd.to_datetime(rth["t"].str[:19]).dt.hour.value_counts().sort_index()
        L += ["", "الجلسة الرسمية حسب الساعة: " + "، ".join(f"{h}:00 → {n}" for h, n in hrs.items()), ""]
    # 3) الفروق بين الدخول والضابطة
    L += ["## 3) حالة السوق عند دخولهم مقابل لحظات عشوائية (موجب = في اتجاه الصفقة)", "",
          "| العامل | وسيط دخولهم | وسيط الضابطة | الفرق المعياري | دخولهم فوق وسيط الضابطة | العدد |", "|---|---|---|---|---|---|"]
    eff = []
    for f in FEATS:
        if f not in E or f not in C:
            continue
        a, b = E[f].dropna(), C[f].dropna()
        if len(a) < 15 or len(b) < 30:
            continue
        sd = b.std() or 1
        d = (a.mean() - b.mean()) / sd
        above = (a > b.median()).mean()
        eff.append((abs(d), f, a.median(), b.median(), d, above, len(a)))
    for _, f, am, bm, d, ab, n in sorted(eff, reverse=True):
        L.append(f"| {f} | {am:.3g} | {bm:.3g} | {d:+.2f} | {ab:.0%} | {n} |")
    L.append("")
    # 4) قواعد الجهة: هل تحدد جهتهم؟
    L += ["## 4) ما الذي يحدد الجهة (CALL أو PUT)؟", "نسبة الصفقات التي تكون فيها الإشارة في اتجاه صفقتهم (50% = لا علاقة):", ""]
    for f in ("mom15", "mom30", "mom60", "es_from_close", "vote_dir", "di_dir", "vwap_dist", "from_open", "prem_dir", "net_delta_dir", "murrey_side"):
        if f in E:
            a = E[f].dropna()
            a = a[a != 0]
            if len(a) >= 15:
                L.append(f"- {f}: {(a > 0).mean():.0%} (عدد {len(a)})")
    L.append("")
    # 5) أفضل قاعدة بشرطين (تدريب/اختبار بالأيام)
    days = sorted(E["day"].unique())
    cut = days[int(len(days) * 0.7)] if len(days) > 3 else days[-1]
    tr_e, te_e = E[E.day < cut], E[E.day >= cut]
    tr_c, te_c = C[C.day < cut], C[C.day >= cut]
    cands = [f for _, f, *_ in sorted(eff, reverse=True)[:10]]
    best_rule, best_score = None, -1
    for i, f1 in enumerate(cands):
        for f2 in cands[i:]:
            for q1 in (0.3, 0.5, 0.7):
                for q2 in (0.3, 0.5, 0.7):
                    t1, t2 = tr_c[f1].quantile(q1), tr_c[f2].quantile(q2)
                    for s1 in (1, -1):
                        for s2 in (1, -1):
                            def hit(x, f1=f1, f2=f2, t1=t1, t2=t2, s1=s1, s2=s2):
                                return (s1 * (x[f1] - t1) > 0) & (s2 * (x[f2] - t2) > 0)
                            rec, fpr = hit(tr_e).mean(), hit(tr_c).mean()
                            score = rec - fpr
                            if score > best_score:
                                best_score, best_rule = score, (f1, s1, t1, f2, s2, t2, rec, fpr, hit)
    if best_rule:
        f1, s1, t1, f2, s2, t2, rec, fpr, hit = best_rule
        rec_te, fpr_te = hit(te_e).mean() if len(te_e) else np.nan, hit(te_c).mean() if len(te_c) else np.nan
        op = lambda s: ">" if s > 0 else "<"  # noqa: E731
        L += ["## 5) أفضل قاعدة بشرطين (تدريب قبل " + cut + "، اختبار من " + cut + ")",
              f"**{f1} {op(s1)} {t1:.3g} و{f2} {op(s2)} {t2:.3g}**",
              f"- التدريب: تلتقط {rec:.0%} من دخولهم، وتنطلق في {fpr:.0%} من اللحظات العشوائية.",
              f"- الاختبار: تلتقط {rec_te:.0%} من دخولهم، وتنطلق في {fpr_te:.0%} من اللحظات العشوائية.",
              "- المعيار المسجّل (≥60% من الدخولات، وإشارات لا تزيد عن ضعف دخولهم) يحتاج فحصاً على كل دقائق أيام الاختبار؛ "
              "نسبة الانطلاق العشوائي أعلاه تقديره: إن انطلقت القاعدة في نسبة كبيرة من الدقائق فهي أكثر بكثير من ضعف دخولهم.", ""]
    open(OUT, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    {"collect": collect, "analyze": analyze}[sys.argv[1] if len(sys.argv) > 1 else "analyze"]()
