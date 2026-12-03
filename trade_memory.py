#!/usr/bin/env python3
"""ذاكرة الصفقات الحية لـB (H-TRADEMEM، مسجّل في CLAUDE.md 3/12/2026).

يجمع صفقات الجلسات الحية من المختبر والمتداول الذكي A/B والبوت والضلال، ولكل صفقة:
لماذا دخل (كما سجّله النظام)، والموقف لحظة الدخول، وما حدث بعده، والتشخيص (لماذا ربحت/خسرت).
بعد الإغلاق: python trade_memory.py  ← يبني SPXBOT_DATA/trade_memory.pkl وتقريراً مقروءاً.
أثناء الجلسة: live_text(now, b5) يعطي B الدروس وأقرب المواقف السابقة لوضعه الآن.
"""
import json
import os
import pickle
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
NY = "America/New_York"
OUT = os.path.join(DATA, "trade_memory.pkl")
BARS = os.path.join(DATA, "trade_memory_bars.pkl")
REPORT = os.path.join(DATA, "trade_memory_report.md")
START = "2026-10-01"
FAV_OK, CHASE, AGAINST = 0.15, 0.15, -0.30   # عتبات التشخيص المسجلة (٪ من SPY)
SRC_AR = {"lab": "المختبر", "ai_a": "المتداول A", "ai_b": "أنت (B)", "bot": "البوت", "zero_dte": "البوت (0DTE)",
          "momentum": "ظل الزخم", "edge7": "ظل edge7", "preopen": "ظل ما قبل الافتتاح", "blocked": "صفقة منعها البوت"}
PRIORITY = ["ai_b", "ai_a", "bot", "zero_dte", "blocked", "edge7", "momentum", "preopen", "lab"]
BLOCK_AR = {"chase_em": "مطاردة بعد اندفاع", "open_same_dir": "نفس اتجاه الافتتاح", "repeat_side": "تكرار الاتجاه",
            "late_entry": "دخول متأخر", "same_side_cap": "سقف الاتجاه", "v9_mode": "وضع V9", "news_risk": "خطر خبر",
            "earn_in_life": "أرباح خلال العقد", "news_weak": "الأخبار ضعيفة"}


# ---------- أدوات ----------
def _ts(s):
    t = pd.Timestamp(s)
    return t.tz_localize(NY) if t.tzinfo is None else t.tz_convert(NY)


def _at(day, hhmm):
    try:
        return _ts(f"{day} {str(hhmm)[:5]}") if isinstance(hhmm, str) and ":" in hhmm else None
    except Exception:  # noqa: BLE001
        return None


def _f(x):
    try:
        v = float(x)
        return v if np.isfinite(v) else np.nan
    except Exception:  # noqa: BLE001
        return np.nan


def _csv(path):
    return pd.read_csv(path) if os.path.exists(path) else pd.DataFrame()


def _row(src, t, side, ret=np.nan, usd=np.nan, why_in="", why_out="", t_out=None):
    return {"src": src, "t": t, "side": str(side).upper(), "ret": _f(ret), "usd": _f(usd), "why_in": str(why_in or "")[:220],
            "why_out": str(why_out or "")[:80], "t_out": t_out}


# ---------- تحميل الصفقات ----------
def load_lab():
    d = _csv(os.path.join(DATA, "mgt_lab", "trades.csv"))
    out = []
    for r in d.itertuples():
        if getattr(r, "sess", "rth") != "rth":
            continue
        t = _ts(r.t)
        e = _f(r.entry)
        why = f"زناد {r.trigger}، تصويت المؤشرات {r.score}، ADX {r.adx} ({r.params})"
        out.append(_row("lab", t, r.side, np.nan, r.usd, why, r.why, _ts(r.closed_at) if isinstance(r.closed_at, str) else None))
        out[-1]["entry_px"] = e
    return out


def load_ai():
    out = []
    for src, st_f, log_f in (("ai_a", "ai_trader_state.json", "ai_trader_log.csv"), ("ai_b", "ai_trader_b_state.json", "ai_trader_b_log.csv")):
        p = os.path.join(ROOT, st_f)
        if not os.path.exists(p):
            continue
        closed = json.load(open(p, encoding="utf-8")).get("closed", [])
        log = _csv(os.path.join(ROOT, log_f))
        reads = {}
        if len(log):
            for r in log[log["action"] == "شراء"].itertuples():
                reads[str(r.time)[:16]] = str(r.market_read)
        for c in closed:
            e, x = _f(c.get("entry")), _f(c.get("exit"))
            ret = x / e - 1 if e and e > 0 and np.isfinite(x) else np.nan
            why = reads.get(str(c.get("time"))[:16], "") or c.get("invalidation", "")
            out.append(_row(src, _ts(c["time"]), c.get("side"), ret, c.get("pnl"), why, c.get("why"),
                            _ts(c["exit_time"]) if c.get("exit_time") else None))
    return out


def load_shadows():
    out = []
    d = _csv(os.path.join(ROOT, "contract_shadow_log.csv"))
    for r in d[d.get("variant", pd.Series(dtype=str)) == "bot"].itertuples() if len(d) else []:
        out.append(_row("bot", _ts(r.entry_time), r.side, r.rule_pnl, why_in="توصية البوت (V9): قراءة البوت والسيولة والزخم",
                        why_out=r.rule_out, t_out=_at(r.date, r.rule_time)))
    d = _csv(os.path.join(ROOT, "zero_dte_log.csv"))
    for r in d.itertuples() if len(d) else []:
        p = _f(r.price)
        if r.result not in ("ربح", "خسارة") or not p:
            continue
        out.append(_row("zero_dte", _at(r.date, r.time), r.side, _f(r.pnl) / p, why_in=f"توصية البوت 0DTE (قوة الإعداد {r.setup})",
                        why_out=r.result))
    d = _csv(os.path.join(ROOT, "momentum_shadow_log.csv"))
    for r in d.itertuples() if len(d) else []:
        if not isinstance(r.entry_time, str):
            continue
        w = f"زخم آخر 30د {(_f(r.r30) or 0) * 100:+.2f}%" + (" (عكس إشارة الزخم)" if r.role == "opposite" else "") + (" متأخر" if r.defn == "delayed" else "")
        out.append(_row("momentum", _ts(r.entry_time), r.side, r.pnl, why_in=w, why_out=r.exit, t_out=_at(r.date, r.exit_time)))
    d = _csv(os.path.join(ROOT, "edge7_shadow_log.csv"))
    for r in d[d["role"].isin(["bot", "opp"])].itertuples() if len(d) else []:
        w = f"قوة إشارة البوت {r.edge}" + (" (الاتجاه المعاكس)" if r.role == "opp" else "") + (f"؛ {str(r.reasons)[:80]}" if isinstance(r.reasons, str) else "")
        out.append(_row("edge7", _ts(r.entry_time), r.side, r.pnl, why_in=w, why_out="60د",
                        t_out=_ts(r.exit_time) if isinstance(r.exit_time, str) else None))
    d = _csv(os.path.join(ROOT, "preopen_shadow_log.csv"))
    for r in d.itertuples() if len(d) else []:
        out.append(_row("preopen", _at(r.date, "09:45"), r.side, r.pnl, why_in=f"فجوة الافتتاح {(_f(r.gap) or 0) * 100:+.2f}% (تأكيد {r.confirm})",
                        why_out=r.out, t_out=_at(r.date, r.exit_time)))
    d = _csv(os.path.join(ROOT, "blocked_shadow_log.csv"))
    for r in d[d["project"] == "spx"].itertuples() if len(d) else []:
        out.append(_row("blocked", _ts(r.entry_time), r.side, r.out_pnl, why_in=f"إشارة قوتها {r.edge} منعها البوت: {BLOCK_AR.get(r.tag, r.tag)}",
                        why_out=r.out, t_out=_ts(r.out_time) if isinstance(r.out_time, str) else None))
    return out


def load_all():
    rows = []
    for fn in (load_lab, load_ai, load_shadows):
        try:
            rows += fn()
        except Exception as e:  # noqa: BLE001
            print("تعذر", fn.__name__, type(e).__name__, e)
    d = pd.DataFrame(rows)
    if not len(d):
        return d
    d = d[d["t"].notna() & d["side"].isin(["CALL", "PUT"])].copy()
    d["t"] = pd.to_datetime(d["t"].apply(lambda x: x.isoformat()), utc=True).dt.tz_convert(NY)
    d = d[d["t"] >= pd.Timestamp(START, tz=NY)]
    d = d[(d["t"].dt.time >= pd.Timestamp("09:30").time()) & (d["t"].dt.time < pd.Timestamp("16:00").time())]
    d["win"] = np.where(d["ret"].notna(), d["ret"] > 0, d["usd"] > 0)
    d = d[d["ret"].notna() | d["usd"].notna()]
    return d.sort_values("t").reset_index(drop=True)


# ---------- الموقف والتشخيص ----------
def first30(g):
    h = g[g.index.time < pd.Timestamp("10:00").time()]
    return float((h["High"].max() - h["Low"].min()) / h["Open"].iloc[0]) if len(h) >= 6 else None


def features(g, t, side, prior_r30):
    """الموقف لحظة الدخول من شموع اليوم g (موجب = مع الصفقة)."""
    s = 1 if side == "CALL" else -1
    t = pd.Timestamp(t).tz_convert(NY)
    o = float(g["Open"].iloc[0])
    done = g[g.index <= t - pd.Timedelta(minutes=5)]
    if not len(done):
        done = g.iloc[:1]
    px = float(done["Close"].iloc[-1])
    ref = float(done["Close"].iloc[-5]) if len(done) >= 5 else o
    v = done["Volume"].to_numpy(float)
    tp = ((done["High"] + done["Low"] + done["Close"]) / 3).to_numpy(float)
    vw = float((tp * v).sum() / v.sum()) if v.sum() > 0 else float(tp.mean())
    hi, lo = float(done["High"].max()), float(done["Low"].min())
    pos = (px - lo) / (hi - lo) if hi > lo else 0.5
    ot = None
    if t.time() >= pd.Timestamp("10:00").time() and len(prior_r30) >= 3:
        r = first30(g)
        ot = r / float(np.median(prior_r30)) if r else None
    return {"px": px, "tmin": (t - t.normalize()).total_seconds() / 60 - 570, "mv": s * (px / o - 1) * 100,
            "m20": s * (px / ref - 1) * 100, "vwd": s * (px / vw - 1) * 100, "pos": pos if s > 0 else 1 - pos, "ot": ot}


def outcome(g, t, t_out, side, px):
    s = 1 if side == "CALL" else -1
    end = t_out if t_out is not None and t_out > t else t + pd.Timedelta(minutes=60)
    w = g[(g.index >= t - pd.Timedelta(minutes=4)) & (g.index < end)]
    if not len(w):
        return np.nan, np.nan, np.nan, ""
    hi, lo = float(w["High"].max()), float(w["Low"].min())
    fav = (hi / px - 1) * 100 if s > 0 else (1 - lo / px) * 100
    adv = (1 - lo / px) * 100 if s > 0 else (hi / px - 1) * 100
    o, c = float(g["Open"].iloc[0]), float(g["Close"].iloc[-1])
    day = "متذبذب" if abs(c / o - 1) < 0.003 else ("صاعد" if c > o else "هابط")
    return fav, adv, s * (c / px - 1) * 100, day


def diag_cat(x):
    return str(x).split(":")[0].split("(")[0].strip()


def diagnose(win, f, fav):
    if win:
        return "الدخول صحيح: مشى السعر معها"
    if fav >= FAV_OK:
        return f"الدخول كان جيداً (مشى معها +{fav:.2f}%) والخروج/الإدارة ضيّعها"
    if f["m20"] >= CHASE:
        return "مطاردة بعد اندفاع، والسعر عكس"
    if f["mv"] <= AGAINST:
        return "دخول عكس اتجاه اليوم"
    return "الدخول غلط من البداية: السعر عكسها"


def load_news():
    d = _csv(os.path.join(ROOT, "news_watch_log.csv"))
    if not len(d):
        return d
    d = d[(d["scope"] == "market") & d["importance"].isin(["medium", "high"]) & d["direction"].isin(["up", "down"])].copy()
    d["t"] = pd.to_datetime(d["time_utc"], utc=True, errors="coerce").dt.tz_convert(NY)
    return d.dropna(subset=["t"]).drop_duplicates("title")


def news_note(news, t, t_out, side):
    if not len(news):
        return ""
    end = t_out if t_out is not None and t_out > t else t + pd.Timedelta(minutes=60)
    w = news[(news["t"] >= t - pd.Timedelta(minutes=90)) & (news["t"] <= end)]
    if not len(w):
        return ""
    want = "up" if side == "CALL" else "down"
    against = w[w["direction"] != want]
    r = (against if len(against) else w).iloc[-1]
    return f"خبر {'ضدها' if r['direction'] != want else 'معها'}: {str(r['title'])[:70]}"


def event_note(t, t_out):
    try:
        import macro_events as me
        ev = dict((d.isoformat(), n) for d, n in me.between(t.date(), t.date()))
        n = ev.get(t.date().isoformat())
        if not n:
            return ""
        et = _at(t.date().isoformat(), me.time_of(n))
        during = et is not None and t <= et <= (t_out or t + pd.Timedelta(minutes=60))
        return f"يوم {n}" + ("، ووقع وقته أثناء الصفقة" if during else "")
    except Exception:  # noqa: BLE001
        return ""


def enrich(trades, bars):
    """bars: {تاريخ ISO: شموع اليوم 5د}."""
    days = sorted(bars)
    r30 = {d: first30(bars[d]) for d in days}
    news = load_news()
    rows = []
    for r in trades.itertuples():
        d = r.t.date().isoformat()
        g = bars.get(d)
        if g is None or len(g) < 3:
            continue
        prior = [r30[x] for x in days if x < d and r30[x]][-20:]
        f = features(g, r.t, r.side, prior)
        to = r.t_out if isinstance(r.t_out, pd.Timestamp) else None
        fav, adv, to_close, day = outcome(g, r.t, to, r.side, f["px"])
        x = r._asdict()
        x.pop("Index")
        x.update(f)
        x.update({"day": d, "fav": fav, "adv": adv, "to_close": to_close, "day_type": day,
                  "diag": diagnose(bool(r.win), f, fav if np.isfinite(fav) else 0), "news": news_note(news, r.t, to, r.side),
                  "event": event_note(r.t, to)})
        rows.append(x)
    return pd.DataFrame(rows)


def clusters(e):
    """الموقف = اليوم والاتجاه وربع الساعة؛ يمنع تضخيم المختبر بنسخه المتعددة."""
    if not len(e):
        return e
    e = e.copy()
    e["key"] = e["day"] + "|" + e["side"] + "|" + e["t"].dt.floor("15min").dt.strftime("%H:%M")
    e["pri"] = e["src"].map({s: i for i, s in enumerate(PRIORITY)})
    out = []
    for k, g in e.groupby("key"):
        g = g.sort_values(["pri", "t"])
        h = g.iloc[0].to_dict()
        h.update({"n": len(g), "win": bool(g["win"].mean() >= 0.5), "wr_in": float(g["win"].mean()),
                  "ret": float(g["ret"].mean()) if g["ret"].notna().any() else np.nan,
                  "srcs": "، ".join(SRC_AR[s] for s in g["src"].drop_duplicates())})
        h["diag"] = g[~g["win"].astype(bool)]["diag"].mode().iloc[0] if not h["win"] else "الدخول صحيح: مشى السعر معها"
        out.append(h)
    return pd.DataFrame(out).sort_values("t").reset_index(drop=True)


# ---------- الدروس والمواقف المشابهة ----------
def _tb(m):
    return "أول 30د" if m < 30 else "حتى 12:00" if m < 150 else "12:00–14:00" if m < 270 else "بعد 14:00"


BUCKETS = [
    ("اتجاه اليوم", lambda r: "مع اتجاه اليوم" if r["mv"] >= 0.1 else "عكس اتجاه اليوم" if r["mv"] <= -0.1 else "اليوم بلا اتجاه"),
    ("آخر 20د", lambda r: "مطاردة (آخر 20د معها ≥0.15%)" if r["m20"] >= CHASE else "بعد ارتداد ضدها" if r["m20"] <= -0.05 else "بلا اندفاع"),
    ("VWAP", lambda r: "في جهة الصفقة من VWAP" if r["vwd"] > 0 else "في الجهة المعاكسة من VWAP"),
    ("الموقع", lambda r: "عند طرف الحركة (مطاردة القمة/القاع)" if r["pos"] >= 0.8 else "من الطرف المقابل" if r["pos"] <= 0.3 else "وسط المدى"),
    ("الوقت", lambda r: _tb(r["tmin"])),
    ("الافتتاح", lambda r: "" if r["ot"] is None or not np.isfinite(r["ot"] or np.nan) else "افتتاح هادئ" if r["ot"] < 0.8 else "افتتاح متذبذب" if r["ot"] > 1.25 else "افتتاح عادي"),
    ("الحدث", lambda r: "يوم حدث اقتصادي" if r["event"] else "يوم عادي"),
    ("الخبر", lambda r: "خبر سوق ضدها" if "ضدها" in r["news"] else "خبر سوق معها" if "معها" in r["news"] else ""),
    ("نوع اليوم (بعد الإغلاق)", lambda r: f"يوم انتهى {r['day_type']}" + ("، والصفقة معه" if (r["day_type"] == "صاعد") == (r["side"] == "CALL") and r["day_type"] != "متذبذب" else "، والصفقة ضده" if r["day_type"] != "متذبذب" else "")),
]


def lessons(c):
    if not len(c):
        return "لا مواقف بعد."
    lines = [f"من {len(c)} موقفاً ({int(c['n'].sum())} صفقة) منذ {c['day'].min()}: ربح {c['win'].mean():.0%} عموماً."]
    for name, fn in BUCKETS:
        lab = c.apply(lambda r: fn(r), axis=1)
        parts = []
        for v, g in c.groupby(lab):
            if v and len(g) >= 5:
                parts.append(f"{v} {g['win'].mean():.0%} من {len(g)}{' ⚠️' if len(g) < 15 else ''}")
        if parts:
            lines.append(f"• {name}: " + "؛ ".join(parts))
    dg = c[~c["win"]]["diag"].map(diag_cat).value_counts()
    lines.append("• أسباب الخسارة: " + "؛ ".join(f"{k} {v}" for k, v in dg.head(5).items()))
    return "\n".join(lines)


SIM = ("tmin", "mv", "m20", "vwd", "pos", "ot")


def similar(c, f, side, n=10):
    g = c[c["side"] == side]
    if len(g) < n:
        return None
    X = g[list(SIM)].astype(float).copy()
    X["tmin"] = X["tmin"] / 60
    X["ot"] = X["ot"].fillna(1.0)
    q = np.array([f["tmin"] / 60, f["mv"], f["m20"], f["vwd"], f["pos"], f["ot"] if f["ot"] is not None else 1.0], float)
    sd = X.std().replace(0, 1).to_numpy()
    dist = np.sqrt((((X.to_numpy() - q) / sd) ** 2).sum(axis=1))
    return g.assign(dist=dist).nsmallest(n, "dist")


def example(r):
    ret = f" {r['ret']:+.0%}" if np.isfinite(r["ret"]) else ""
    extra = "؛ ".join(x for x in (r["news"], r["event"]) if x)
    n, wr = int(r.get("n", 1) or 1), float(r.get("wr_in", float(r["win"])))
    res = f"نتيجة مختلطة ({wr:.0%} من {n} صفقات رابحة){ret}" if n > 1 and 0 < wr < 1 else f"{'ربح' if r['win'] else 'خسر'}{ret}"
    return (f"  - {r['t']:%m/%d %H:%M} {r['side']} ({r['srcs']}): دخل لأن {r['why_in'][:110]} ← {res}. "
            f"التشخيص: {r['diag']}" + (f"؛ {extra}" if extra else "") + f"؛ اليوم انتهى {r['day_type']}")


def live_text(now, b5):
    """نص ذاكرة الصفقات لقرار B الآن. b5: شموع SPY 5د لعدة أيام حتى الآن."""
    if not os.path.exists(OUT):
        return "## ذاكرة صفقاتنا الحية: لم تُبنَ بعد"
    m = pickle.load(open(OUT, "rb"))
    c = m["clusters"]
    c = c[c["t"] < now]
    head = ("## ذاكرة صفقاتنا الحية (H-TRADEMEM: المختبر والبوت والضلال وA وأنت، جلسات حقيقية منذ أكتوبر)\n"
            "هذه نتائج أوامر ثابتة دخلت في مواقف مختلفة؛ اقرأها كمواقف (أي دخول نجح في أي وضع ولماذا)، لا كحكم على أسلوب. "
            "النسب ميل من عينة صغيرة لا قاعدة.\n" + m.get("lessons", ""))
    if b5 is None or not len(c):
        return head
    t = b5[b5.index.date == now.date()]
    if len(t) < 2:
        return head
    days = sorted(set(b5.index.date))
    prior = [first30(b5[b5.index.date == d]) for d in days if d < now.date()]
    out = [head]
    for side in ("CALL", "PUT"):
        f = features(t, now, side, [x for x in prior if x])
        s = similar(c, f, side)
        if s is None:
            continue
        rt = s["ret"].dropna()
        dg = s[~s["win"]]["diag"].map(diag_cat).value_counts()
        out.append(f"### لو دخلت {side} الآن (موقفك: الحركة من الافتتاح معها {f['mv']:+.2f}%، آخر 20د {f['m20']:+.2f}%، "
                   f"عن VWAP {f['vwd']:+.2f}%، الموقع {f['pos']:.0%}): أقرب {len(s)} مواقف ربح منها {int(s['win'].sum())}"
                   + (f"، متوسط العائد {rt.mean():+.0%}" if len(rt) else "")
                   + (f". سبب الخسارة الغالب: {dg.index[0]} ({dg.iloc[0]})" if len(dg) else "") + "\n"
                   + "\n".join(example(r) for _, r in s.head(4).iterrows()))
    return "\n\n".join(out)


# ---------- البناء بعد الإغلاق ----------
def fetch_5m(start, end):
    """شموع SPY 5د للجلسة الرسمية من Alpaca IEX مع تتبع الصفحات."""
    import urllib.parse
    import live_quotes as lq
    rows, tok = [], None
    while True:
        q = {"timeframe": "5Min", "start": start.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
             "end": end.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ"), "feed": "iex", "limit": 10000, "adjustment": "raw"}
        if tok:
            q["page_token"] = tok
        r = lq._get(f"{lq.DATA}/v2/stocks/SPY/bars?{urllib.parse.urlencode(q)}")
        rows += r.get("bars") or []
        tok = r.get("next_page_token")
        if not tok:
            break
    if not rows:
        return None
    idx = pd.DatetimeIndex([pd.Timestamp(b["t"]) for b in rows]).tz_convert(NY)
    b = pd.DataFrame({"Open": [x["o"] for x in rows], "High": [x["h"] for x in rows], "Low": [x["l"] for x in rows],
                      "Close": [x["c"] for x in rows], "Volume": [x.get("v", 0) for x in rows]}, index=idx).astype(float)
    return b[(b.index.time >= pd.Timestamp("09:30").time()) & (b.index.time < pd.Timestamp("16:00").time())]


def update_bars(now):
    bars = pickle.load(open(BARS, "rb")) if os.path.exists(BARS) else {}
    have = sorted(d for d, g in bars.items() if len(g) >= 70)
    since = pd.Timestamp(have[-1], tz=NY) + pd.Timedelta(days=1) if have else pd.Timestamp(START, tz=NY)
    b = fetch_5m(since, pd.Timestamp(now))
    if b is not None:
        for d, g in b.groupby(b.index.date):
            bars[d.isoformat()] = g
        pickle.dump(bars, open(BARS, "wb"))
    return bars


def main(argv):
    now = pd.Timestamp.now(tz=NY).to_pydatetime()
    bars = update_bars(now)
    tr = load_all()
    e = enrich(tr, bars)
    c = clusters(e)
    les = lessons(c)
    pickle.dump({"built": now.isoformat(), "trades": e, "clusters": c, "lessons": les}, open(OUT, "wb"))
    rep = [f"# ذاكرة الصفقات الحية (H-TRADEMEM) — بُنيت {now:%Y-%m-%d %H:%M} نيويورك", "",
           f"الصفقات: {len(e)} (من {len(tr)} محمّلة) | المواقف: {len(c)}", "",
           "المصادر: " + "، ".join(f"{SRC_AR[k]} {v}" for k, v in e["src"].value_counts().items()) if len(e) else "", "", les, "",
           "## آخر 15 موقفاً"] + [example(r) for _, r in c.tail(15).iterrows()]
    open(REPORT, "w", encoding="utf-8").write("\n".join(rep) + "\n")
    print("\n".join(rep[:8]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
