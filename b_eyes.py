#!/usr/bin/env python3
"""عيون B (H-BEYES، 11/12/2026، CLAUDE.md): مراقبة مجانية بلا Claude لما يرسمه B بنفسه.

B يكتب في قراره قائمة `watch` (أسعار، تغير اليوم، RSI، VWAP، أخبار) لأي رمز يختاره. الخادم يفحصها كل دقيقة،
ويوقظ عقله فقط حين يتحقق تنبيه. التنبيه المتحقق لحظة وضعه لا يُفعَّل (لا حلقة استيقاظ).
"""
import os
from datetime import timedelta

import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
NEWS_LOG = os.path.join(ROOT, "news_memory_log.csv")
OPS = ("above", "below", "chg_above", "chg_below", "rsi_above", "rsi_below", "vwap_above", "vwap_below", "c15_above", "c15_below", "news")
OP_AR = {"above": "فوق", "below": "تحت", "chg_above": "تغير اليوم ≥", "chg_below": "تغير اليوم ≤", "rsi_above": "RSI 5د ≥",
         "rsi_below": "RSI 5د ≤", "vwap_above": "فوق VWAP", "vwap_below": "تحت VWAP", "c15_above": "إغلاق 15د فوق",
         "c15_below": "إغلاق 15د تحت", "news": "خبر جديد"}           # c15: بطلب B 13/12 — آخر شمعة 15د مكتملة لـSPX
MAX_WATCH = 12
SCHEMA = {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["sym", "op", "level", "note"],
                                     "properties": {"sym": {"type": "string"}, "op": {"type": "string", "enum": list(OPS)},
                                                    "level": {"type": "number"}, "note": {"type": "string"}}}}


def snapshots(syms):
    """{رمز: {px, prev, open, hi, lo}} من Alpaca (IEX). SPX يُطلب كـSPY ويُحوَّل خارجها."""
    syms = sorted({s.upper().replace("-", ".") for s in syms if s})
    if not syms:
        return {}
    import urllib.parse
    import live_quotes as lq
    try:
        d = lq._get(f"{lq.DATA}/v2/stocks/snapshots?" + urllib.parse.urlencode({"symbols": ",".join(syms), "feed": "iex"})) or {}
    except Exception as e:  # noqa: BLE001
        print("عيون B: تعذرت الأسعار", type(e).__name__)
        return {}
    out = {}
    for k, v in d.items():
        try:
            t, day, prev = v.get("latestTrade") or {}, v.get("dailyBar") or {}, v.get("prevDailyBar") or {}
            out[k.replace(".", "-")] = {"px": float(t.get("p") or day.get("c")), "prev": float(prev.get("c") or 0) or None,
                                        "open": float(day.get("o") or 0) or None, "hi": float(day.get("h") or 0) or None,
                                        "lo": float(day.get("l") or 0) or None}
        except Exception:  # noqa: BLE001
            continue
    return out


def _quote(sym, snaps, ratio):
    if sym == "SPX":
        q = snaps.get("SPY")
        return {k: (v * ratio if v else v) for k, v in q.items()} if q else None
    return snaps.get(sym)


def _ind(now, bars):
    """RSI 14 على SPY 5د وموقع SPY من VWAP اليوم: (rsi، فرق السعر عن VWAP)."""
    if bars is None or not len(bars):
        return None, None, None
    import b_tools as bt
    b = bars.astype(float)
    r = bt.rsi(b["Close"]).iloc[-1] if len(b) > 15 else None
    t = b[b.index.date == now.date()]
    vw = bt.day_vwap(t).iloc[-1] if len(t) else None
    return ((float(r) if r is not None and r == r else None), (float(t["Close"].iloc[-1] - vw) if vw is not None else None),
            close15(now, t))


def close15(now, t):
    """إغلاق SPY لآخر شمعة 15د مكتملة اليوم (من شموع 5د تبدأ 09:30)، أو None."""
    if t is None or not len(t):
        return None
    mins = t.index.hour * 60 + t.index.minute - 570
    k = pd.Series(mins // 15, index=t.index)
    best = None
    for key, g in t.groupby(k.values):
        if key < 0 or len(g) < 3:
            continue
        end = g.index[0].normalize() + pd.Timedelta(minutes=570 + 15 * (int(key) + 1))
        if end <= pd.Timestamp(now):
            best = float(g["Close"].iloc[-1])
    return best


def news_since(syms, since, path=None, market=False):
    """أخبار جديدة (متوسطة/عالية) بعد since على الرموز، أو عالية الأهمية لأي رمز إن market."""
    try:
        d = pd.read_csv(path or NEWS_LOG, dtype=str, keep_default_na=False)
    except Exception:  # noqa: BLE001
        return pd.DataFrame()
    d["ts"] = pd.to_datetime(d["time_utc"], utc=True, errors="coerce")
    d = d[(d["ts"] > pd.Timestamp(since).tz_convert("UTC")) & (d.get("new", "1") == "1")]
    m = d["ticker"].isin(syms) & d["importance"].isin(["medium", "high"])
    if market:
        m |= d["importance"] == "high"
    return d[m].sort_values("ts")


def _value(a, snaps, ratio, ind):
    """القيمة الحالية لتنبيه: سعر، أو تغير %، أو RSI، أو الفرق عن VWAP. None إن تعذرت."""
    op, sym = a["op"], a["sym"]
    if op in ("rsi_above", "rsi_below"):
        return ind[0]
    if op in ("vwap_above", "vwap_below"):
        return ind[1]
    if op in ("c15_above", "c15_below"):
        return ind[2] * ratio if ind[2] is not None else None
    q = _quote(sym, snaps, ratio)
    if not q or not q.get("px"):
        return None
    if op in ("chg_above", "chg_below"):
        return (q["px"] / q["prev"] - 1) * 100 if q.get("prev") else None
    return q["px"]


def _hit(a, v):
    lv, op = float(a.get("level") or 0), a["op"]
    if v is None:
        return False
    if op in ("vwap_above", "vwap_below"):
        return v > 0 if op == "vwap_above" else v < 0
    return v >= lv if op.endswith("above") else v <= lv


def _need(watch):
    syms = {("SPY" if a["sym"] == "SPX" else a["sym"]) for a in watch if a["op"] in ("above", "below", "chg_above", "chg_below")}
    return syms, any(a["op"].startswith(("rsi", "vwap", "c15")) for a in watch)


def _ctx(watch, now, ratio, snaps=None, bars=None):
    syms, ind_need = _need(watch)
    snaps = snaps if snaps is not None else snapshots(syms | {"SPY"})
    if ind_need and bars is None:
        try:
            import trader_context as tc
            bars = tc.fetch_bars(now, "5Min", 4)
        except Exception as e:  # noqa: BLE001
            print("عيون B: تعذرت الشموع", type(e).__name__)
    return snaps, (_ind(now, bars) if ind_need else (None, None, None))


def clean(raw):
    out = []
    for a in raw or []:
        if not isinstance(a, dict) or a.get("op") not in OPS:
            continue
        sym = str(a.get("sym") or "").upper().strip().lstrip("$").replace(".", "-")
        if a["op"] == "news" and sym in ("", "MARKET", "السوق"):
            sym = "MARKET"
        if a["op"].startswith(("rsi", "vwap", "c15")):
            sym = "SPX"
        if not sym:
            continue
        out.append({"sym": sym, "op": a["op"], "level": float(a.get("level") or 0), "note": str(a.get("note") or "")[:80]})
    return out[:MAX_WATCH]


def arm(raw, now, ratio, snaps=None, bars=None):
    """يحفظ قائمة B: لكل تنبيه سعر مرجعي، ويعطّل ما كان متحققاً لحظة وضعه. يرجع (القائمة، ملاحظات)."""
    watch = clean(raw)
    if not watch:
        return [], []
    snaps, ind = _ctx([a for a in watch if a["op"] != "news"], now, ratio, snaps, bars)
    notes = []
    for a in watch:
        a["set"] = now.isoformat(timespec="seconds")
        if a["op"] == "news":
            a["on"] = True
            continue
        v = _value(a, snaps, ratio, ind)
        q = _quote(a["sym"], snaps, ratio)
        a["ref"] = round(q["px"], 2) if q and q.get("px") else None
        a["on"] = v is not None and not _hit(a, v)
        if not a["on"]:
            notes.append(f"{desc(a)}: " + ("متحقق لحظة وضعه فلم يُفعَّل" if v is not None else "لا سعر لهذا الرمز"))
    return watch, notes


def desc(a):
    lv = "" if a["op"] in ("vwap_above", "vwap_below", "news") else f" {a['level']:g}" + ("%" if a["op"].startswith("chg") else "")
    return f"{a['sym']} {OP_AR[a['op']]}{lv}"


def check(watch, now, ratio, snaps=None, bars=None, news_path=None, consume=False):
    """التنبيهات المتحققة الآن (نصوص). بلا Claude. consume: يعطّل المتحقق (لا يوقظ مرتين إن فشل القرار)."""
    on = [a for a in watch or [] if a.get("on")]
    if not on:
        return []
    hits = []
    px = [a for a in on if a["op"] != "news"]
    if px:
        snaps, ind = _ctx(px, now, ratio, snaps, bars)
        for a in px:
            v = _value(a, snaps, ratio, ind)
            if _hit(a, v):
                a["on"] = a["on"] and not consume
                hits.append(f"{desc(a)} (الآن {v:,.2f})" + (f" — {a['note']}" if a.get("note") else ""))
    for a in on:
        if a["op"] == "news":
            n = news_since([a["sym"]], a["set"], news_path, market=a["sym"] == "MARKET")
            if len(n):
                r = n.iloc[-1]
                if consume:
                    a["set"] = r["ts"].isoformat()
                hits.append(f"خبر {r['importance']} على {r['ticker']}: {r['title'][:100]}" + (f" — {a['note']}" if a.get("note") else ""))
    return hits


def since_text(watch, since, now, ratio, spx_then=None, snaps=None, news_path=None):
    """ملخص «ماذا تغيّر منذ آخر قرار»: SPX ورموز قائمتك والأخبار الجديدة."""
    syms = {a["sym"] for a in watch or [] if a["op"] != "news" and a["sym"] != "SPX"}
    snaps = snaps if snaps is not None else snapshots(syms | {"SPY"})
    L = ["## ماذا تغيّر منذ آخر قرار لك" + (f" ({since[11:16]})" if since else "")]
    spx = _quote("SPX", snaps, ratio)
    if spx and spx.get("px"):
        L.append(f"- SPX الآن {spx['px']:,.1f}" + (f" ({spx['px'] - spx_then:+.1f} نقطة)" if spx_then else "")
                 + (f"، اليوم {(spx['px'] / spx['prev'] - 1) * 100:+.2f}%" if spx.get("prev") else ""))
    refs = {a["sym"]: a.get("ref") for a in watch or [] if a.get("ref")}
    for s in sorted(syms):
        q = snaps.get(s)
        if q and q.get("px"):
            L.append(f"- {s} {q['px']:,.2f}" + (f" ({(q['px'] / refs[s] - 1) * 100:+.2f}% منذ قرارك)" if refs.get(s) else "")
                     + (f"، اليوم {(q['px'] / q['prev'] - 1) * 100:+.2f}%" if q.get("prev") else ""))
    if since:
        n = news_since(sorted(syms), since, news_path, market=True).tail(5)
        L += [f"- خبر {r.importance} {r.ticker}: {r.title[:90]}" for r in n.itertuples()] or ["- لا أخبار مهمة جديدة"]
    return "\n".join(L)


def quote_text(syms, now):
    """أداة quote: أسعار الرموز وتغيرها وعناوينها؛ وبلا رموز أوزان أكبر شركات S&P 500 للبحث منها."""
    syms = [s.upper().strip().lstrip("$") for s in syms or [] if s][:15]
    if not syms:
        import heavyweights as hw
        return ("أكبر شركات S&P 500 بوزنها التقريبي في المؤشر % (معلومة لتبحث منها؛ اختر أنت ما تراقبه):\n"
                + "، ".join(f"{k} {v[0]:g}" for k, v in sorted(hw.HEAVY.items(), key=lambda x: -x[1][0]))
                + "\nاطلب quote بالرموز لترى أسعارها الآن، ويمكنك مراقبة أي رمز أمريكي آخر (صناديق القطاعات مثل XLK، SMH، XLF أيضاً).")
    sn = snapshots([("SPY" if s == "SPX" else s) for s in syms])
    L = ["الرمز | السعر | اليوم % | من الافتتاح % | أعلى–أدنى اليوم (Alpaca IEX)"]
    for s in syms:
        q = sn.get("SPY" if s == "SPX" else s)
        if not q or not q.get("px"):
            L.append(f"{s} | لا سعر")
            continue
        ch = f"{(q['px'] / q['prev'] - 1) * 100:+.2f}" if q.get("prev") else "-"
        fo = f"{(q['px'] / q['open'] - 1) * 100:+.2f}" if q.get("open") else "-"
        L.append(f"{s} | {q['px']:,.2f} | {ch} | {fo} | {q.get('hi') or 0:,.2f}–{q.get('lo') or 0:,.2f}")
    n = news_since(syms, now - timedelta(hours=24))
    if len(n):
        L.append("آخر العناوين (24 ساعة، متوسطة/عالية):")
        L += [f"- {r.ticker} ({r.importance}): {r.title[:100]}" for r in n.tail(6).itertuples()]
    return "\n".join(L)
