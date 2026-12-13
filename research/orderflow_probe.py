#!/usr/bin/env python3
"""فاحص بيانات الأوردر فلو من بث Tastytrade (dxLink) — قراءة فقط، لا يرسل ولا يغيّر شيئاً.

السؤال: هل يصل لحسابنا شريط الصفقات (TimeAndSale) بجهة المنفّذ (aggressorSide) لـSPY وعقود ES،
وهل يعطي البث تاريخاً قريباً (fromTime) يمكن تجميعه؟ لا فرضية ولا حكم هنا: فحص بيانات فقط.
تشغيل: python research/orderflow_probe.py [ثوانٍ=20] [ساعات للخلف=2]
"""
import asyncio
import json
import os
import sys
import time
import urllib.parse
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import live_quotes as lq  # noqa: E402
import websockets  # noqa: E402

FIELDS = {"TimeAndSale": ["eventType", "eventSymbol", "time", "price", "size", "aggressorSide", "exchangeCode", "bidPrice", "askPrice"],
          "Trade": ["eventType", "eventSymbol", "price", "size", "dayVolume"],
          "Quote": ["eventType", "eventSymbol", "bidPrice", "askPrice", "bidSize", "askSize"]}


def es_symbol(tok):
    """رمز البث لأقرب عقد ES نشط (من قائمة العقود). None إن تعذر."""
    try:
        q = urllib.parse.urlencode({"product-code[]": "ES"})
        items = (lq._tasty_req(f"/instruments/futures?{q}", token=tok).get("data") or {}).get("items") or []
        act = sorted((x for x in items if x.get("active-month") or x.get("is-tradeable")), key=lambda x: x.get("expiration-date") or "")
        return (act[0] if act else (items[0] if items else {})).get("streamer-symbol")
    except Exception as e:  # noqa: BLE001
        print("ES: تعذر جلب الرمز:", type(e).__name__, str(e)[:120])
        return None


async def probe(secs, hours):
    tok = lq._tasty_token()
    qt = lq._tasty_req("/api-quote-tokens", token=tok).get("data") or {}
    url, qtok = qt.get("dxlink-url"), qt.get("token")
    print("رابط البث:", url, "| رمز البث موجود:", bool(qtok), "| level:", qt.get("level"))
    es = es_symbol(tok)
    print("رمز ES:", es)
    syms = ["SPY"] + ([es] if es else [])
    since = int((time.time() - hours * 3600) * 1000)
    seen, sides, samples = Counter(), Counter(), {}
    async with websockets.connect(url, open_timeout=15) as ws:
        async def send(m):
            await ws.send(json.dumps(m))
        await send({"type": "SETUP", "channel": 0, "version": "0.1-spxbot-probe", "keepaliveTimeout": 60, "acceptKeepaliveTimeout": 60})
        await send({"type": "AUTH", "channel": 0, "token": qtok})
        await send({"type": "CHANNEL_REQUEST", "channel": 3, "service": "FEED", "parameters": {"contract": "AUTO"}})
        await send({"type": "FEED_SETUP", "channel": 3, "acceptAggregationPeriod": 0.1, "acceptDataFormat": "FULL", "acceptEventFields": FIELDS})
        add = []
        for s in syms:
            add += [{"type": "TimeAndSale", "symbol": s, "fromTime": since}, {"type": "Trade", "symbol": s}, {"type": "Quote", "symbol": s}]
        await send({"type": "FEED_SUBSCRIPTION", "channel": 3, "reset": True, "add": add})
        end = time.time() + secs
        while time.time() < end:
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=max(0.1, end - time.time())))
            except asyncio.TimeoutError:
                break
            t = msg.get("type")
            if t in ("AUTH_STATE", "CHANNEL_OPENED", "ERROR", "FEED_CONFIG"):
                print(t, {k: v for k, v in msg.items() if k not in ("type", "token")})
            if t == "KEEPALIVE":
                await send({"type": "KEEPALIVE", "channel": 0})
            if t == "FEED_DATA":
                for ev in msg.get("data") or []:
                    if not isinstance(ev, dict):
                        continue
                    k = (ev.get("eventType"), ev.get("eventSymbol"))
                    seen[k] += 1
                    samples.setdefault(k, ev)
                    if ev.get("eventType") == "TimeAndSale":
                        sides[(ev.get("eventSymbol"), ev.get("aggressorSide"))] += 1
    print("\n== الأحداث المستلمة (النوع، الرمز): العدد")
    for k, n in sorted(seen.items(), key=lambda x: str(x[0])):
        print(k, n, "| مثال:", json.dumps(samples[k], ensure_ascii=False)[:220])
    print("\n== جهة المنفّذ في شريط الصفقات:", dict(sides) or "لا شيء")


if __name__ == "__main__":
    a = sys.argv[1:]
    asyncio.run(probe(float(a[0]) if a else 20, float(a[1]) if len(a) > 1 else 2))
