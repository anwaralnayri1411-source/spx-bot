import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

import ai_trader as at
import b_tools as bt

NY = ZoneInfo("America/New_York")


def T(h, m):
    return datetime(2026, 12, 8, h, m, tzinfo=NY)


def bars(rows, start="2026-12-08 09:30"):
    idx = pd.date_range(start, periods=len(rows), freq="5min", tz="America/New_York")
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)


def test_fix_spot_premarket_and_session(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "RATIO_FILE", str(tmp_path / "r.json"))
    s = at.fix_spot({"SPX": 7211.0, "SPY": 720.0}, T(10, 0))          # أثناء الجلسة: تُحفظ النسبة
    assert s == {"SPX": 7211.0, "SPY": 720.0}
    p = at.fix_spot({"SPY": 722.0}, T(9, 6))
    assert p["_est"] and abs(p["SPX"] - 722.0 * 7211 / 720) < 0.01
    assert "تقديري" in at.spot_text(p) and "_est" not in at.spot_text(p)


def test_validate_buy_market_hours():
    st = at.new_state()
    menu = [{"symbol": "X", "side": "CALL", "under": "SPY", "ask": 1.0}]
    assert "لم يفتح" in at.validate_buy(st, menu, {"symbol": "X", "qty": 1}, T(9, 10), {}, 1.0, 99)[0]
    assert at.validate_buy(st, menu, {"symbol": "X", "qty": 1}, T(15, 30), {}, 1.0, 99, at.B_LAST_BUY)[0] is None
    assert "15:15" in at.validate_buy(st, menu, {"symbol": "X", "qty": 1}, T(15, 30), {}, 1.0, 99)[0]


def test_wake_due_rules():
    day = "2026-12-08"
    st = {}
    assert at.b_wake_due(st, T(9, 1), 7220, None, 1.0, None, [], day)[0]          # أول استيقاظ
    st = {"wake_day": day, "wake": {"minutes": 30, "above": 0, "below": 0, "note": "", "set": "2026-12-08T09:01"}}
    assert not at.b_wake_due(st, T(9, 16), 7220, None, 1.0, None, [], day)[0]
    assert at.b_wake_due(st, T(9, 31), 7220, None, 1.0, None, [], day)[0]
    st["wake"] = {"minutes": 0, "above": 7250, "below": 7200, "note": "", "set": "2026-12-08T09:31"}
    b = bars([[7230, 7240, 7225, 7235], [7235, 7252, 7233, 7240]])
    due, why = at.b_wake_due(st, T(9, 41), 7240, b, 1.0, None, [], day)
    assert due and "7,250" in why
    assert not at.b_wake_due(st, T(11, 0), 7240, b.iloc[:1], 1.0, None, [], day)[0]   # مستوى فقط: لا إيقاظ بالوقت
    st["wake"] = {"minutes": 0, "above": 0, "below": 0, "note": "", "set": "2026-12-08T09:31"}
    assert at.b_wake_due(st, T(10, 31), 7240, None, 1.0, None, [], day)[0]           # لم يحدد: 60د
    assert at.b_wake_due(st, T(9, 41), 7240, None, 1.0, "hit", [], day)[0]


def test_b_after_saves_wake_plan_requests(monkeypatch):
    sent = []
    monkeypatch.setattr(at, "send", lambda text, no_send: sent.append(text))
    plan = {"bias": "صاعد", "confidence": 0.5, "read": "ر", "open_expect": "", "levels": [], "no_trade_if": "",
            "scenarios": [{"name": "س", "side": "CALL", "kind": "zone", "low": 7200, "high": 7205, "stop": 7190,
                           "target1": 7220, "target2": 7240, "note": ""}]}
    d = {"action": "انتظار", "market_read": "قراءة", "wake": {"minutes": 0, "above": 7250, "below": 0, "note": "كسر"},
         "plan": [plan], "requests": ["أريد مؤشر حجم الخيارات"]}
    st = {}
    note = at.b_after(st, d, T(9, 5), 10.0, "2026-12-08", True)
    assert st["plan"]["prep"]["bias"] == "صاعد" and st["wake"]["above"] == 7250 and st["requests"][0][1].startswith("أريد")
    assert "7,250" in note and sent and "كتب خطته" in sent[0]
    at.b_after(st, dict(d, plan=[dict(plan, bias="هابط")], requests=[]), T(10, 5), 10.0, "2026-12-08", True)
    assert st["plan"]["open"]["status"] == "معدّلة" and "غيّر اتجاهه" in sent[-1]
    assert len(st["b_journal_day"]["items"]) == 2


def test_library_lists_and_reads():
    lst = bt.library_text({})
    assert "agent_brief_ar.md" in lst and "management_notes_ar.md" in lst
    assert "المحترف" in bt.library_text({"name": "management_notes_ar.md"})
    assert "لا ملف" in bt.library_text({"name": "../CLAUDE.md"})


def test_schema_b_has_self_fields():
    for k in ("wake", "plan", "requests"):
        assert k in at.SCHEMA_B["required"]
    assert "report" in at.LAB_SCHEMA["required"]
