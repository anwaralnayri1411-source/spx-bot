import pandas as pd

import stock_levels_shadow as sl


def _chain():
    ks = [95, 97.5, 100, 102.5, 105]
    calls = pd.DataFrame({"strike": ks, "openInterest": [10, 50, 900, 3000, 200], "volume": [0, 0, 500, 800, 10],
                          "impliedVolatility": [0.3] * 5})
    puts = pd.DataFrame({"strike": ks, "openInterest": [500, 100, 900, 40, 5], "volume": [100, 50, 300, 0, 0],
                         "impliedVolatility": [0.3] * 5})
    return [("2027-01-08", 21, calls, puts)]


def test_levels_pick_big_gamma_and_placebo_apart():
    rows = sl.strike_rows(_chain(), 100.0)
    lv, plac = sl.levels(rows, 100.0, top=2)
    ks = [k for k, _ in lv]
    assert 102.5 in ks and 100.0 not in ks   # 100 ليس قمة: جاره 102.5 أكبر
    assert all(abs(p - k) > 2.5 for p in plac for k in ks)


def test_net_delta_vol_sign():
    rows = sl.strike_rows(_chain(), 100.0)
    assert sl.net_delta_vol(rows, 100.0) > 0


def _bars(closes, hi=None, lo=None):
    return [(f"2026-12-18T10:{i:02d}-05:00", c, (hi or {}).get(i, c), (lo or {}).get(i, c), c) for i, c in enumerate(closes)]


def test_judge_break_then_target():
    b = _bars([99.5, 99.95, 100.2, 100.5, 100.9])
    r = sl.judge(b, 100.0, 99.0)
    assert r["kind"] == "R" and r["out"] == "break" and r["follow"] == "target"


def test_judge_held_and_untouched():
    b = _bars([99.5, 99.95, 99.6, 99.4])
    assert sl.judge(b, 100.0, 99.0)["out"] == "held"
    assert sl.judge(_bars([99.0, 99.2]), 100.0, 98.9) is None


def test_judge_support_break_fails():
    b = _bars([100.5, 100.05, 99.85, 100.4])
    r = sl.judge(b, 100.0, 101.0)
    assert r["kind"] == "S" and r["out"] == "break" and r["follow"] == "failed"


def test_evaluate_delta_agree():
    snaps = {"X": [{"t": "2026-12-18T09:35-05:00", "S": 99.0, "levels": [[100.0, 1.0]], "plac": [], "nd": 1.0},
                   {"t": "2026-12-18T10:00-05:00", "S": 99.5, "levels": [[100.0, 1.0]], "plac": [], "nd": 3.0}]}
    bars = {"X": _bars([99.5, 99.95, 100.2, 100.5, 100.9])}
    rows = sl.evaluate("2026-12-18", bars, snaps)
    assert rows[0]["delta_agree"] is True
    assert "مستويات القاما" in sl.summary(rows)
