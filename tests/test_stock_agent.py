"""H-STOCKAGENT: رأي الوكيل على توصية الشركات (بلا شبكة)."""
import os
import sys
from datetime import datetime, date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stock_agent as sa  # noqa: E402
import stocks_bot as sb  # noqa: E402
import options_bot as ob  # noqa: E402

N = datetime(2026, 12, 11, 10, 30, tzinfo=ob.NY)


def idea():
    return {"ticker": "AAPL", "name": "Apple", "side": "CALL", "S": 230.0, "strength": 7.2, "bull": 6.0, "bear": 1.5,
            "why": ["فوق VWAP", "تدفق كول"], "heads": ["Apple up"], "dates": {"earn": date(2027, 1, 28)}, "stop": (226.5, 0.0152),
            "contracts": [{"strike": 235.0, "exp": "2026-12-26", "price": 3.1, "cost": 310, "need": 0.035, "delta": 0.4}]}


def test_review_logs_and_line(tmp_path, monkeypatch):
    monkeypatch.setattr(sa, "LOG", str(tmp_path / "log.csv"))
    seen = {}

    def ask(p, now):
        seen["p"] = p
        return {"verdict": "أعدّل", "why": "الدخول بعد صعود 3%", "change": "انتظر 232"}
    d = sa.review(idea(), {"vix": 15.2, "spy5": 0.01, "spy_up": True, "shock": False}, N, ask=ask, row={})
    assert d == {"verdict": "أعدّل", "why": "الدخول بعد صعود 3%", "change": "انتظر 232"}
    assert "AAPL CALL سترايك 235.0" in seen["p"] and "226.50" in seen["p"] and "2027-01-28" in seen["p"]
    assert "أعدّل" in open(sa.LOG, encoding="utf-8").read()
    s = sa.line(d)
    assert s.startswith("🤖 <b>الوكيل: ✏️ أعدّل</b>") and "انتظر 232" in s


def test_review_never_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(sa, "LOG", str(tmp_path / "log.csv"))
    assert sa.review(idea(), {}, N, ask=lambda p, n: {"verdict": "ربما"}, row={}) is None

    def boom(p, n):
        raise RuntimeError("x")
    assert sa.review(idea(), {}, N, ask=boom, row={}) is None
    assert sa.line(None) == ""


def test_budget_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(sa, "USAGE", str(tmp_path / "u.csv"))
    sa._append(sa.USAGE, ["time", "usd"], {"time": "2026-12-11T10:00", "usd": 1.2})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert sa.ask_claude("p", N) is None


def test_caption_and_position_carry_agent():
    i = idea()
    i["agent"] = {"verdict": "أرفض", "why": "تحت مقاومة 231", "change": ""}
    assert "⛔ أرفض" in sb._agent_line(i)
    i.pop("agent")
    assert sb._agent_line(i) == ""
