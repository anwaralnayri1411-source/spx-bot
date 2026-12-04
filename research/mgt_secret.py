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


# ====================== المرحلة 2 (H-MGTSECRET2) ======================
OUT2 = os.path.join(HERE, "mgt_secret2_results.md")
ROWS2 = os.path.join(DATA, "mgt_secret2_rows.csv")
TRIG = ["prev_bar", "day_hl", "vwap", "murrey", "orb", "round5", "round10", "round25"]


def outcome(b, t0, entry, day):
    """قاعدتهم: −1.00$ (−100$) أو +1.00$ (+100$) أيهما أولاً حتى 15:55؛ ووقف 50%؛ وبعد +100$ وقف عند الدخول حتى الإغلاق."""
    end = pd.Timestamp(f"{day} 15:55", tz=NY)
    x = b[(b.index >= t0) & (b.index <= end)]
    if x.empty:
        return {}
    o = {"mfe": float(x["h"].max()) - entry, "close_px": float(x["c"].iloc[-1])}
    res, res50, after = None, None, None
    for i, (t, r) in enumerate(x.iterrows()):
        if res is None:
            if r["l"] <= entry - 1.0:
                res = -100.0
            elif r["h"] >= entry + 1.0:
                res = 100.0
                y = x.iloc[i + 1:]
                hit = y[y["l"] <= entry]
                after = 0.0 if len(hit) else (float(x["c"].iloc[-1]) - entry) * 100
                o["t_win"] = t.isoformat()
        if res50 is None:
            if r["l"] <= entry * 0.5:
                res50 = "stop"
            elif r["h"] >= entry + 1.0:
                res50 = "win"
    o["res100"] = res if res is not None else (float(x["c"].iloc[-1]) - entry) * 100
    o["res100_kind"] = "win" if res == 100 else ("loss" if res == -100 else "neither")
    o["res50_kind"] = res50 or "neither"
    o["hold_be"] = after if after is not None else o["res100"]
    return o


def spx5_day(es, spx5, day):
    """شموع 5د لـSPX المكافئ (ES − الفرق الأساسي لليوم) في الجلسة الرسمية."""
    d0 = pd.Timestamp(day, tz=NY)
    e = es[(es.index >= d0 + pd.Timedelta(hours=9, minutes=30)) & (es.index < d0 + pd.Timedelta(hours=16))]
    s = spx5[(spx5.index >= d0 + pd.Timedelta(hours=9, minutes=30)) & (spx5.index < d0 + pd.Timedelta(hours=16))]
    j = e.join(s.rename("spx"), how="inner")
    if len(j) < 10:
        return None
    basis = float((j["c"] - j["spx"]).median())
    return e[["o", "h", "l", "c"]] - basis


def events(b5, spy, sgn):
    """لكل شمعة 5د (بوقت إغلاقها): أي مستوى عبره الإغلاق في اتجاه الصفقة."""
    out = {}
    vw = None
    if spy is not None and len(spy):
        d = spy[spy.index.strftime("%H:%M") >= "09:30"]
        vw = ((d["c"] * d["v"]).cumsum() / d["v"].cumsum().replace(0, np.nan)).resample("5min").last()
        ratio = float(b5["c"].median() / d["c"].median()) if len(d) else np.nan
    orb = b5[b5.index.strftime("%H:%M") < "10:00"]
    oh, ol = (float(orb["h"].max()), float(orb["l"].min())) if len(orb) >= 6 else (np.nan, np.nan)
    for i in range(1, len(b5)):
        t_close = b5.index[i] + pd.Timedelta(minutes=5)
        c, pc = float(b5["c"].iloc[i]), float(b5["c"].iloc[i - 1])
        ph, pl = float(b5["h"].iloc[i - 1]), float(b5["l"].iloc[i - 1])
        hi_b, lo_b = float(b5["h"].iloc[:i].max()), float(b5["l"].iloc[:i].min())
        ev = set()
        if (sgn > 0 and c > ph) or (sgn < 0 and c < pl):
            ev.add("prev_bar")
        if (sgn > 0 and c > hi_b) or (sgn < 0 and c < lo_b):
            ev.add("day_hl")
        for name, step in (("murrey", MURREY), ("round5", 5), ("round10", 10), ("round25", 25)):
            if np.floor(c / step) != np.floor(pc / step) and np.sign(c - pc) == sgn:
                ev.add(name)
        if t_close.strftime("%H:%M") > "10:00" and oh == oh and ((sgn > 0 and pc <= oh < c) or (sgn < 0 and pc >= ol > c)):
            ev.add("orb")
        if vw is not None:
            v1, v0 = vw.get(b5.index[i]), vw.get(b5.index[i - 1])
            if v1 == v1 and v0 == v0 and v1 is not None and v0 is not None:
                a1, a0 = c - v1 * ratio, pc - v0 * ratio
                if (sgn > 0 and a0 <= 0 < a1) or (sgn < 0 and a0 >= 0 > a1):
                    ev.add("vwap")
        out[t_close] = ev
    return out


def _block(w):
    """أول كتلة متصلة من نافذة الدخول (فجوات ≤ دقيقتين)."""
    end = w[0]
    for t in w[1:]:
        if (t - end).total_seconds() <= 120:
            end = t
        else:
            break
    return w[0], end


def deep():
    trades = mr.parse_trades()
    trades = trades[trades["day"] >= "2026-10-14"]
    es, spx5 = load_es()
    rows = []
    for day, g in trades.groupby("day"):
        try:
            bars = opt_bars([mr.occ(day, r.side, r.strike) for r in g.itertuples()], day)
            spy = spy_1m(day)
        except Exception as e:  # noqa: BLE001
            print("فشل الجلب", day, type(e).__name__, e, flush=True)
            continue
        b5 = spx5_day(es, spx5, day)
        spy_d = spy[spy.index.date == pd.Timestamp(day).date()]
        ev = {1: events(b5, spy_d, 1), -1: events(b5, spy_d, -1)} if b5 is not None else None
        for r in g.itertuples():
            base = {"day": day, "side": r.side, "strike": r.strike, "entry": r.entry, "peak": r.peak}
            b = bars.get(mr.occ(day, r.side, r.strike))
            w = window(b, r.entry, r.peak) if b is not None and not b.empty else []
            if not w:
                rows.append(dict(base, kind="trade", ok=0))
                continue
            t0 = w[0]
            row = dict(base, kind="trade", ok=1, t=t0.isoformat(), sess=session_of(t0))
            row.update(outcome(b, t0, r.entry, day))
            sgn = 1 if r.side == "CALL" else -1
            a, z = _block(w)
            row["win_len"] = (z - a).total_seconds() / 60 + 1
            if ev is not None and row["sess"] == "rth" and row["win_len"] <= 15:
                lo, hi = a - pd.Timedelta(minutes=5), z
                hits = set().union(*[s for tc, s in ev[sgn].items() if lo <= tc <= hi + pd.Timedelta(minutes=1)] or [set()])
                for k in TRIG:
                    row[f"trg_{k}"] = int(k in hits)
                L = hi - lo
                rth0, rth1 = pd.Timestamp(f"{day} 09:40", tz=NY), pd.Timestamp(f"{day} 15:30", tz=NY)
                for j in range(5):
                    s0 = rth0 + pd.Timedelta(minutes=int(RNG.integers(0, int((rth1 - rth0 - L).total_seconds() // 60))))
                    hc = set().union(*[s for tc, s in ev[sgn].items() if s0 <= tc <= s0 + L + pd.Timedelta(minutes=1)] or [set()])
                    rows.append(dict(base, kind="ctrl", ok=1, t=s0.isoformat(), sess="rth", win_len=row["win_len"],
                                     **{f"trg_{k}": int(k in hc) for k in TRIG}))
            rows.append(row)
        print(day, len(g), flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(ROWS2, index=False)
    analyze2(df)


def analyze2(df=None):
    df = pd.read_csv(ROWS2) if df is None else df
    T = df[(df.kind == "trade") & (df.ok == 1)].copy()
    n_all = int((df.kind == "trade").sum())
    L = ["# فك طريقة دخول MGT — المرحلة 2 (H-MGTSECRET2)", "",
         f"المصدر: `research/mgt_secret.py deep`، {datetime.now():%Y-%m-%d}. قراءة فقط.", "",
         f"- صفقاتهم: {n_all}؛ وُجد لها وقت دخول من شموع العقد: {len(T)} (الوقت = أول دقيقة بلغ فيها العقد سعر دخولهم ثم بلغ قمتهم).", "",
         "## أ) عقودهم بقاعدتهم: −100$ وقف أو +100$ ربح، أيهما أولاً", ""]
    k = T["res100_kind"].value_counts()
    n = len(T)
    L += [f"- **رابحة +100$ أولاً: {k.get('win', 0)} ({k.get('win', 0) / n:.0%})** · خاسرة −100$ أولاً: {k.get('loss', 0)} ({k.get('loss', 0) / n:.0%}) · لا هذا ولا ذاك حتى الإغلاق: {k.get('neither', 0)}",
          f"- صافي عقد واحد من كل توصية بهذه القاعدة: **{T['res100'].sum():+,.0f}$** ({T['res100'].mean():+.0f}$ للصفقة).",
          f"- بعد +100$ مع وقف عند سعر الدخول حتى الإغلاق: {T['hold_be'].sum():+,.0f}$ ({T['hold_be'].mean():+.0f}$ للصفقة).",
          f"- بوقف 50% بدل −100$: رابحة {(T['res50_kind'] == 'win').mean():.0%}، ضربت الوقف قبل +100$ {(T['res50_kind'] == 'stop').mean():.0%}.",
          f"- أعلى ربح ممكن بعد الدخول (وسيط): {T['mfe'].median() * 100:+.0f}$ للعقد.", "",
          "| اليوم | الصفقات | رابحة | خاسرة | لا هذا ولا ذاك | الصافي بقاعدتهم |", "|---|---|---|---|---|---|"]
    for d, g in T.groupby("day"):
        kk = g["res100_kind"].value_counts()
        L.append(f"| {d} | {len(g)} | {kk.get('win', 0)} | {kk.get('loss', 0)} | {kk.get('neither', 0)} | {g['res100'].sum():+,.0f}$ |")
    L += ["", "| الجلسة | الصفقات | رابحة | الصافي |", "|---|---|---|---|"]
    for s, g in T.groupby("sess"):
        L.append(f"| {s} | {len(g)} | {(g['res100_kind'] == 'win').mean():.0%} | {g['res100'].sum():+,.0f}$ |")
    L += ["", "| الجهة | الصفقات | رابحة | الصافي |", "|---|---|---|---|"]
    for s, g in T.groupby("side"):
        L.append(f"| {s} | {len(g)} | {(g['res100_kind'] == 'win').mean():.0%} | {g['res100'].sum():+,.0f}$ |")
    # ب) الزناد
    E = T[T.get("trg_prev_bar").notna()] if "trg_prev_bar" in T else T.iloc[0:0]
    C = df[df.kind == "ctrl"]
    L += ["", "## ب) ماذا ينتظرون قبل أمر الدخول؟ (الجلسة الرسمية، نافذة دخول ≤15 دقيقة)", "",
          f"صفقات بوقت دقيق: {len(E)}. لكل مستوى: نسبة نوافذ دخولهم التي فيها إغلاق شمعة 5د عبره في اتجاه الصفقة، مقابل نوافذ عشوائية بالطول نفسه.", "",
          "| الزناد | عند دخولهم | عشوائي | الفرق | الحكم |", "|---|---|---|---|---|"]
    for k_ in TRIG:
        c = f"trg_{k_}"
        if c in E and len(E):
            a, b = E[c].mean(), C[c].mean()
            ok = "مرجّح" if (a - b) >= 0.15 and len(E) >= 30 else "—"
            L.append(f"| {k_} | {a:.0%} | {b:.0%} | {(a - b) * 100:+.0f} | {ok} |")
    if len(E):
        any_lv = E[[f"trg_{k_}" for k_ in TRIG if k_ != "prev_bar"]].max(axis=1).mean()
        any_c = C[[f"trg_{k_}" for k_ in TRIG if k_ != "prev_bar"]].max(axis=1).mean()
        L += ["", f"- أي مستوى (عدا الشمعة السابقة): دخولهم {any_lv:.0%} مقابل عشوائي {any_c:.0%}.",
              f"- طول نافذة الدخول (وسيط): {E['win_len'].median():.0f} دقيقة."]
    open(OUT2, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    {"collect": collect, "analyze": analyze, "deep": deep, "analyze2": analyze2}[sys.argv[1] if len(sys.argv) > 1 else "analyze"]()
