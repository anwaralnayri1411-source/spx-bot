"""H-ADIR (19/12/2026): اتجاه A منفصل عن خوف الدخول، ويلزم شرط وعقد بعد قراءتين."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import ai_trader as at

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 21, 10, 31, tzinfo=NY)
DAY = "2026-12-21"
SYM = "SPXW  261221C07300000"
MENU = [{"symbol": SYM, "side": "CALL", "strike": 7300, "expiry": DAY, "under": "SPX", "ask": 5.0}]
TR = {"side": "CALL", "kind": "break", "low": 7290, "high": 7290, "stop": 7275, "until": "15:00", "note": "", "symbol": SYM, "qty": 1, "max_ask": 6, "target": 0}


def _d(x, **kw):
    return dict({"market_view": {"direction": x, "evidence": "فوق VWAP", "entry_risk": "قرب القمة"}, "action": "انتظار", "wait_reason": "ملاحقة"}, **kw)


def test_gate_and_schema_order():
    assert at.is_adir(DAY) and not at.is_adir("2026-12-18")
    assert next(iter(at.SCHEMA_A_DIR["properties"])) == "market_view"
    assert set(at.SCHEMA_A_DIR["required"]) == set(at.SCHEMA_A_DIR["properties"])
    assert "market_view" not in at.SCHEMA_A_COMMIT["properties"] and "market_view" not in at.SCHEMA_B["properties"]


def test_direction_confirms_after_two_and_survives_one_neutral():
    st, got = {}, []
    for i, x in enumerate(["صعود", "صعود", "محايد", "صعود", "محايد", "محايد", "هبوط", "هبوط", "صعود"]):
        got.append(at.dir_update(st, _d(x), NOW + timedelta(minutes=5 * i), 7280.0))
    assert got == ["", "CALL", "CALL", "CALL", "CALL", "", "", "PUT", ""]
    at.dir_update(st, _d("صعود"), NOW + timedelta(hours=1), 7280.0)
    assert "اتجاهك المؤكد: صعود" in at.dir_text(st, DAY)
    assert at.dir_text(st, "2026-12-22") == "" and at.dir_update(st, _d("صعود"), NOW + timedelta(days=1)) == ""   # يوم جديد يبدأ من الصفر


def test_wait_needs_complete_trigger():
    st = {"positions": [], "closed": []}
    miss = lambda d, side="CALL", now=NOW: at.dir_missing(st, d, side, MENU, now, DAY)  # noqa: E731
    assert miss(_d("صعود")) and not miss(_d("صعود"), "") and not miss(_d("صعود", trigger=TR))
    for bad in ({"side": "PUT"}, {"symbol": ""}, {"qty": 0}, {"stop": 7295}, {"symbol": "SPXW  261221P07300000"}):
        assert miss(_d("صعود", trigger=dict(TR, **bad))), bad
    assert not miss(_d("صعود", action="شراء")) and not miss(_d("صعود"), now=NOW.replace(hour=15, minute=30))
    st["trigger"] = dict(TR)
    assert not miss(_d("صعود"))                         # شرطه القائم يكفي
    st.pop("trigger")
    st["own_limits"] = {"max_trades_day": 1}
    st["closed"] = [{"time": DAY + "T10:00", "exit_time": DAY + "T10:10", "pnl": -50}]
    assert not miss(_d("صعود"))                         # بلغ حده الرقمي: لا إلزام
    ok, msg = at.trigger_autobuy(dict(st, cash=10000.0), dict(TR), NOW, 7292.0, False, DAY, quote=lambda s: {"ask": 5.0})
    assert not ok and "حدك" in msg                       # والحد يسري على الشراء الآلي


def test_fear_rules_dropped_but_risk_rules_kept():
    st = {"closed": [], "positions": [], "own_limits": {"rules": ["لا أطارد الاندفاع ولا أشتري عند القمة اليومية", "الوقف يحدد قبل الشراء"], "max_loss_day": 300}}
    t = at.own_text(st, DAY)
    assert "أطارد" not in t and "الوقف يحدد" in t and "300" in t and "أطارد" in at.own_text(st, "2026-12-18")
    at.own_update(st, {"own_limits": {"rules": ["لا أشتري في منتصف النطاق", "أتوقف بعد خسارتين"], "max_loss_day": 300, "max_trades_day": 4, "change_reason": ""}}, NOW)
    assert st["own_limits"]["rules"] == ["أتوقف بعد خسارتين"]


def _run(monkeypatch, tmp_path, answers, st):
    """دورة A كاملة بنموذج مزيف."""
    import json
    for k, n in (("STATE", "s.json"), ("LOG", "l.csv"), ("JOURNAL", "j.md"), ("USAGE", "u.csv")):
        monkeypatch.setattr(at, k, str(tmp_path / n))
    json.dump(st, open(at.STATE, "w", encoding="utf-8"), ensure_ascii=False)
    monkeypatch.setattr(at, "gather", lambda now: ("نص", MENU, {"SPX": 7280.0, "SPY": 728.0}, []))
    monkeypatch.setattr(at, "price_path", lambda *a: "")
    monkeypatch.setattr(at, "date_context", lambda *a: "")
    monkeypatch.setattr(at, "today_bars", lambda *a: None)
    monkeypatch.setattr(at, "quotes", lambda s: [])
    monkeypatch.setattr(at, "send", lambda *a, **k: None)
    calls, it = [], iter(answers)
    monkeypatch.setattr(at, "ask_claude", lambda p, n, *a, **k: (calls.append(p), next(it))[1])
    at.run_book(NOW, True, True, False, {})
    return calls, json.load(open(at.STATE, encoding="utf-8"))


def _full(x, **kw):
    return _d(x, **dict({"market_read": "قراءة", "factors": [], "sell_ids": [], "sell_reason": "", "confidence": 0.5,
                         "buy": {"symbol": "", "qty": 0}, "own_limits": None, "trigger": {"side": ""}}, **kw))


def test_cycle_reasks_once_and_saves_trigger(monkeypatch, tmp_path):
    st = dict(at.new_state(), a_dir={"day": DAY, "last": "CALL", "n": 1, "side": "", "since": "", "spx": None})
    loose = dict(TR, symbol="SPXW 261221C07300000")
    calls, out = _run(monkeypatch, tmp_path, [_full("صعود"), _full("هبوط", trigger=loose)], st)
    assert len(calls) == 2 and "قرارك الأول ناقص" in calls[1]
    assert out["trigger"]["symbol"] == SYM and out["a_dir"]["side"] == "CALL"
    assert "اكتمل" in open(at.LOG, encoding="utf-8").read()


def test_cycle_single_read_not_reasked_and_failed_reask_keeps_first(monkeypatch, tmp_path):
    calls, out = _run(monkeypatch, tmp_path, [_full("صعود")], at.new_state())
    assert len(calls) == 1 and "trigger" not in out
    st = dict(at.new_state(), a_dir={"day": DAY, "last": "CALL", "n": 1, "side": "", "since": "", "spx": None})
    calls, out = _run(monkeypatch, tmp_path, [_full("صعود"), None], st)
    assert len(calls) == 2 and out["decisions"] == 1
