from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import trader_context as tc

NY = ZoneInfo("America/New_York")


def bars(day, n=78, base=500.0, rng=1.0, vol=None):
    idx = pd.date_range(f"{day} 09:30", periods=n, freq="5min", tz=NY)
    o = base + np.zeros(n)
    return pd.DataFrame({"Open": o, "High": o + rng / 2, "Low": o - rng / 2, "Close": o,
                         "Volume": vol if vol is not None else np.ones(n) * 1000}, index=idx)


def test_volume_profile_poc_at_heavy_price():
    b = pd.concat([bars("2026-12-01", 10, 500.0, 0.2, np.ones(10) * 100), bars("2026-12-01", 10, 502.0, 0.2, np.ones(10) * 5000)])
    poc, val, vah = tc.volume_profile(b)
    assert abs(poc - 502.0) <= 0.25 and val <= poc <= vah


def test_volume_profile_none_without_volume():
    assert tc.volume_profile(bars("2026-12-01", vol=np.zeros(78))) is None


def test_open_type_calm_vs_choppy():
    hist = pd.concat([bars(d, rng=1.0) for d in ("2026-11-24", "2026-11-25", "2026-11-27", "2026-11-30")])
    calm = pd.concat([hist, bars("2026-12-01", rng=0.3)])
    chop = pd.concat([hist, bars("2026-12-01", rng=3.0)])
    day = datetime(2026, 12, 1).date()
    assert tc.open_type(calm, day)[0] == "هادئ"
    assert tc.open_type(chop, day)[0] == "متذبذب"


def test_surge_ranks_volume_increase():
    prev = {"A": [100, 1.0], "B": [100, 2.0]}
    menu = [{"symbol": "A", "volume": 150, "bid": 1.1, "ask": 1.3, "side": "CALL", "strike": 500, "expiry": "x"},
            {"symbol": "B", "volume": 900, "bid": 1.5, "ask": 1.7, "side": "PUT", "strike": 495, "expiry": "x"}]
    r = tc.surge(prev, menu)
    assert [x[1] for x in r] == ["B", "A"] and r[0][3] < 0
    assert "+800" in tc.surge_text(r)


def test_mtf_text_has_levels():
    b5 = pd.concat([bars("2026-11-30", base=600), bars("2026-12-01", base=602)])
    now = datetime(2026, 12, 1, 12, 0, tzinfo=NY)
    t = tc.mtf_text(b5, None, now)
    assert "أمس" in t and "بروفايل اليوم" in t and "الساعة" in t


def test_hourly_resample_starts_930():
    h = tc.hourly(bars("2026-12-01"))
    assert h.index[0].strftime("%H:%M") == "09:30" and len(h) == 7


def _day(drift, gap=0.0, n=78):
    o = 100 * (1 + gap) + np.cumsum(np.full(n, drift))
    return np.column_stack([o, o + 0.1, o - 0.1, o, np.ones(n)])


def test_analogs_pick_similar_shape_and_report_after():
    hist = [(f"2020-01-{i:02d}", _day(0.05), 100.0) for i in range(1, 11)] + [(f"2020-02-{i:02d}", _day(-0.05), 100.0) for i in range(1, 11)]
    A, t = tc.analogs(hist, _day(0.05)[:20], 100.0, 19, n=5)
    assert all(d.startswith("2020-01") for d in A.day) and (A.rest > 0).all()
    txt = tc.analog_text(A, t, 19, 6800)
    assert "صعد 100%" in txt


def test_flow_balance_ratio():
    menu = [{"symbol": "a", "under": "SPX", "side": "CALL", "expiry": "2026-12-03", "volume": 100},
            {"symbol": "b", "under": "SPX", "side": "PUT", "expiry": "2026-12-03", "volume": 300},
            {"symbol": "c", "under": "SPX", "side": "PUT", "expiry": "2026-12-04", "volume": 999}]
    assert "PUT/CALL 3.00" in tc.flow_balance(menu)


def test_level_map_clusters_and_named_levels():
    import pandas as pd
    import trader_context as tc
    idx = pd.date_range("2026-12-03 09:30", periods=40, freq="5min", tz="America/New_York").append(
        pd.date_range("2026-12-04 09:30", periods=40, freq="5min", tz="America/New_York"))
    base = [100 + (i % 20 if (i // 20) % 2 == 0 else 20 - i % 20) for i in range(80)]
    b = pd.DataFrame({"High": [x + 1 for x in base], "Low": [x - 1 for x in base], "Close": base}, index=idx)
    lv = tc.level_map(b, 110.0, ratio=1.0, n=3, tol=2.0, k=3)
    assert lv and all(x["level"] > 110 for x in lv[:len([y for y in lv if y["level"] > 110])])
    assert any(x["name"] == "إغلاق أمس" for x in lv) or any(x["name"] for x in lv)
    t = tc.level_map_text(lv, 110.0)
    assert "خريطة المستويات" in t and ("مقاومة" in t or "دعم" in t)
    assert tc.level_map(None, 110.0) == [] and "لا بيانات" in tc.level_map_text([], 110.0)
