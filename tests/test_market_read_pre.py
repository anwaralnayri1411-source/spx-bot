from datetime import datetime
from zoneinfo import ZoneInfo

import market_read as mr
import market_read_card as mc

NY = ZoneInfo("America/New_York")
C = {"S": 7222.57, "age": 900.0, "day_hl": (7266.6, 7200.7), "pd_hl": (7300.0, 7269.2), "orb": (7266.6, 7245.0),
     "vwap_spx": 7225.9, "prev_close": 7280.0, "gap": -0.003}


def test_premarket_estimates_and_relabels():
    c, info = mr.premarket(C, datetime(2026, 12, 8, 9, 10, tzinfo=NY), es_mark=lambda: (6858.0, 6841.0))
    assert abs(c["S"] - round(7222.57 * 6858 / 6841, 2)) < 1e-9 and c["prev_close"] == 7222.57
    assert c["pd_hl"] == (7266.6, 7200.7) and c["day_hl"] is None and c["orb"] is None and c["vwap_spx"] is None
    assert abs(info["es_ch"] - (6858 / 6841 - 1)) < 1e-12 and C["S"] == 7222.57      # الأصل لا يتغير


def test_premarket_es_failure_and_session():
    def bad():
        raise RuntimeError("x")
    c, info = mr.premarket(C, datetime(2026, 12, 8, 9, 10, tzinfo=NY), es_mark=bad)
    assert c["S"] == 7222.57 and info["es_ch"] is None and c["pd_hl"] == (7266.6, 7200.7)
    c, info = mr.premarket(C, datetime(2026, 12, 8, 10, 0, tzinfo=NY), es_mark=bad)
    assert info is None and c is C
    assert mr.premarket(dict(C, age=5), datetime(2026, 12, 8, 9, 10, tzinfo=NY))[1] is None


def test_card_says_estimate():
    d = mr.demo()
    d["pre"] = {"last": 7222.57, "es_ch": 0.0025}
    h = mc.card_html(d)
    assert "تقديري من العقود الآجلة" in h and "+0.25%" in h and "SPX تقديري" in h
    d["pre"] = {"last": 7222.57, "es_ch": None}
    assert "تعذر سعر العقود الآجلة" in mc.card_html(d)
