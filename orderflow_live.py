#!/usr/bin/env python3
"""الأوردر فلو الحي لـES (H-CVDMATAR-FWD، مسجّل في CLAUDE.md 13/12/2026 قبل البناء).

  --record  يسجّل شريط صفقات ES (TimeAndSale بجهة المنفّذ) من بث Tastytrade لساعات الجلسة في SPXBOT_DATA/orderflow_live/<يوم>.csv
  --eval    بعد الإغلاق: شموع 5د من التسجيل + تاريخ Databento ← إشارات 15د بتعريف research/cvd_matar_study حرفياً ← سجل الظل والتقرير
  state_text()  حالة 15د الآن لأداة B (معلومة لا أمر).
لا رسائل ولا تداول. أي فشل في state_text يرجع نصاً «تعذر».
"""
import asyncio
import csv
import json
import os
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "research"))
NY = ZoneInfo("America/New_York")
DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
LIVE = os.path.join(DATA, "orderflow_live")
HIST = [os.path.join(DATA, "research", "orderflow_rep", "bars_5m.csv"), os.path.join(DATA, "research", "orderflow", "bars_5m.csv")]
HIST_END = "2026-12-11"
SHADOW = os.path.join(LIVE, "shadow_15m.csv")
REPORT = os.path.join(ROOT, "research", "cvd15_shadow_results.md")
SHADOW_SCORE = os.path.join(LIVE, "shadow_score.csv")
# H-OFSCORE على 248 يوماً (research/of_score_results.md): متوسط R لكل عدد نقاط (صفقات)
SCORE_HIST = {0: (-0.08, 48), 1: (-0.26, 143), 2: (0.08, 177), 3: (-0.09, 122), 4: (0.23, 54), 5: (0.60, 10)}
FIELDS = ["eventType", "eventSymbol", "time", "price", "size", "aggressorSide", "spreadLeg", "validTick", "type"]
MAX_MIN = 345


# ---------------------------------------------------------------- التسجيل
def es_symbol(tok, today):
    """رمز البث لعقد ES الأعلى حجماً: الأقرب انتهاءً ما لم يبقَ له < 9 أيام."""
    import urllib.parse
    import live_quotes as lq
    q = urllib.parse.urlencode({"product-code[]": "ES"})
    items = (lq._tasty_req(f"/instruments/futures?{q}", token=tok).get("data") or {}).get("items") or []
    items = sorted((x for x in items if x.get("expiration-date") and x.get("streamer-symbol")), key=lambda x: x["expiration-date"])
    for x in items:
        if (datetime.fromisoformat(x["expiration-date"][:10]).date() - today).days >= 9:
            return x["streamer-symbol"]
    return items[-1]["streamer-symbol"] if items else None


def _last_ts(path):
    if not os.path.exists(path):
        return None
    last = None
    with open(path, encoding="utf-8") as f:
        for row in csv.reader(f):
            if row and row[0].isdigit():
                last = int(row[0])
    return last


async def _record(sym, qtok, url, path, since_ms, stop_at):
    import websockets
    new = not os.path.exists(path)
    n = 0
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["ms", "price", "size", "side"])
        async with websockets.connect(url, open_timeout=20, max_size=2 ** 24) as ws:
            async def send(m):
                await ws.send(json.dumps(m))
            await send({"type": "SETUP", "channel": 0, "version": "0.1-spxbot-of", "keepaliveTimeout": 60, "acceptKeepaliveTimeout": 60})
            await send({"type": "AUTH", "channel": 0, "token": qtok})
            await send({"type": "CHANNEL_REQUEST", "channel": 3, "service": "FEED", "parameters": {"contract": "AUTO"}})
            await send({"type": "FEED_SETUP", "channel": 3, "acceptAggregationPeriod": 0, "acceptDataFormat": "FULL",
                        "acceptEventFields": {"TimeAndSale": FIELDS}})
            await send({"type": "FEED_SUBSCRIPTION", "channel": 3, "reset": True,
                        "add": [{"type": "TimeAndSale", "symbol": sym, "fromTime": since_ms}]})
            last_ka = time.time()
            while time.time() < stop_at:
                if time.time() - last_ka > 30:
                    await send({"type": "KEEPALIVE", "channel": 0})
                    last_ka = time.time()
                try:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
                except asyncio.TimeoutError:
                    continue
                if msg.get("type") != "FEED_DATA":
                    continue
                for ev in msg.get("data") or []:
                    if not isinstance(ev, dict) or ev.get("eventType") != "TimeAndSale":
                        continue
                    if ev.get("spreadLeg") or ev.get("validTick") is False or ev.get("type") not in (None, "NEW"):
                        continue
                    ms, px, sz = ev.get("time"), ev.get("price"), ev.get("size")
                    if not ms or ms <= since_ms or not isinstance(px, (int, float)) or not sz or px != px:
                        continue
                    side = {"BUY": "B", "SELL": "A"}.get(ev.get("aggressorSide"), "N")   # اصطلاح Databento: B مشترٍ عدواني
                    w.writerow([int(ms), px, int(sz), side])
                    n += 1
                fh.flush()
    return n


def record(now=None):
    """يسجّل حتى 16:00 نيويورك أو MAX_MIN دقيقة؛ يكمل من آخر وقت مسجّل اليوم."""
    import live_quotes as lq
    now = now or datetime.now(NY)
    start = now.replace(hour=9, minute=30, second=0, microsecond=0)
    end = now.replace(hour=16, minute=0, second=0, microsecond=0)
    if now >= end or now.weekday() >= 5:
        print("خارج الجلسة")
        return 0
    os.makedirs(LIVE, exist_ok=True)
    path = os.path.join(LIVE, f"{now.date()}.csv")
    stop_at = min(end.timestamp(), time.time() + MAX_MIN * 60)
    tok = lq._tasty_token()
    sym = es_symbol(tok, now.date())
    total = 0
    while time.time() < stop_at:
        try:
            qt = lq._tasty_req("/api-quote-tokens", token=tok).get("data") or {}
            since = _last_ts(path) or int(start.timestamp() * 1000) - 1
            total += asyncio.run(_record(sym, qt["token"], qt["dxlink-url"], path, since, stop_at))
        except Exception as e:  # noqa: BLE001 — انقطاع: إعادة الاتصال بعد 10 ثوانٍ والإكمال من آخر وقت
            print("انقطاع:", type(e).__name__, str(e)[:160], flush=True)
            time.sleep(10)
            tok = lq._tasty_token()
    print(f"سُجّل {total} صفقة لـ{sym} في {path}")
    return 0


# ---------------------------------------------------------------- الشموع
def day_bars(path, day):
    """شموع 5د (o,h,l,c,v,buy,sell,n) من ملف تسجيل يوم، لساعات 09:30–16:00 فقط."""
    df = pd.read_csv(path)
    if df.empty:
        return pd.DataFrame()
    df = df.drop_duplicates()
    t = pd.to_datetime(df["ms"], unit="ms", utc=True).dt.tz_convert("America/New_York")
    hm = t.dt.hour * 60 + t.dt.minute
    df, t = df[(hm >= 570) & (hm < 960)], t[(hm >= 570) & (hm < 960)]
    df = df.assign(bar=t.dt.floor("5min"), size=df["size"].astype("int64"))
    df["buy"] = df["size"].where(df["side"] == "B", 0)
    df["sell"] = df["size"].where(df["side"] == "A", 0)
    g = df.sort_values("ms").groupby("bar")
    b = pd.DataFrame({"o": g["price"].first(), "h": g["price"].max(), "l": g["price"].min(), "c": g["price"].last(),
                      "v": g["size"].sum(), "buy": g["buy"].sum(), "sell": g["sell"].sum(), "n": g.size()})
    b["day"] = day
    return b.reset_index().rename(columns={"bar": "t"})


def gaps(b):
    """أطول فجوة بالدقائق بين شموع اليوم (تسجيل ناقص)."""
    if len(b) < 2:
        return 999
    t = pd.to_datetime(b["t"])
    return float(t.diff().dt.total_seconds().max() / 60) - 5


def live_days():
    if not os.path.isdir(LIVE):
        return []
    return sorted(f[:-4] for f in os.listdir(LIVE) if f[:4].isdigit() and f.endswith(".csv") and f[:-4] > HIST_END)


def all_bars(today_partial=None):
    """تاريخ Databento + الأيام المسجّلة (الكاملة)، وتسجيل اليوم الجاري إن طُلب. يرجع (df، قائمة أيام مستبعدة)."""
    import cvd_matar_study as cm
    parts, bad = [p for p in HIST if os.path.exists(p)], []
    frames = [pd.read_csv(p) for p in parts]
    for d in live_days():
        b = day_bars(os.path.join(LIVE, f"{d}.csv"), d)
        if b.empty:
            continue
        if d != today_partial and (gaps(b) > 10 or len(b) < 70):
            bad.append(d)
            continue
        b["t"] = b["t"].astype(str)
        frames.append(b)
    tmp = os.path.join(LIVE, ".all_bars.csv")
    os.makedirs(LIVE, exist_ok=True)
    pd.concat(frames, ignore_index=True).to_csv(tmp, index=False)
    return cm.load(tmp), bad


# ---------------------------------------------------------------- الظل
def evaluate():
    import cvd_matar_study as cm
    b5, bad = all_bars()
    h1 = cm.resample(b5, 60)
    h1["sma"] = h1["c"].rolling(50).mean()
    daily = b5.groupby("day").agg(h=("h", "max"), l=("l", "min"))
    ev = cm.events(b5, 15, h1, daily)
    fwd = ev[(ev["day"] > HIST_END) & ev["div"]].copy()
    ctl = ev[(ev["day"] > HIST_END) & ~ev["div"]]
    fwd.to_csv(SHADOW, index=False)
    days = [d for d in live_days() if d not in bad]
    L = ["# ظل تباعد 15د الأمامي (H-CVDMATAR-FWD، نتائج آلية)", "",
         f"- أيام مسجّلة صالحة: {len(days)}" + (f"؛ مستبعدة لنقص التسجيل: {', '.join(bad)}" if bad else "") + ".",
         "- القواعد: research/cvd_matar_study.py بلا تعديل (اتجاه الساعة SMA50، قاع/قمة تصحيح قرب مستوى 10 أيام، تباعد CVD، وقف بتيك، هدف 2R).", ""]
    if len(fwd):
        L += [f"- صفقات التباعد الأمامية: {len(fwd)}، متوسط {fwd['r'].mean():+.2f}R، رابحة {(fwd['r'] > 0).mean() * 100:.0f}%، "
              f"مجموع {fwd['r'].sum():+.1f}R.",
              f"- الضابطة (بلا تباعد): {len(ctl)}" + (f"، متوسط {ctl['r'].mean():+.2f}R." if len(ctl) else "."), "",
              "| اليوم | الجهة | R |", "|---|---|---|"]
        L += [f"| {r.day} | {'شراء' if r.side == 'lo' else 'بيع'} | {r.r:+.2f} |" for r in fwd.itertuples()]
    else:
        L.append("- لا صفقات أمامية بعد (المتوقع نحو صفقة كل 6 أيام).")
    n = len(fwd)
    if n >= 30:
        rng = np.random.default_rng(7)
        by = {d: g["r"].to_numpy() for d, g in fwd.groupby("day")}
        ks = list(by)
        m = [np.concatenate([by[k] for k in rng.choice(ks, len(ks))]).mean() for _ in range(10000)]
        lo = float(np.percentile(m, 5))
        ok = lo > 0 and (fwd["r"] > 0).mean() >= 0.45
        L += ["", f"**الحكم الأمامي:** {'✅ صمدت' if ok else '❌ لم تصمد'} (حد 90% الأدنى {lo:+.2f}R)."]
    else:
        L += ["", f"⚖️ لا حكم قبل 30 صفقة أمامية ({n} حتى الآن)."]
    L += score_section(b5, h1, daily)
    open(REPORT, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


def score_section(b5, h1, daily):
    """H-OFSCORE-FWD: كون النقاط على الأيام الأمامية فقط، بتعريف research/of_score_study.py حرفياً."""
    import of_score_study as os_
    ev = os_.events(b5, h1, daily, os_.absorb_q(b5))
    fwd = ev[ev["day"] > HIST_END].copy()
    fwd.to_csv(SHADOW_SCORE, index=False)
    L = ["", "## نقاط الأوردر فلو الأمامية (H-OFSCORE-FWD)", "",
         f"- حالات أمامية: {len(fwd)} (الحكم عند 150)."]
    if len(fwd):
        L += ["", "| النقاط | صفقات | متوسط R | التاريخ (248 يوماً) |", "|---|---|---|---|"]
        for k in range(6):
            g = fwd[fwd["score"] == k]["r"]
            L.append(f"| {k} | {len(g)} | {g.mean():+.2f} | {SCORE_HIST[k][0]:+.2f} ({SCORE_HIST[k][1]}) |" if len(g)
                     else f"| {k} | 0 | — | {SCORE_HIST[k][0]:+.2f} ({SCORE_HIST[k][1]}) |")
        sl = os_.slope(fwd)
        L.append(f"- الميل الأمامي: {sl:+.3f}R لكل نقطة (التاريخ +0.102).")
        if len(fwd) >= 150:
            lo, _ = os_.boot_slope(fwd)
            rng = np.random.default_rng(7)
            days = fwd["day"].unique()
            by = {d: g for d, g in fwd.groupby("day")}
            sls = [os_.slope(pd.concat([by[d] for d in rng.choice(days, len(days))])) for _ in range(10000)]
            lo90 = float(np.nanpercentile(sls, 5))
            L.append(f"**الحكم الأمامي للنقاط:** {'✅ صمد' if lo90 > 0 else '❌ لم يصمد'} (حد 90% الأدنى للميل {lo90:+.3f}).")
    return L


# ---------------------------------------------------------------- أداة B
def _pivots(b, side, upto):
    """قمم/قيعان حقيقية (2 قبل و2 بعد) مكتملة قبل upto (فهرس آخر شمعة مكتملة)."""
    x = b["l"].to_numpy() if side == "lo" else b["h"].to_numpy()
    out = []
    for i in range(2, upto - 2):
        w = [x[i - 2], x[i - 1], x[i + 1], x[i + 2]]
        if (side == "lo" and x[i] < min(w)) or (side == "hi" and x[i] > max(w)):
            out.append(i)
    return out


def state_text(now=None):
    try:
        import cvd_matar_study as cm
        now = now or datetime.now(NY)
        today = str(now.date())
        b5, _ = all_bars(today_partial=today)
        if b5.empty:
            return "لا بيانات أوردر فلو."
        h1 = cm.resample(b5, 60)
        h1["sma"] = h1["c"].rolling(50).mean()
        b = cm.resample(b5, 15)
        done = b[b["end"] <= b5["t"].iloc[-1] + pd.Timedelta(minutes=5)]
        k = len(done)
        if k < 6:
            return "بيانات 15د غير كافية بعد."
        last_t = b5["t"].iloc[-1] + pd.Timedelta(minutes=5)
        lag = (pd.Timestamp(now) - last_t).total_seconds() / 60
        tr = cm.trend_at(h1, last_t)
        daily = b5.groupby("day").agg(h=("h", "max"), l=("l", "min"))
        days = [d for d in sorted(daily.index) if d < today][-10:]
        lv_lo, lv_hi = daily.loc[days, "l"].to_numpy(), daily.loc[days, "h"].to_numpy()
        import of_score_study as os_
        b30 = cm.resample(b5, 30)
        t5 = b5["t"].dt.tz_convert("UTC").dt.tz_localize(None).to_numpy()
        d5 = b5["d"].to_numpy(float)
        aq = os_.absorb_q(b5).get(today) or os_.absorb_q(pd.concat([b5, b5.iloc[-1:].assign(day="9999")])).get("9999")
        stale = str(last_t.date()) != today
        L = [f"ES (عقد الأعلى حجماً) — " + (f"بيانات آخر جلسة مسجّلة ({last_t.date()} حتى {last_t.strftime('%H:%M')})؛ لا تسجيل لليوم بعد"
                                              if stale else f"آخر شمعة مسجّلة حتى {last_t.strftime('%H:%M')} نيويورك"
                                              + (f" (تأخر البث ≈{lag:.0f} دقيقة)" if lag > 2 else "")),
             f"اتجاه الساعة (SMA50): {'صاعد' if tr > 0 else 'هابط' if tr < 0 else 'غير محدد'}؛ آخر سعر {done['c'].iat[-1]:.2f}؛ "
             f"CVD الآن {done['cvd'].iat[-1]:+,.0f}"]
        for side, nm, lv in (("lo", "القيعان", lv_lo), ("hi", "القمم", lv_hi)):
            pv = _pivots(done.reset_index(drop=True), side, k)[-2:]
            if len(pv) < 2:
                continue
            p, i = pv
            px = done["l" if side == "lo" else "h"].to_numpy()
            cv = done["cvd"].to_numpy()
            new_ext = px[i] < px[p] if side == "lo" else px[i] > px[p]
            div = (cv[i] > cv[p]) if side == "lo" else (cv[i] < cv[p])
            near = bool(np.any(np.abs(px[i] / lv - 1) <= cm.NEAR)) if len(lv) else False
            aligned = (tr > 0) if side == "lo" else (tr < 0)
            sig = new_ext and div and near and aligned
            sc = ""
            if new_ext:
                up = side == "lo"
                ab = os_.absorb_at(t5, d5, done["t"].iat[i], done["end"].iat[i], up, aq) if aq else False
                d30 = os_.div30_at(b30, done["t"].iat[i], done["t"].iat[p], up)
                n = int(div) + int(aligned) + int(near) + int(ab) + int(d30)
                m, c = SCORE_HIST[n]
                sc = (f" | النقاط {n}/5 (تباعد15 {'✓' if div else '✗'}، اتجاه {'✓' if aligned else '✗'}، مستوى {'✓' if near else '✗'}، "
                      f"امتصاص {'✓' if ab else '✗'}، تباعد30 {'✓' if d30 else '✗'}) — تاريخياً {m:+.2f}R ({c} حالة)")
            L.append(f"آخر {nm} 15د: {done['end'].iat[p].strftime('%m-%d %H:%M')} @ {px[p]:.2f} (CVD {cv[p]:+,.0f}) ← "
                     f"{done['end'].iat[i].strftime('%m-%d %H:%M')} @ {px[i]:.2f} (CVD {cv[i]:+,.0f}): "
                     f"{'طرف جديد' if new_ext else 'ليس طرفاً جديداً'}، {'تباعد' if div else 'بلا تباعد'}، "
                     f"{'قرب مستوى 10 أيام' if near else 'بعيد عن مستويات 10 أيام'}، {'مع' if aligned else 'ضد'} اتجاه الساعة"
                     + (" ⇐ **الإشارة المختبرة مكتملة**" if sig else "") + sc)
        L.append("مستويات 10 أيام (ES): قيعان " + ", ".join(f"{x:.2f}" for x in sorted(set(lv_lo))[:4])
                 + " | قمم " + ", ".join(f"{x:.2f}" for x in sorted(set(lv_hi))[-4:]))
        L.append("النقاط (H-OFSCORE): كل أداة متفقة تضيف ≈+0.10R تاريخياً؛ ≥4 نقاط +0.29R مقابل ≤1 −0.22R. السلّم غير منتظم "
                 "(3 نقاط −0.09)، وتُقاس الآن أمامياً. تُحسب فقط عند طرف جديد يكسر السابق.")
        L.append("ملاحظة: أسعار ES وليست SPX (الفرق بينهما ثابت تقريباً خلال اليوم). معلومة لا أمر؛ الدليل في المكتبة: orderflow_guide_ar.md.")
        return "\n".join(L)
    except Exception as e:  # noqa: BLE001
        return f"تعذرت قراءة الأوردر فلو: {type(e).__name__}: {e}"


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--record" in a:
        sys.exit(record())
    if "--eval" in a:
        sys.exit(evaluate())
    print(state_text())
