#!/usr/bin/env python3
"""لقطة «SPX الآن» لمنصة مكتب التداول (H-PLATFORM1، 4/12/2026).

عرض فقط: يقرأ حالة وسجلات المتداول الذكي A/B وتوصيات البوت والأخبار، ويكتب
SPXBOT_DATA/platform/spx_now.json (مقروء للجميع، خارج git). لا يغيّر أي قرار ولا يرسل شيئاً.
يُشغَّل بعد ai_trader في نفس المهمة؛ يخرج دائماً برمز 0 حتى لا يوقف حفظ ملفات المتداول.
تشغيل: python platform_export.py [--print]
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
OUT_DIR = os.path.join(DATA, "platform")
OUT = os.path.join(OUT_DIR, "spx_now.json")
TRADERS = {"A": ("ai_trader_state.json", "ai_trader_log.csv", "المتداول A (المرجع)"),
           "B": ("ai_trader_b_state.json", "ai_trader_b_log.csv", "المتداول B (المتعلّم)")}


def _json(name, default=None):
    try:
        return json.load(open(os.path.join(ROOT, name), encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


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


def _factors(raw):
    try:
        fs = json.loads(raw) if raw else []
    except ValueError:
        return []
    return [dict(name=f.get("name", ""), reading=f.get("reading", ""), direction=f.get("direction", ""),
                 weight=f.get("weight", ""), used=bool(f.get("used"))) for f in fs if isinstance(f, dict)]


def _pos(p):
    return {k: p.get(k) for k in ("id", "under", "side", "strike", "expiry", "qty", "entry", "time", "stop", "target",
                                  "exit", "exit_time", "why", "pnl", "invalidation")}


def trader(key):
    sfile, lfile, title = TRADERS[key]
    st = _json(sfile, {}) or {}
    log = _csv(lfile)
    closed = st.get("closed") or []
    day = st.get("day") or ""
    pnls = [c.get("pnl") or 0 for c in closed]
    out = dict(title=title, day=day, cash=st.get("cash"), start_cash=st.get("start_cash"),
               decisions_today=st.get("decisions_today", 0),
               open=[_pos(p) for p in (st.get("positions") or [])],
               today=[_pos(c) for c in closed if str(c.get("time", ""))[:10] == day],
               recent=[_pos(c) for c in closed[-5:]][::-1],
               total_pnl=round(sum(pnls), 2), trades=len(closed),
               wins=sum(1 for x in pnls if x > 0), losses=sum(1 for x in pnls if x < 0), last=None)
    if len(log):
        r = log.iloc[-1]
        out["last"] = dict(time=r.get("time", ""), spy=_num(r.get("spot")), action=r.get("action", ""),
                           side=r.get("side", ""), strike=r.get("strike", ""), expiry=r.get("expiry", ""),
                           price=_num(r.get("price")), confidence=_num(r.get("confidence")),
                           market_read=r.get("market_read", ""), factors=_factors(r.get("factors", "")),
                           reason=r.get("why_contract") or r.get("wait_reason") or "",
                           invalidation=r.get("invalidation", ""))
        buys = log[log["action"] == "شراء"].tail(5)
        out["buys"] = [dict(time=b["time"], side=b["side"], strike=b["strike"], price=_num(b["price"]),
                            reason=b.get("why_contract", "")) for _, b in buys.iloc[::-1].iterrows()]
    return out


def bot():
    st = _json("bot_state.json", {}) or {}
    day = st.get("date", "")
    z = _csv("zero_dte_log.csv")
    recs = []
    if len(z) and "date" in z:
        for _, r in z[z["date"] == day].iterrows():
            recs.append({k: r.get(k, "") for k in ("time", "symbol", "side", "strike", "price") if k in z.columns})
    reasons = sorted((st.get("reason_counts") or {}).items(), key=lambda kv: -kv[1])[:4]
    return dict(day=day, runs=st.get("runs", 0), signals=st.get("signals", 0), best_side=st.get("best_side", ""),
                best_edge=st.get("best_edge"), recs=recs, top_reasons=[[k, v] for k, v in reasons])


def news(now, hours=36, n=10):
    d = _csv("news_watch_log.csv")
    if not len(d):
        return []
    d = d[d["importance"].isin(["medium", "high"])].copy()
    t = pd.to_datetime(d["time_utc"], utc=True, errors="coerce")
    d = d[t >= now - timedelta(hours=hours)]
    d = d.assign(_t=t).sort_values("_t", ascending=False).drop_duplicates("cluster").head(n)
    return [dict(time=r["time_utc"], topic=r.get("topic", ""), title=r.get("title", ""), source=r.get("source", ""),
                 scope=r.get("scope", ""), ticker=r.get("ticker", ""), importance=r["importance"],
                 direction=r.get("direction", "")) for _, r in d.iterrows()]


def mirror(n=12):
    """تنفيذ B الفعلي على حساب Alpaca الورقي (H-BMIRROR)."""
    try:
        d = pd.read_csv(os.path.join(DATA, "b_mirror_log.csv"), dtype=str, keep_default_na=False)
    except Exception:  # noqa: BLE001
        d = pd.DataFrame()
    try:
        st = json.load(open(os.path.join(DATA, "b_mirror_state.json"), encoding="utf-8"))
    except Exception:  # noqa: BLE001
        st = {}
    rows = [{k: r.get(k, "") for k in ("time", "b_id", "action", "symbol", "qty", "b_price", "status", "fill_price", "note")}
            for _, r in d.tail(n).iloc[::-1].iterrows()] if len(d) else []
    return dict(account="PA3Z8V8XL", open=[dict(v, id=k) for k, v in (st.get("open") or {}).items()], log=rows)


def _today_rows(name, day, col="time", prefix=True):
    d = _csv(name)
    if not len(d) or col not in d:
        return d.iloc[0:0] if len(d) else d
    return d[d[col].str.startswith(day)] if prefix else d[d[col] == day]


def market(day):
    """للشارت: نسبة SPX/SPY، ميل الاتجاه، السيولة (الجدران/الغاما/الدلتا)، مستويات اليوم المتوقعة."""
    out = dict(ratio=None, bias=None, flow=None, flow_hist=[], levels=None)
    lb = _csv("live_bars_log.csv")
    if len(lb):
        ok = lb[lb.get("status", "") == "ok"] if "status" in lb else lb
        if len(ok):
            r = ok.iloc[-1]
            out["ratio"] = _num(r.get("ratio"))
            if str(r.get("time", "")).startswith(day):
                out["bias"] = dict(time=r.get("time", ""), spx=_num(r.get("S_live")), bull=_num(r.get("bull_live")),
                                   bear=_num(r.get("bear_live")), side=r.get("side_live", ""), r30=_num(r.get("r30_live")))
    fl = _today_rows("spx_flow_log.csv", day, "date", prefix=False)
    if len(fl):
        r = fl.iloc[-1]
        out["flow"] = {k: (_num(r.get(k)) if k != "time" else r.get(k)) for k in
                       ("time", "spot", "call_wall", "put_wall", "vol_call_wall", "vol_put_wall", "net_gex_m", "flip",
                        "call_prem", "put_prem", "net_delta")}
        out["flow_hist"] = [dict(time=x["time"], net_delta=_num(x.get("net_delta")), call_prem=_num(x.get("call_prem")),
                                 put_prem=_num(x.get("put_prem"))) for _, x in fl.tail(80).iterrows()]
    lv = _today_rows("levels_log.csv", day)
    if len(lv):
        r = lv.iloc[-1]
        out["levels"] = {k: (_num(r.get(k)) if k != "time" else r.get(k)) for k in
                         ("time", "support", "resistance", "gravity", "flip", "em_1h", "em_rest", "atm_iv")}
    return out


def markers(day):
    """علامات الشارت: دخول/خروج A وB اليوم، وتوصيات v9."""
    out = []
    for key in ("A", "B"):
        sfile, _, _ = TRADERS[key]
        st = _json(sfile, {}) or {}
        for p in (st.get("positions") or []) + (st.get("closed") or []):
            if str(p.get("time", ""))[:10] == day:
                out.append(dict(who=key, kind="in", time=p["time"], side=p.get("side", ""), strike=p.get("strike"),
                                price=p.get("entry")))
            if str(p.get("exit_time", ""))[:10] == day:
                out.append(dict(who=key, kind="out", time=p["exit_time"], side=p.get("side", ""), strike=p.get("strike"),
                                price=p.get("exit"), pnl=p.get("pnl")))
    z = _csv("zero_dte_log.csv")
    if len(z) and "date" in z:
        for _, r in z[z["date"] == day].iterrows():
            out.append(dict(who="v9", kind="sig", time=f"{day}T{str(r.get('time', ''))[:5]}", side=r.get("side", ""),
                            strike=_num(r.get("strike"))))
    return out


def build(now=None):
    now = now or datetime.now(timezone.utc)
    a, b = trader("A"), trader("B")
    last = b.get("last") or a.get("last") or {}
    return dict(generated=now.isoformat(timespec="seconds"), spy=last.get("spy"), traders=dict(A=a, B=b),
                bot=bot(), news=news(now), mirror=mirror(),
                market=market(b.get("day") or a.get("day") or ""), markers=markers(b.get("day") or a.get("day") or ""),
                note="عرض فقط؛ تداول ورقي للمراقبة والاختبار، ليس نصيحة استثمارية.")


def write(snap):
    os.makedirs(OUT_DIR, exist_ok=True)
    os.chmod(OUT_DIR, 0o755)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False)
    os.chmod(tmp, 0o644)
    os.replace(tmp, OUT)


def main(argv):
    try:
        snap = build()
        if "--print" in argv:
            print(json.dumps(snap, ensure_ascii=False, indent=1)[:4000])
        else:
            write(snap)
            print("platform snapshot:", OUT)
    except Exception as e:  # noqa: BLE001
        print("platform_export failed:", type(e).__name__, e)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
