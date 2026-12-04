"""H-STOCKSDESK (5/12/2026): لقطة الشركات للمنصة وقراءة الوكيل عند الطلب."""
from datetime import datetime, timedelta, timezone

import pandas as pd

import stock_reading as sr
import stocks_export as se

NOW = datetime(2026, 12, 4, 19, 0, tzinfo=timezone.utc)


def _bars(base):
    idx = pd.date_range("2026-12-03 09:30", periods=20, freq="5min", tz="America/New_York").append(
        pd.date_range("2026-12-04 09:30", periods=20, freq="5min", tz="America/New_York"))
    c = [base + (i % 7) - 3 for i in range(40)]
    return pd.DataFrame({"Open": c, "High": [x + 0.5 for x in c], "Low": [x - 0.5 for x in c], "Close": c}, index=idx)


def test_watchlist_and_price_block():
    wl = se.watchlist()
    assert "TSLA" in wl and wl["AAPL"] == "Apple" and len(wl) >= 30
    p = se.price_block(_bars(100.0))
    assert p["day"] == "2026-12-04" and p["prev_close"] is not None and p["change_pct"] is not None
    assert se.price_block(None) == {}


def test_build_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(se, "ROOT", str(tmp_path))
    monkeypatch.setattr(se, "NEWS_AR", str(tmp_path / "ar.json"))
    pd.DataFrame([{"time": "2026-12-04T13:00-05:00", "ticker": "TSLA", "bull_live": "5", "bear_live": "1"},
                  {"time": "2026-12-04T13:00-05:00", "ticker": "AMD", "bull_live": "0", "bear_live": "4"}]).to_csv(tmp_path / "stocks_live_px_log.csv", index=False)
    pd.DataFrame([{"time": "2026-12-04T13:00-05:00", "ticker": "TSLA", "call_vol": 300, "put_vol": 100, "ratio": 3}]).to_csv(tmp_path / "stocks_flow_log.csv", index=False)
    pd.DataFrame([{"time": "2026-11-20T10:00-05:00", "ticker": "TSLA", "side": "CALL", "exp": "2026-11-28", "strike": 400, "price": 2,
                   "strength": 7, "result": "tp", "pnl": 120, "rule": "", "rule_pnl": "", "peak": ""}]).to_csv(tmp_path / "stocks_log.csv", index=False)
    pd.DataFrame([{"time_utc": "2026-12-04T15:00:00+00:00", "ticker": "TSLA", "title": "Tesla news - x", "source": "x", "importance": "high",
                   "direction": "up", "cluster": "c1"}]).to_csv(tmp_path / "news_watch_log.csv", index=False)
    snap = se.build(NOW, bars={"TSLA": _bars(400.0), "AMD": _bars(200.0)}, earn={"TSLA": "2027-01-20"},
                    tr=lambda text: [{"i": 0, "ar": "أخبار تسلا"}] if "0. Tesla news" in text else [])
    t = next(r for r in snap["stocks"] if r["ticker"] == "TSLA")
    assert t["momentum"]["state"] == "صاعد" and t["flow"]["call_pct"] == 75 and t["earnings"] == "2027-01-20"
    assert t["bot"]["wins"] == 1 and t["news"][0]["title"] == "أخبار تسلا" and t["news"][0]["title_en"] == "Tesla news" and t["levels"]
    assert snap["market"]["up"] == 1 and snap["market"]["down"] == 1 and snap["market"]["call_pct"] == 75
    assert set(snap["movers"]) >= {"TSLA", "AMD"}


def test_reading_cache_and_watchlist(monkeypatch, tmp_path):
    monkeypatch.setattr(sr, "DIR", str(tmp_path))
    snap = {"stocks": [{"ticker": "TSLA", "name": "Tesla", "price": 400.0, "levels": [], "news": [], "bot": {}}]}
    calls = []

    def ask(p):
        calls.append(p)
        return {"day_type": "نطاق", "likely": "CALL من 395", "alt": "PUT تحت 390", "cancel": "إغلاق 15د تحت 390",
                "key_level": 395.0, "summary": "نطاق بين 390 و410"}
    assert "error" in sr.read("ZZZZ", NOW, snap=snap, ask=ask)
    r = sr.read("tsla", NOW, snap=snap, ask=ask)
    assert r["day_type"] == "نطاق" and r["ticker"] == "TSLA" and len(calls) == 1 and "TSLA" in calls[0]
    assert sr.read("TSLA", NOW + timedelta(minutes=10), snap=snap, ask=ask)["generated"] == r["generated"] and len(calls) == 1
    sr.read("TSLA", NOW + timedelta(minutes=16), snap=snap, ask=ask)
    assert len(calls) == 2


def test_reading_queue(tmp_path, monkeypatch):
    import stock_reading as sr
    import stock_reading_queue as q
    monkeypatch.setattr(sr, "DIR", str(tmp_path / "out"))
    req = tmp_path / "req"
    req.mkdir()
    for n in ["TSLA", "NVDA", "evil..x", "ZZZZ"]:
        (req / n).write_text("")
    calls = []

    def fake(t):
        calls.append(t)
        return {"day_type": "نطاق"} if t == "TSLA" else {"error": "x"}
    done = q.run(str(req), read=fake, wl={"TSLA": 1, "NVDA": 1})
    assert sorted(calls) == ["NVDA", "TSLA"] and sorted(done) == [("NVDA", "error"), ("TSLA", "ok")]
    assert list(req.iterdir()) == []
    err = tmp_path / "out" / "NVDA.json"
    import json
    import os
    import time
    assert json.loads(err.read_text(encoding="utf-8")) == {"error": "x"}
    assert time.time() - os.path.getmtime(err) > 11 * 60


def test_translate_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(se, "NEWS_AR", str(tmp_path / "ar.json"))
    calls = []

    def tr(text):
        calls.append(text)
        return [{"i": 0, "ar": "عنوان"}]
    assert se.translate(["A", "A"], NOW, ask=tr) == {"A": "عنوان"} and len(calls) == 1
    assert se.translate(["A"], NOW, ask=tr)["A"] == "عنوان" and len(calls) == 1   # من الذاكرة
    assert se.translate(["B"], NOW, ask=lambda t: None).get("B") is None              # فشل الترجمة: يبقى الأصل
