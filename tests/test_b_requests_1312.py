"""أدوات طلبها B في 13/12/2026: الحاسبة، التشريح، تنبيه إغلاق 15د."""
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import b_eyes as be  # noqa: E402
import b_tools as bt  # noqa: E402

NY = ZoneInfo("America/New_York")


def _menu():
    return [{"symbol": "SPY   261214C00700000", "under": "SPY", "side": "CALL", "strike": 700.0, "expiry": "2026-12-14",
             "bid": 1.00, "ask": 1.10, "delta": 0.45, "iv": 0.15, "volume": 1000, "oi": 500}]


def test_calc_breakeven_and_moves():
    now = datetime(2026, 12, 14, 11, 0, tzinfo=NY)
    ctx = {"now": now, "menu": _menu(), "spot": {"SPY": 699.5, "SPX": 6995.0}}
    out = bt.run("calc", {"symbol": "SPY   261214C00700000", "move": 10, "stop_move": 5, "minutes": 30}, ctx)
    assert "التعادل" in out and "نقطة SPX" in out
    assert "الحركة التي تتوقعها" in out and "حركة الوقف" in out and "بلا حركة" in out
    assert "غير موجود" in bt.run("calc", {"symbol": "XYZ"}, ctx)


def test_autopsy_grid_and_cache(tmp_path):
    idx = pd.date_range("2026-12-11 10:00", "2026-12-11 15:55", freq="5min", tz=NY)
    n = len(idx)
    px = [1.0 + 0.6 * min(i, 10) / 10 for i in range(n)]          # يصعد 60% ثم يثبت
    bars = pd.DataFrame({"o": px, "h": [p * 1.01 for p in px], "l": [p * 0.99 for p in px], "c": px}, index=idx)
    closed = [{"id": "a", "symbol": "SPY   261211C00700000", "side": "CALL", "strike": 700.0, "qty": 2, "entry": 1.0,
               "time": "2026-12-11T10:02-05:00", "exit": 0.8, "pnl": -40.0}]
    calls = []

    def fetch(occs, d):
        calls.append(occs)
        return {occs[0]: bars}
    ctx = {"closed": closed, "option_bars": fetch, "autopsy_path": str(tmp_path / "a.json")}
    out = bt.run("autopsy", {}, ctx)
    assert "−20%" in out and "+40%" in out and "-40$" in out
    assert "+80$" in out            # هدف 40% × 1.0 × 100 × 2
    bt.run("autopsy", {}, ctx)
    assert len(calls) == 1          # الثانية من الذاكرة


def test_close15_alert():
    idx = pd.date_range("2026-12-14 09:30", "2026-12-14 10:10", freq="5min", tz=NY)
    closes = [700, 700.5, 701, 702, 702.5, 703.2, 703.4, 703.6, 704]
    b = pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes, "Volume": 1}, index=idx)
    now = datetime(2026, 12, 14, 10, 12, tzinfo=NY)
    assert be.close15(now, b) == 703.2          # آخر شمعة 15د مكتملة: 09:45–10:00
    w = be.clean([{"sym": "SPY", "op": "c15_above", "level": 7030, "note": ""}])
    assert w[0]["sym"] == "SPX"
    hits = be.check([dict(w[0], on=True)], now, 10.0, snaps={}, bars=b)
    assert hits and "إغلاق 15د فوق" in hits[0]
