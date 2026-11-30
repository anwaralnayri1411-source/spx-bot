import importlib.util
import sys
import types

sys.modules.setdefault("yfinance", types.ModuleType("yfinance"))
spec = importlib.util.spec_from_file_location("market_read", "market_read.py")
mr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mr)


def test_all_bearish_is_put():
    v = mr.direction_verdict({"M5": -1, "M15": -1, "M30": -1, "H1": 1}, 42, 18, 0.84)
    assert v["dir"] == "down" and v["score"] == -3


def test_all_bullish_is_call():
    v = mr.direction_verdict({"M5": 1, "M15": 1, "M30": 1, "H1": 1}, 60, 30, 1.5)
    assert v["dir"] == "up"


def test_weak_adx_is_flat():
    v = mr.direction_verdict({"M5": 1, "M15": 1, "M30": 1, "H1": 1}, 60, 12, 1.5)
    assert v["dir"] == "flat"


def test_mixed_is_flat():
    v = mr.direction_verdict({"M5": 1, "M15": -1, "M30": 0, "H1": 0}, 50, 12, 1.0)
    assert v["dir"] == "flat"
