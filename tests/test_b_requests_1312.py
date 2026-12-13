"""أدوات طلبها B في 13/12/2026: الحاسبة، التشريح، تنبيه إغلاق 15د."""
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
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


def _fake_hist(D=320, seed=1):
    rng = np.random.default_rng(seed)
    hist, pc = [], 100.0
    for i in range(D):
        o = pc * (1 + rng.normal(0, 0.003))
        steps = rng.normal(0.0002 * (1 if i % 2 else -1), 0.001, 78)
        c = o * np.cumprod(1 + steps)
        h, l = c * 1.0005, c * 0.9995
        arr = np.stack([np.r_[o, c[:-1]], h, l, c, np.ones(78)], 1)
        hist.append((f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}", arr, pc))
        pc = c[-1]
    return hist


def test_similar_and_daytype():
    import b_analogs as ba
    hist = _fake_hist()
    idx = pd.date_range("2026-12-14 09:30", periods=12, freq="5min", tz=NY)
    c = np.linspace(100, 100.5, 12)
    bars = pd.DataFrame({"Open": c, "High": c + 0.05, "Low": c - 0.05, "Close": c, "Volume": 1}, index=idx)
    now = datetime(2026, 12, 14, 10, 31, tzinfo=NY)
    s = ba.similar_text(hist, now, bars)
    assert "أقرب 10 أيام" in s and "الدقة التاريخية" in s and "كل الأيام" in s
    d = ba.daytype_text(hist, now, bars)
    assert "انتهت اتجاهاً" in d and "المعدل" in d
    assert "قبل 09:45" in ba.similar_text(hist, datetime(2026, 12, 14, 9, 36, tzinfo=NY), bars)


def test_replay_past_day():
    import b_analogs as ba
    hist = _fake_hist()
    out = ba.replay(ba.daytype_text, hist, str(hist[300][0])[:10], "11:00")
    assert "ما حدث فعلاً" in out and "انتهت اتجاهاً" in out
    assert "لا بيانات" in ba.replay(ba.similar_text, hist, "1999-01-01", "11:00")


def test_update_spy_hist(tmp_path):
    import gzip
    import update_spy_hist as us
    p = tmp_path / "spy.csv.gz"
    with gzip.open(p, "wt") as f:
        f.write("t,o,h,l,c,v\n2026-11-27T16:10:00Z,1,1,1,1,1\n")
    bars = [{"t": "2026-11-27T16:10:00Z", "o": 1, "h": 1, "l": 1, "c": 1, "v": 1},
            {"t": "2026-11-30T14:30:00Z", "o": 2, "h": 2, "l": 2, "c": 2, "v": 5}]
    n = us.main(str(p), get=lambda url: {"bars": bars}, now=datetime(2026, 12, 13, tzinfo=ZoneInfo("UTC")))
    assert n == 1
    assert pd.read_csv(p)["t"].iloc[-1] == "2026-11-30T14:30:00Z"


def test_trailing_stop_backtest():
    from tests.test_b_tools import _zigzag
    z = _zigzag()
    base = {"direction": "up", "conditions": [], "from": "09:35", "to": "09:35", "exit": "15:50"}
    t0, a = bt.backtest(base, z)
    t1, b = bt.backtest({**base, "trail_pct": 0.1}, z)
    assert "وقف متحرك" in t1 and "وقف متحرك" not in t0
    assert b["idea"]["avg"] != a["idea"]["avg"]
    rules = (0, 0, 0, 0, False, 0.1, 0.0)
    f = bt.features(z)
    r, j, stopped, _ = bt._run_trade(f, 0, 1, True, rules, 76, None)
    assert j < 76                              # خرج بالوقف المتحرك قبل الإغلاق


def test_exit_shadow(tmp_path):
    idx = pd.date_range("2026-12-14 10:00", "2026-12-14 15:55", freq="5min", tz=NY)
    px = [1.0 + 2.0 * min(i, 20) / 20 for i in range(len(idx))]       # يصل +200%
    bars = pd.DataFrame({"o": px, "h": px, "l": [p * 0.999 for p in px], "c": px}, index=idx)
    closed = [{"id": "x", "symbol": "SPY   261214C00700000", "side": "CALL", "strike": 700.0, "qty": 1, "entry": 1.0,
               "time": "2026-12-14T10:01-05:00", "exit": 1.3, "pnl": 30.0},
              {"id": "old", "symbol": "SPY   261211C00700000", "side": "CALL", "strike": 700.0, "qty": 1, "entry": 1.0,
               "time": "2026-12-11T10:01-05:00", "exit": 1.3, "pnl": 30.0}]
    out = bt.exit_shadow(closed, {"option_bars": lambda o, d: {o[0]: bars}, "autopsy_path": str(tmp_path / "c.json")})
    assert "صفقات مقيسة: 1 من 1" in out and "+150$" in out and "+30$" in out
    assert "لا صفقات بعد" in bt.exit_shadow(closed[1:], {"autopsy_path": str(tmp_path / "c.json")})
