#!/usr/bin/env python3
"""مراقب خروج V9 اللحظي — ظل يقيس الفرق فقط (H-V9TICK، مسجّل في CLAUDE.md 14/12/2026).

V9 (s0 في مختبر التطور) يفحص الخروج مرة كل دقيقة. هذا الظل يتابع عرض العقد لحظياً من بث Tastytrade (dxlink Quote)
ويسجّل متى كان سيخرج لو فُحص كل تسعيرة: أول عرض ≥ الهدف = «هدف» بسعر الهدف (أمر محدد)، وأول عرض ≤ الوقف = «وقف» بذلك العرض.
لا رسائل ولا تغيير في V9 ولا في المختبر. السجل SPXBOT_DATA/v9_tick/log.csv.

  python v9_tick.py --watch     مهمة طويلة حتى 16:00 نيويورك (المؤقت يعيد تشغيلها بعد أي انقطاع)
  python v9_tick.py --report    التقرير research/v9_tick_results.md
"""
import asyncio
import csv
import json
import os
import random
import sys
import time
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
VID = "s0"
DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
DIR = os.path.join(DATA, "v9_tick")
TRACK = os.path.join(DIR, "track.json")
LOG = os.path.join(DIR, "log.csv")
RESULTS = "research/v9_tick_results.md"
POLL = 5                 # ثوانٍ بين قراءات حالة المختبر
MAX_LATE = 120           # ثوانٍ: بدء البث بعد الدخول بأكثر من هذا = تغطية ناقصة
MAX_GAP = 60             # ثوانٍ: انقطاع البث أثناء الصفقة أكثر من هذا = تغطية ناقصة
MIN_N = 20
COLS = ["day", "key", "symbol", "entry", "tick_exit", "tick_px", "tick_t", "tick_peak", "min_exit_px", "min_exit_t",
        "min_usd", "tick_usd", "diff", "full"]


def key(e):
    return f"{e['t']}|{e['side']}|{e['strike']:g}"


def levels(params, E):
    """(الهدف، الوقف) لصفقة بسعر دخول E من معاملات s0 (exit=tpN، stop=نسبة)."""
    tp = int(str(params.get("exit", "tp100"))[2:] or 100) / 100
    return round(E * (1 + tp), 4), round(E * (1 - params["stop"]), 4)


def on_quote(tr, bid, t_ms):
    """يحدّث صفقة بتسعيرة عرض واحدة. يرجع True إن خرجت الآن. منطق صافٍ."""
    if tr.get("tick_exit") or tr.get("min_done") or bid is None or not bid > 0:
        return False
    if tr.get("trail"):                           # V9.1: الوقف المرفوع من أعلى عرض قبل هذه التسعيرة (كما في الدقيقة)
        import mgt_lab as ml
        lvl = ml.trail_level({"trail": tr["trail"]}, tr["entry"], tr.get("tick_peak") or 0)
        if lvl is not None and bid <= tr["entry"] * lvl + 1e-9:
            tr.update(tick_exit="وقف مرفوع", tick_px=bid, tick_ms=t_ms)
            return True
    tr["tick_peak"] = max(tr.get("tick_peak") or 0, bid)
    if bid >= tr["tp"] - 1e-9:
        tr.update(tick_exit="هدف", tick_px=round(tr["tp"], 2), tick_ms=t_ms)
        return True
    if bid <= tr["sl"] + 1e-9:
        tr.update(tick_exit="وقف", tick_px=bid, tick_ms=t_ms)
        return True
    return False


def finalize(tr, closed):
    """يكمل الصفقة بنتيجة المختبر (الدقيقة). إن لم يلمس اللحظي هدفاً أو وقفاً فنتيجته نتيجة الدقيقة."""
    E = tr["entry"]
    tr.update(min_done=True, min_exit_px=closed.get("exit_px"), min_exit_t=closed.get("exit_t"), min_usd=closed.get("usd"))
    if not tr.get("tick_exit"):
        tr.update(tick_exit="كالدقيقة", tick_px=closed.get("exit_px"), tick_ms=None)
    tr["tick_usd"] = round((tr["tick_px"] - E) * 100, 2) if tr.get("tick_px") is not None else tr["min_usd"]
    tr["diff"] = round(tr["tick_usd"] - (tr["min_usd"] or 0), 2)
    return tr


def row(day, k, tr):
    t = datetime.fromtimestamp(tr["tick_ms"] / 1000, NY).strftime("%H:%M:%S") if tr.get("tick_ms") else ""
    return [day, k, tr["symbol"], tr["entry"], tr["tick_exit"], tr["tick_px"], t, tr.get("tick_peak"), tr["min_exit_px"],
            tr["min_exit_t"], tr["min_usd"], tr["tick_usd"], tr["diff"], int(bool(tr.get("full", True)))]


def sync(track, v, day, now_s):
    """يطابق المتتبَّع مع صفقات s0: يضيف الجديدة ويغلق ما أغلقه المختبر. يرجع (رموز للاشتراك، صفوف للسجل)."""
    new, rows = [], []
    for e in v["open"]:
        if e["tdate"] != day:
            continue
        k = key(e)
        if k not in track:
            tp, sl = levels(v["params"], e["entry"])
            t0 = datetime.fromisoformat(e["t"]).timestamp()
            track[k] = {"symbol": e["symbol"], "entry": e["entry"], "tp": tp, "sl": sl, "trail": v["params"].get("trail"), "from": now_s,
                        "full": now_s - t0 <= MAX_LATE + 60}   # t = دقيقة الدخول (بلا ثوانٍ)
            new.append(e["symbol"])
    for e in v["closed"]:
        k = key(e)
        tr = track.get(k)
        if e["tdate"] == day and tr and not tr.get("min_done"):
            finalize(tr, e)
            rows.append(row(day, k, tr))
    return new, rows


def append_log(rows):
    if not rows:
        return
    os.makedirs(DIR, exist_ok=True)
    new = not os.path.exists(LOG)
    with open(LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(COLS)
        w.writerows(rows)


def load_track(day):
    try:
        d = json.load(open(TRACK, encoding="utf-8"))
        return d["track"] if d.get("day") == day else {}
    except Exception:  # noqa: BLE001
        return {}


def save_track(day, track):
    os.makedirs(DIR, exist_ok=True)
    json.dump({"day": day, "track": track}, open(TRACK, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def lab_s0():
    import mgt_lab as ml
    try:
        lab = json.load(open(ml.STATE, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 — المختبر يكتب الملف الآن؛ نعيد بعد POLL
        print("حالة المختبر:", type(e).__name__, flush=True)
        return None
    return next((x for x in lab.get("strat", []) if x["vid"] == VID), None)


def streamer_symbol(occ, tok):
    """رمز البث لعقد OCC بعرض 6 (مثل 'SPXW  261214C07150000') من Tastytrade، واحتياطاً يُبنى (.SPXW261214C7150)."""
    import live_quotes as lq
    try:
        d = lq._tasty_req(f"/instruments/equity-options/{urllib.parse.quote(occ)}", token=tok).get("data") or {}
        if d.get("streamer-symbol"):
            return d["streamer-symbol"]
    except Exception as e:  # noqa: BLE001
        print("رمز البث:", type(e).__name__, str(e)[:120], flush=True)
    root, rest = occ[:6].strip(), occ[6:]
    return f".{root}{rest[:7]}{float(rest[7:]) / 1000:g}"


async def _watch(qtok, url, track, day, stop_at, tok):
    import websockets
    sym_of = {}                                   # رمز البث ← [مفاتيح الصفقات]
    async with websockets.connect(url, open_timeout=20, max_size=2 ** 24) as ws:
        async def send(m):
            await ws.send(json.dumps(m))
        async def expect(pred, what, secs=20):
            """انتظار رسالة بعينها في المصافحة؛ خطأ أو مهلة ← استثناء فيعيد watch() الاتصال."""
            t_end = time.time() + secs
            while time.time() < t_end:
                m = json.loads(await asyncio.wait_for(ws.recv(), timeout=max(t_end - time.time(), 0.1)))
                if m.get("type") in ("ERROR", "CHANNEL_CLOSED"):
                    raise RuntimeError(f"dxlink أثناء {what}: {str(m)[:150]}")
                if pred(m):
                    return m
            raise RuntimeError(f"مهلة انتظار {what}")
        # المصافحة بالترتيب: SETUP ← AUTH ← تأكيد التفويض ← فتح القناة ← FEED_SETUP (إرسالها دفعة واحدة سبّب «AUTH step missing» 14/12)
        await send({"type": "SETUP", "channel": 0, "version": "0.1-spxbot-v9tick", "keepaliveTimeout": 60, "acceptKeepaliveTimeout": 60})
        await expect(lambda m: m.get("type") == "AUTH_STATE", "حالة التفويض")
        await send({"type": "AUTH", "channel": 0, "token": qtok})
        await expect(lambda m: m.get("type") == "AUTH_STATE" and m.get("state") == "AUTHORIZED", "التفويض")
        await send({"type": "CHANNEL_REQUEST", "channel": 3, "service": "FEED", "parameters": {"contract": "AUTO"}})
        await expect(lambda m: m.get("type") == "CHANNEL_OPENED" and m.get("channel") == 3, "فتح القناة")
        await send({"type": "FEED_SETUP", "channel": 3, "acceptAggregationPeriod": 0, "acceptDataFormat": "FULL",
                    "acceptEventFields": {"Quote": ["eventType", "eventSymbol", "bidPrice", "askPrice", "time"]}})
        print("dxlink: مصافحة مكتملة", flush=True)
        last_ka = last_poll = last_beat = 0.0
        nq = nd = 0
        last_data = time.time()
        opened = True
        while time.time() < stop_at:
            now = time.time()
            if now - last_ka > 30:
                await send({"type": "KEEPALIVE", "channel": 0})
                last_ka = now
            if now - last_poll >= POLL:
                last_poll = now
                v = lab_s0()
                if v:
                    _, rows = sync(track, v, day, now)
                    append_log(rows)
                    for r in rows:
                        print("أُغلقت:", r[1], "اللحظي", r[4], r[5], "الدقيقة", r[8], "الفرق", r[12], flush=True)
                live = {k: tr for k, tr in track.items() if not tr.get("min_done")}
                want = {}
                for k, tr in live.items():
                    if not tr.get("stream"):
                        tr["stream"] = streamer_symbol(tr["symbol"], tok)
                    want.setdefault(tr["stream"], []).append(k)
                add = [s for s in want if s not in sym_of]
                rem = [s for s in sym_of if s not in want]
                if opened and (add or rem):
                    await send({"type": "FEED_SUBSCRIPTION", "channel": 3,
                                "add": [{"type": "Quote", "symbol": s} for s in add],
                                "remove": [{"type": "Quote", "symbol": s} for s in rem]})
                if opened:
                    sym_of = want
                for tr in live.values():
                    tr["alive"] = now
                save_track(day, track)
                if sym_of and now - last_data > 120:   # اشتراك بلا بيانات دقيقتين ← إعادة الاتصال
                    raise RuntimeError("لا بيانات منذ دقيقتين رغم الاشتراك")
                if not sym_of:
                    last_data = now
                if now - last_beat >= 60:          # نبضة تشخيص في السجل كل دقيقة
                    last_beat = now
                    print(f"نبضة: رسائل بيانات {nd}، تسعيرات مطابقة {nq}، اشتراكات {list(sym_of)}", flush=True)
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=1))
            except asyncio.TimeoutError:
                continue
            if msg.get("type") in ("ERROR", "CHANNEL_CLOSED") or (msg.get("type") == "AUTH_STATE" and msg.get("state") != "AUTHORIZED"):
                raise RuntimeError(f"dxlink: {str(msg)[:200]}")
            if msg.get("type") != "FEED_DATA":
                continue
            nd += 1
            last_data = time.time()
            for ev in msg.get("data") or []:
                if not isinstance(ev, dict) or ev.get("eventType") != "Quote":
                    continue
                for k in sym_of.get(ev.get("eventSymbol"), []):
                    tr = track[k]
                    nq += 1
                    if on_quote(tr, ev.get("bidPrice"), ev.get("time") or int(time.time() * 1000)):
                        print("لمس لحظي:", k, tr["tick_exit"], tr["tick_px"], flush=True)
                        save_track(day, track)


def watch(now=None):
    import live_quotes as lq
    now = now or datetime.now(NY)
    end = now.replace(hour=16, minute=0, second=0, microsecond=0)
    if now >= end or now.weekday() >= 5:
        print("خارج الجلسة")
        return 0
    day = now.date().isoformat()
    track = load_track(day)
    stop_at = min(end.timestamp(), time.time() + 345 * 60)
    tok = lq._tasty_token()
    while time.time() < stop_at:
        t_start = time.time()
        for tr in track.values():                 # انقطاع أطول من MAX_GAP أثناء صفقة مفتوحة = تغطية ناقصة
            if not tr.get("min_done") and not tr.get("tick_exit") and t_start - tr.get("alive", t_start) > MAX_GAP:
                tr["full"] = False
        try:
            qt = lq._tasty_req("/api-quote-tokens", token=tok).get("data") or {}
            asyncio.run(_watch(qt["token"], qt["dxlink-url"], track, day, stop_at, tok))
        except Exception as e:  # noqa: BLE001 — انقطاع: إعادة الاتصال
            print("انقطاع:", type(e).__name__, str(e)[:160], flush=True)
            save_track(day, track)
            time.sleep(5 + random.random() * 5)
            tok = lq._tasty_token()
    save_track(day, track)
    return 0


# ---------------------------------------------------------------- التقرير
def report(path=LOG, out=RESULTS, seed=1):
    import numpy as np
    rows = list(csv.DictReader(open(path, encoding="utf-8"))) if os.path.exists(path) else []
    full = [r for r in rows if r["full"] == "1"]
    diffs = [float(r["diff"]) for r in full]
    changed = [r for r in full if abs(float(r["diff"])) > 0.005]
    L = ["# H-V9TICK — خروج V9 لحظياً مقابل كل دقيقة", "",
         f"صفقات مسجّلة {len(rows)}؛ بتغطية كاملة {len(full)} (الحكم بعد {MIN_N}).",
         f"اختلفت النتيجة في {len(changed)}؛ مجموع (اللحظي − الدقيقة) لعقد واحد: **{sum(diffs):+,.0f}$**", ""]
    if len(full) >= 2:
        days = sorted({r["day"] for r in full})
        by = {d: sum(float(r["diff"]) for r in full if r["day"] == d) for d in days}
        rng = np.random.default_rng(seed)
        bs = [sum(by[d] for d in rng.choice(days, len(days))) for _ in range(5000)]
        lo, hi = np.percentile(bs, [5, 95])
        L.append(f"فاصل 90% (إعادة معاينة الأيام): [{lo:+,.0f}، {hi:+,.0f}]$")
        if len(full) >= MIN_N:
            v = "اللحظي أفضل ✅" if lo > 0 else ("اللحظي أسوأ ❌" if hi < 0 else "لا فرق مهم")
            L.append(f"**الحكم: {v}**")
        else:
            L.append("الحكم: عينة غير كافية بعد.")
    L += ["", "| اليوم | الصفقة | الدخول | اللحظي | الدقيقة | الفرق | تغطية |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['day']} | {r['key'][11:16]} {r['key'].split('|', 1)[1]} | {float(r['entry']):.2f} | "
                 f"{r['tick_exit']} {r['tick_px']} {r['tick_t']} | {r['min_exit_px']} {r['min_exit_t']} | "
                 f"{float(r['diff']):+,.0f}$ | {'كاملة' if r['full'] == '1' else 'ناقصة'} |")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    open(out, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))
    return L


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--report" in a:
        report()
    else:
        sys.exit(watch())
