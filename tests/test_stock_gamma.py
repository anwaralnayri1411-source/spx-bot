import pandas as pd

import stock_gamma as sg


def _chains(S=100.0):
    ks = [90, 95, 100, 105, 110]
    calls = pd.DataFrame({"strike": ks, "openInterest": [100, 500, 2000, 6000, 1500], "impliedVolatility": [0.4] * 5})
    puts = pd.DataFrame({"strike": ks, "openInterest": [3000, 4000, 2500, 300, 50], "impliedVolatility": [0.4] * 5})
    return [("2026-12-24", 9, calls, puts)]


def test_read_walls_and_regime():
    g = sg.read(_chains(), 100.0)
    assert g["call_wall"] == 105 and g["put_wall"] == 95
    assert g["regime"] in ("موجبة", "سالبة") and (g["net_m"] > 0) == (g["regime"] == "موجبة")
    assert g["oi"] == 19950 and g["weak"] is False


def test_line_warns_wall_before_breakeven():
    g = sg.read(_chains(), 100.0)
    t = sg.line(g, "CALL", {"need": 0.08})          # التعادل 108 والجدار 105 قبله
    assert "جاما السهم" in t and "عائق محتمل" in t
    assert "عائق" not in sg.line(g, "CALL", {"need": 0.03})
    assert sg.line(None) == ""


def test_read_handles_empty_and_nan():
    assert sg.read([], 100.0) is None
    bad = pd.DataFrame({"strike": [100], "openInterest": [float("nan")], "impliedVolatility": [0.3]})
    assert sg.read([("x", 5, bad, bad)], 100.0) is None


def test_caption_keeps_telegram_limit():
    import stocks_bot as sb
    cap = "سطر\n" + "x" * 990 + "\n⚠️ تحذير"
    i = {"gex": sg.read(_chains(), 100.0), "side": "CALL"}
    out = sb._with_gex(cap, i, {"need": 0.03})
    assert out == cap                                   # تجاوز 1024 فلا يُضاف
    short = "سطر\n⚠️ تحذير"
    out2 = sb._with_gex(short, i, {"need": 0.03})
    assert "جاما السهم" in out2 and out2.endswith("⚠️ تحذير")
