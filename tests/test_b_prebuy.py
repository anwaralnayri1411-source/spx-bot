import json
from datetime import datetime
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import ai_trader as at

NOW = datetime(2026, 12, 15, 9, 57, tzinfo=ZoneInfo("America/New_York"))
MEM = {"next": 30, "reviews": [], "lessons": [{"id": "L29", "condition": "CALL ثانٍ بعد وقف في النطاق", "action": "لا تدخل",
                                                "evidence": "", "born": "2026-12-14", "seen": [], "against": [], "used": 0, "missed": []}]}
ST = {"closed": [{"time": "2026-12-15T09:32-05:00", "side": "CALL", "strike": 701.0, "exit_time": "2026-12-15T09:52-05:00",
                  "why": "وقف", "pnl": -120.0}], "positions": []}
D = {"action": "شراء", "market_read": "ارتداد من دعم", "buy": {"symbol": "SPY CALL 699", "stop_price": 1.2, "target_price": 3.0}}


class Fake:
    def __init__(self, out):
        self.out, self.calls = out, []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        return NS(content=[NS(type="text", text=json.dumps(self.out, ensure_ascii=False))],
                  usage=NS(input_tokens=100, output_tokens=20, cache_creation_input_tokens=0, cache_read_input_tokens=0),
                  stop_reason="end_turn")


def _iso(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "USAGE", str(tmp_path / "u.csv"))


def test_prebuy_text_shows_lessons_and_today(tmp_path, monkeypatch):
    t = at.prebuy_text(D, MEM, ST, "2026-12-15")
    assert "L29" in t and "09:32 CALL 701" in t and "-120$" in t and "SPY CALL 699" in t


def test_prebuy_cancel_turns_into_wait(tmp_path, monkeypatch):
    _iso(tmp_path, monkeypatch)
    f = Fake({"decision": "إلغاء", "matched_lessons": ["L29"], "why": "تكرار لصفقة 9:32"})
    d, note = at.prebuy_review(D, MEM, ST, "2026-12-15", NOW, client=f)
    assert d["action"] == "انتظار" and "مراجعة الدروس" in d["wait_reason"]
    assert "ألغى (L29)" in note and len(f.calls) == 1


def test_prebuy_confirm_keeps_buy(tmp_path, monkeypatch):
    _iso(tmp_path, monkeypatch)
    d, note = at.prebuy_review(D, MEM, ST, "2026-12-15", NOW, client=Fake({"decision": "تأكيد", "matched_lessons": [], "why": "مع الاتجاه"}))
    assert d is D and "أكّد (لا درس)" in note


def test_prebuy_failure_or_budget_buys_anyway(tmp_path, monkeypatch):
    _iso(tmp_path, monkeypatch)
    class Boom:
        messages = property(lambda s: (_ for _ in ()).throw(RuntimeError("x")))
    d, note = at.prebuy_review(D, MEM, ST, "2026-12-15", NOW, client=Boom())
    assert d is D and "تعذرت" in note
    monkeypatch.setattr(at, "spent_today", lambda now: 99)
    d, note = at.prebuy_review(D, MEM, ST, "2026-12-15", NOW, client=Boom())
    assert d is D and "الميزانية" in note
