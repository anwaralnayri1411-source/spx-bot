#!/usr/bin/env python3
"""لقطة «الشركات الآن» لمنصة مكتب التداول (H-STOCKSDESK، 5/12/2026).

عرض فقط: لكل شركة في قائمة بوت الشركات: السعر والتغيّر، وخريطة المستويات لعشر جلسات، والزخم من نقاط البوت،
وحجم الكول/البوت، والأخبار، وموعد الأرباح، وسجل توصيات البوت عليها. يكتب SPXBOT_DATA/platform/stocks_now.json.
لا يغيّر أي قرار ولا يرسل شيئاً؛ يخرج دائماً برمز 0.
تشغيل: python stocks_export.py [--print]
"""
import json
import os
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
OUT_DIR = os.path.join(DATA, "platform")
OUT = os.path.join(OUT_DIR, "stocks_now.json")
EARN = os.path.join(OUT_DIR, "stocks_earn.json")
NEWS_AR = os.path.join(OUT_DIR, "stocks_news_ar.json")   # ذاكرة ترجمة العناوين: لا يُترجم العنوان إلا مرة
TR_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["items"], "properties": {"items": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["i", "ar"],
    "properties": {"i": {"type": "integer"}, "ar": {"type": "string"}}}}}}
NY = "America/New_York"
MOM_EDGE = 2.0          # فرق نقاط الصعود والهبوط ليُعدّ الزخم صاعداً أو هابطاً
LEVEL_TOL_PCT = 0.25    # تجميع المستويات ضمن 0.25% من السعر


def watchlist():
    import ast
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "stocks_bot.py"), encoding="utf-8").read()
    node = next(n for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "WATCHLIST")
    return {k: v[0] for k, v in ast.literal_eval(node.value).items()}


def _csv(name):
    try:
        return pd.read_csv(os.path.join(ROOT, name), dtype=str, keep_default_na=False)
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def fetch_bars(tickers, now, days=15):
    """شموع 5د لكل الأسهم بطلب متعدد الرموز من Alpaca (مع الصفحات). {رمز: DataFrame بفهرس نيويورك}."""
    import live_quotes as lq
    start = (now - timedelta(days=days)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    out, token = {}, None
    for _ in range(20):
        q = {"symbols": ",".join(tickers), "timeframe": "5Min", "start": start, "feed": "iex", "limit": 10000, "adjustment": "raw"}
        if token:
            q["page_token"] = token
        r = lq._get(f"{lq.DATA}/v2/stocks/bars?{urllib.parse.urlencode(q)}")
        for sym, rows in (r.get("bars") or {}).items():
            out.setdefault(sym, []).extend(rows)
        token = r.get("next_page_token")
        if not token:
            break
    res = {}
    for sym, rows in out.items():
        idx = pd.DatetimeIndex([pd.Timestamp(b["t"]) for b in rows]).tz_convert(NY)
        b = pd.DataFrame({"Open": [x["o"] for x in rows], "High": [x["h"] for x in rows], "Low": [x["l"] for x in rows],
                          "Close": [x["c"] for x in rows]}, index=idx).astype(float).sort_index()
        res[sym] = b[(b.index.time >= pd.Timestamp("09:30").time()) & (b.index.time < pd.Timestamp("16:00").time())]
    return res


def price_block(b):
    """السعر وتغيّره عن إغلاق آخر جلسة سابقة، وأعلى وأدنى اليوم. b: شموع 5د لعدة جلسات."""
    if b is None or not len(b):
        return {}
    days = sorted(set(b.index.date))
    t = b[b.index.date == days[-1]]
    prev = b[b.index.date == days[-2]] if len(days) >= 2 else None
    last = float(t["Close"].iloc[-1])
    pc = float(prev["Close"].iloc[-1]) if prev is not None and len(prev) else None
    return dict(price=round(last, 2), prev_close=round(pc, 2) if pc else None,
                change_pct=round((last / pc - 1) * 100, 2) if pc else None,
                day_high=round(float(t["High"].max()), 2), day_low=round(float(t["Low"].min()), 2),
                day=str(days[-1]), time=f"{t.index[-1]:%H:%M}")


def levels(b, price):
    import trader_context as tc
    if b is None or not len(b) or not price:
        return []
    days = sorted(set(b.index.date))
    b = b[b.index.date >= days[-10]] if len(days) > 10 else b
    return tc.level_map(b, price, ratio=1.0, tol=price * LEVEL_TOL_PCT / 100, k=3)


def momentum(px_log, tk):
    """الزخم من آخر قراءة لنقاط بوت الشركات (صعود/هبوط) اليوم."""
    if not len(px_log):
        return None
    d = px_log[px_log["ticker"] == tk]
    if not len(d):
        return None
    r = d.iloc[-1]
    bull, bear = _num(r.get("bull_live")) or 0.0, _num(r.get("bear_live")) or 0.0
    state = "صاعد" if bull - bear >= MOM_EDGE else "هابط" if bear - bull >= MOM_EDGE else "غير حاسم"
    return dict(state=state, bull=bull, bear=bear, time=r.get("time", ""))


def flow(flow_log, tk, day):
    if not len(flow_log):
        return None
    d = flow_log[(flow_log["ticker"] == tk) & (flow_log["time"].str.startswith(day))]
    if not len(d):
        return None
    r = d.iloc[-1]
    c, p = _num(r.get("call_vol")) or 0.0, _num(r.get("put_vol")) or 0.0
    return dict(call_vol=c, put_vol=p, call_pct=round(c / (c + p) * 100) if c + p else None, time=r.get("time", ""))


def news_for(news_log, tk, now, hours=72, n=4):
    if not len(news_log) or "ticker" not in news_log:
        return []
    d = news_log[news_log["ticker"].str.upper() == tk].copy()
    if not len(d):
        return []
    t = pd.to_datetime(d["time_utc"], utc=True, errors="coerce")
    d = d.assign(_t=t)[t >= now - timedelta(hours=hours)].sort_values("_t", ascending=False)
    d = d.drop_duplicates("cluster") if "cluster" in d else d
    return [dict(time=r["time_utc"], title=r.get("title", ""), source=r.get("source", ""), importance=r.get("importance", ""),
                 direction=r.get("direction", "")) for _, r in d.head(n).iterrows()]


def _clean_title(title, source):
    t = str(title or "").strip()
    if source and t.endswith(" - " + source):
        t = t[: -len(source) - 3].strip()
    return t


def translate(titles, now, ask=None, batch=60):
    """ترجمة عربية لعناوين الأخبار مع ذاكرة دائمة؛ يُترجم الجديد فقط بطلب واحد لكل 60 عنواناً. يرجع {العنوان: الترجمة}."""
    try:
        cache = json.load(open(NEWS_AR, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cache = {}
    todo = [t for t in dict.fromkeys(titles) if t and t not in cache]
    if todo:
        if ask is None:
            import news_watch as nw
            ask = lambda text: nw.ask(text, now, schema=TR_SCHEMA, kind="translate", max_tokens=6000)  # noqa: E731
        for s in range(0, len(todo), batch):
            part = todo[s:s + batch]
            text = ("ترجم عناوين الأخبار المالية التالية إلى عربية واضحة ومختصرة كما يكتبها محرر أخبار أسواق. "
                    "أبقِ أسماء الشركات والرموز والأرقام كما هي، ولا تضف شيئاً غير موجود في العنوان. أعد لكل عنوان رقمه.\n"
                    + "\n".join(f"{i}. {t}" for i, t in enumerate(part)))
            res = ask(text) or []
            for it in res if isinstance(res, list) else []:
                if isinstance(it, dict) and 0 <= it.get("i", -1) < len(part) and str(it.get("ar", "")).strip():
                    cache[part[it["i"]]] = str(it["ar"]).strip()
        try:
            if len(cache) > 3000:
                cache = dict(list(cache.items())[-3000:])
            os.makedirs(OUT_DIR, exist_ok=True)
            json.dump(cache, open(NEWS_AR, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass
    return cache


def bot_record(log, tk, n=5):
    """توصيات بوت الشركات على السهم ونتائجها."""
    if not len(log):
        return dict(count=0, closed=0, wins=0, pnl=0.0, recent=[])
    d = log[log["ticker"] == tk]
    pn = pd.to_numeric(d.get("pnl"), errors="coerce") if len(d) else pd.Series(dtype=float)
    done = pn.dropna()
    recent = [dict(time=r["time"], side=r.get("side", ""), strike=_num(r.get("strike")), exp=r.get("exp", ""),
                   price=_num(r.get("price")), result=r.get("result", ""), pnl=_num(r.get("pnl")))
              for _, r in d.tail(n).iloc[::-1].iterrows()]
    return dict(count=int(len(d)), closed=int(len(done)), wins=int((done > 0).sum()), pnl=round(float(done.sum()), 2), recent=recent)


def earnings(tickers, now):
    """موعد الأرباح القادم، يُحدَّث مرة في اليوم (yfinance بطيء)."""
    day = now.astimezone().date().isoformat()
    try:
        c = json.load(open(EARN, encoding="utf-8"))
        if c.get("day") == day:
            return c.get("earn", {})
    except Exception:  # noqa: BLE001
        pass
    out = {}
    try:
        import yfinance as yf
        import stocks_bot as sb
        for tk in tickers:
            d = sb.get_dates(yf.Ticker(tk)).get("earn")
            out[tk] = d.isoformat() if d else None
    except Exception as e:  # noqa: BLE001
        print("earnings:", type(e).__name__)
    try:
        os.makedirs(OUT_DIR, exist_ok=True)
        json.dump({"day": day, "earn": out}, open(EARN, "w", encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pass
    return out


def build(now=None, bars=None, earn=None, tr=None):
    now = now or datetime.now(timezone.utc)
    wl = watchlist()
    tks = sorted(wl)
    bars = bars if bars is not None else fetch_bars(tks, now)
    earn = earn if earn is not None else earnings(tks, now)
    px_log, flow_log, news_log, log = _csv("stocks_live_px_log.csv"), _csv("stocks_flow_log.csv"), _csv("news_watch_log.csv"), _csv("stocks_log.csv")
    rows = []
    for tk in tks:
        b = bars.get(tk)
        p = price_block(b)
        day = p.get("day", "")
        rows.append(dict(ticker=tk, name=wl[tk], **p, levels=levels(b, p.get("price")), momentum=momentum(px_log, tk),
                         flow=flow(flow_log, tk, day) if day else None, news=news_for(news_log, tk, now),
                         earnings=earn.get(tk), bot=bot_record(log, tk)))
    for r in rows:
        for n in r["news"]:
            n["title_en"] = _clean_title(n["title"], n.get("source"))
    try:
        ar = translate([n["title_en"] for r in rows for n in r["news"]], now, ask=tr)
    except Exception as e:  # noqa: BLE001
        print("translate:", type(e).__name__)
        ar = {}
    for r in rows:
        for n in r["news"]:
            n["title"] = ar.get(n["title_en"]) or n["title_en"]
    moms = [r["momentum"]["state"] for r in rows if r.get("momentum")]
    cv = sum((r["flow"] or {}).get("call_vol", 0) for r in rows if r.get("flow"))
    pv = sum((r["flow"] or {}).get("put_vol", 0) for r in rows if r.get("flow"))
    market = dict(up=moms.count("صاعد"), down=moms.count("هابط"), undecided=moms.count("غير حاسم"),
                  call_vol=cv, put_vol=pv, call_pct=round(cv / (cv + pv) * 100) if cv + pv else None)
    movers = [r["ticker"] for r in sorted(rows, key=lambda r: -abs(r.get("change_pct") or 0))]
    return dict(generated=now.isoformat(timespec="seconds"), market=market, movers=movers, stocks=rows,
                note="عرض فقط؛ للمراقبة والاختبار، ليس نصيحة استثمارية.")


def write(snap):
    os.makedirs(OUT_DIR, exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, default=str)
    os.chmod(tmp, 0o644)
    os.replace(tmp, OUT)


def main(argv):
    try:
        snap = build()
        if "--print" in argv:
            print(json.dumps(snap, ensure_ascii=False, indent=1, default=str)[:4000])
        else:
            write(snap)
            print("stocks snapshot:", OUT, len(snap["stocks"]))
    except Exception as e:  # noqa: BLE001
        print("stocks_export failed:", type(e).__name__, e)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
