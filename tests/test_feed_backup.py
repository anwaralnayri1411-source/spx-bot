"""H-FEEDBACKUP (28/12/2026): A وB لا يتوقفان حين يتعطل Tastytrade؛ القائمة والأسعار من Alpaca. لا شبكة."""
import urllib.error
from datetime import datetime

import ai_trader as at
import live_quotes as lq

N = datetime(2026, 12, 28, 10, 30, tzinfo=at.NY)


def _snap(bid, ask, delta=0.4):
    return {"latestQuote": {"bp": bid, "ap": ask, "t": "2026-12-28T15:29:59Z"}, "greeks": {"delta": delta},
            "impliedVolatility": 0.2, "dailyBar": {"v": 120}}


def _dead(*a, **k):
    raise urllib.error.HTTPError("https://api.tastyworks.com/oauth/token", 400, "invalid_grant", None, None)


def _alpaca(url):
    if "/snapshots/SPY?" in url:
        return {"snapshots": {"SPY261228C00740000": _snap(1.1, 1.2), "SPY261228P00735000": _snap(0.9, 1.0, -0.4),
                              "SPY261229C00741000": _snap(2.0, 2.1), "SPY261230C00742000": _snap(3.0, 3.1),
                              "SPY261228C00800000": _snap(0.01, 0.02)}}
    if "/snapshots/SPXW?" in url:
        return {"snapshots": {"SPXW261228C07400000": _snap(4.0, 4.5)}}
    if "/snapshots?" in url:
        return {"snapshots": {"SPY261228C00740000": _snap(1.3, 1.4)}}
    raise AssertionError(url)


def _setup(monkeypatch, tmp_path, tasty_spx=None):
    monkeypatch.setattr(lq, "_tasty_token", _dead)
    monkeypatch.setattr(lq, "_get", _alpaca)
    monkeypatch.setattr(lq, "spot", lambda s: (740.0, "alpaca") if s == "SPY" else (tasty_spx, "tasty" if tasty_spx else None))
    monkeypatch.setenv("ALPACA_KEY", "k")
    rf = tmp_path / "ratio.json"
    rf.write_text('{"ratio": 10.0}', encoding="utf-8")
    monkeypatch.setattr(at, "RATIO_FILE", str(rf))
    at._RATIO.clear()


def test_menu_comes_from_alpaca_when_tasty_login_fails(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    spots, menu = at.tasty_menu(N)
    spy = [m for m in menu if m["under"] == "SPY"]
    assert {m["expiry"] for m in spy} == {"2026-12-28", "2026-12-29"}        # أقرب انتهاءين فقط
    assert all(abs(m["strike"] / 740 - 1) <= at.BAND for m in spy)            # 800 خارج النطاق
    c = next(m for m in spy if m["strike"] == 740)
    assert c["symbol"] == "SPY   261228C00740000" and c["side"] == "CALL" and c["ask"] == 1.2 and c["src"] == "alpaca"
    assert spots["SPY"] == 740.0 and spots["SPX"] == 7400.0 and spots["_est"]  # SPX = SPY × النسبة المحفوظة
    assert any(m["under"] == "SPX" and m["symbol"].startswith("SPXW  ") for m in menu)


def test_spx_not_estimated_before_open(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    spots, menu = at.alpaca_menu(datetime(2026, 12, 28, 9, 10, tzinfo=at.NY))
    assert "SPX" not in spots and all(m["under"] == "SPY" for m in menu)


def test_position_marks_fall_back_to_alpaca(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    q = at.quotes(["SPY   261228C00740000"])
    assert q and q[0]["symbol"] == "SPY   261228C00740000" and q[0]["bid"] == 1.3


def test_spx_spot_uses_tasty_first(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, tasty_spx=7412.5)
    assert at.spx_spot() == 7412.5
    _setup(monkeypatch, tmp_path)
    assert at.spx_spot() == 7400.0


def test_fix_spot_does_not_save_estimated_ratio(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    at.fix_spot({"SPY": 740.0, "SPX": 7500.0, "_est": True}, N)
    assert "10.0" in open(at.RATIO_FILE, encoding="utf-8").read()
