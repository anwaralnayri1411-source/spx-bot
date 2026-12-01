import pandas as pd

import orb_shadow as osh


def bars(closes, start="2026-12-01 09:30"):
    idx = pd.date_range(start, periods=len(closes), freq="5min", tz="America/New_York")
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"o": c, "h": c + 1, "l": c - 1, "c": c})


def test_breakout_up_then_close():
    cl = [100, 102, 101, 103, 102, 101] + [102] * 4 + [106] + [110] * 67   # كسر أعلى 104 عند 10:25
    p = osh.plan(bars(cl), pd.Series(dtype=float))
    assert len(p) == 1
    d, te, S, tx, why, mv = p[0]
    assert d == 1 and S == 106 and te.strftime("%H:%M") == "10:25" and why == "إغلاق" and tx.strftime("%H:%M") == "15:55"


def test_stop_then_opposite_break_single_position():
    cl = [100, 102, 101, 103, 102, 101] + [102] * 4 + [106] + [92, 90] + [90] * 65
    p = osh.plan(bars(cl), pd.Series(dtype=float))
    assert [x[0] for x in p] == [1, -1]
    assert p[0][4] == "وقف" and p[0][3] <= p[1][1]          # الأولى أُغلقت قبل فتح المعاكسة


def test_usd():
    assert osh.usd(10.0, 20.0) == round((20 * 0.985 - 0.0065 - (10 * 1.015 + 0.0065)) * 100, 2)
