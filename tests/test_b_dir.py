"""H-BDIR (19/12/2026): B لا يدخل إلا في اتجاه قرأه مرتين، ولا يعكس إلا بقراءتين؛ وظل وقف 8 نقاط SPX."""
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

import ai_trader as at

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=NY)
DAY = "2026-12-21"
C, P = "SPXW  261221C07300000", "SPXW  261221P07260000"
MENU = [{"symbol": s, "side": x, "strike": k, "expiry": DAY, "under": "SPX", "ask": 4.0, "bid": 3.9} for s, x, k in ((C, "CALL", 7300), (P, "PUT", 7260))]
TR = {"side": "CALL", "kind": "break", "low": 7290, "high": 7290, "stop": 7275, "until": "15:00", "note": "", "symbol": C, "qty": 1, "max_ask": 5, "target": 0}


def _d(x, **kw):
    return dict({"market_view": {"direction": x, "evidence": "فوق VWAP", "entry_risk": ""}}, **kw)


def T(m):
    return NOW + timedelta(minutes=m)


def test_gate_schema_and_a_untouched():
    assert at.is_bdir(DAY) and not at.is_bdir("2026-12-18")
    sc = at.b3_schema(DAY)
    assert next(iter(sc["properties"])) == "market_view" and "market_view" in sc["required"]
    assert "market_view" not in at.b3_schema("2026-12-18")["properties"] and "market_view" not in at.SCHEMA_B["properties"]
    assert at.b_dir_block({}, "CALL", "2026-12-18") == ""


def test_two_reads_five_minutes_apart_and_flip():
    st, d = {}, _d("صعود", wake={"minutes": 60})
    at.b_dir_read(st, d, T(0), 7280.0)
    assert d["wake"]["minutes"] == 5 and at.b_dir_block(st, "CALL", DAY)        # قراءة واحدة: منع، وإيقاظ قريب
    at.b_dir_read(st, _d("صعود"), T(1), 7280.0)
    assert at.b_dir_side(st, DAY) == ""                                          # بعد دقيقة لا تُحسب
    d = _d("صعود", wake={"minutes": 60})
    at.b_dir_read(st, d, T(5), 7281.0)
    assert at.b_dir_side(st, DAY) == "CALL" and d["wake"]["minutes"] == 60 and not at.b_dir_block(st, "CALL", DAY)
    assert "المؤكد صعود" in at.b_dir_block(st, "PUT", DAY)
    at.b_dir_read(st, _d("هبوط"), T(10), 7270.0)
    assert at.b_dir_block(st, "PUT", DAY) and at.b_dir_block(st, "CALL", DAY)    # عكسية واحدة: تلغي ولا تفتح
    at.b_dir_read(st, _d("هبوط"), T(15), 7268.0)
    assert at.b_dir_side(st, DAY) == "PUT" and at.b_dir_side(st, "2026-12-22") == ""


def test_preopen_and_missing_reads_do_not_count():
    st = {}
    assert at.b_dir_read(st, _d("صعود"), NOW.replace(hour=9, minute=10)) == "" and not st
    at.b_dir_read(st, _d("صعود"), T(0))
    at.b_dir_read(st, _d("صعود"), T(5))
    assert "بلا قراءة" in at.b_dir_read(st, {"market_view": "نص"}, T(10)) and at.b_dir_side(st, DAY) == "CALL"
    assert "الشراء CALL فقط" in at.b_dir_text(st, DAY) and "لا قراءة" in at.b_dir_text(st, "2026-12-22")


def test_autobuy_needs_direction():
    st = {"cash": 5000.0, "positions": [], "closed": []}
    q = lambda s: {"ask": 4.0}  # noqa: E731
    ok, msg = at.trigger_autobuy(st, dict(TR), T(0), 7292.0, True, DAY, quote=q)
    assert not ok and "لا اتجاه مؤكد" in msg and not st["positions"]
    st["b_dir"] = {"day": DAY, "side": "CALL"}
    ok, _ = at.trigger_autobuy(st, dict(TR), T(0), 7292.0, True, DAY, quote=q)
    assert ok and st["positions"][0]["spx_entry"] == 7292.0
    ok, _ = at.trigger_autobuy({"cash": 5000.0, "positions": [], "closed": []}, dict(TR), T(0), 7292.0, False, DAY, quote=q)
    assert ok                                                                    # A لا يتأثر


def _cycle(monkeypatch, tmp_path, d, st, now=NOW):
    monkeypatch.setattr(at, "B_PAUSE_TO", "")            # منطق B نفسه (بعد انتهاء H-BPAUSE)
    for k, n in (("STATE", "ai_trader_b_state.json"), ("LOG", "l.csv"), ("JOURNAL", "j.md"), ("USAGE", "u.csv"), ("MEMORY", "m.json")):
        monkeypatch.setattr(at, k, str(tmp_path / n))
    json.dump(st, open(at.STATE, "w", encoding="utf-8"), ensure_ascii=False)
    monkeypatch.setattr(at, "gather", lambda now: ("نص", MENU, {"SPX": 7280.0, "SPY": 728.0}, []))
    for k in ("price_path", "date_context"):
        monkeypatch.setattr(at, k, lambda *a: "")
    monkeypatch.setattr(at, "today_bars", lambda *a: None)
    monkeypatch.setattr(at, "quotes", lambda s: [])
    monkeypatch.setattr(at, "send", lambda *a, **k: None)
    import b_eyes
    import b_tools
    import trader_context
    monkeypatch.setattr(trader_context, "build", lambda *a: "")
    monkeypatch.setattr(b_tools, "auto_text", lambda *a: "")
    monkeypatch.setattr(b_eyes, "snapshots", lambda *a: {})
    seen = {}
    monkeypatch.setattr(at, "ask_agent", lambda p, n, r, c, schema=None: (seen.update(p=p, r=r, s=schema), (at._agent_decision(d), []))[1])
    at.run_book(now, True, True, False, {}, learner=True)
    return seen, json.load(open(at.STATE, encoding="utf-8")), open(at.LOG, encoding="utf-8").read()


def _buy(x, sym):
    return _d(x, action="شراء", market_read="قراءة", buy={"symbol": sym, "qty": 2, "stop_price": 0, "target_price": 0, "spx_level": 7275, "spx_target": 7300})


def test_cycle_first_read_blocked_second_buys(monkeypatch, tmp_path):
    seen, st, log = _cycle(monkeypatch, tmp_path, _buy("صعود", C), dict(at.new_state(), cash=2000.0))
    assert "H-BDIR" in seen["r"] and "اتجاهك المؤكد" in seen["p"] and "market_view" in seen["s"]["properties"]
    assert not st["positions"] and "لا اتجاه مؤكد" in log and st["wake"]["minutes"] == 5
    _, st, log = _cycle(monkeypatch, tmp_path, _buy("صعود", C), st, T(5))
    assert len(st["positions"]) == 1 and st["positions"][0]["spx_entry"] == 7280.0
    st["positions"] = []
    _, st, log = _cycle(monkeypatch, tmp_path, _buy("هبوط", P), st, T(10))
    assert not st["positions"]                                                   # لا عكس بقراءة واحدة


def _bars(closes, start):
    return pd.DataFrame([[c, c, c, c] for c in closes], columns=["Open", "High", "Low", "Close"],
                        index=pd.DatetimeIndex([start + timedelta(minutes=5 * i) for i in range(len(closes))]))


def test_shadow_outlives_real_exit(monkeypatch, tmp_path):
    monkeypatch.setattr(at, "STATE", str(tmp_path / "ai_trader_state.json"))
    st = {"cash": 2000.0, "positions": [], "closed": []}
    at.open_position(st, MENU[0], 2, {"spx_level": 7278, "spx_target": 7300}, NOW)
    st["positions"][0]["spx_entry"] = 7280.0
    Q = lambda b: (lambda syms: [{"symbol": C, "bid": b, "ask": b + .1}])  # noqa: E731
    at.sh8_run(st, T(1), Q(3.9), 7280.0, _bars([], NOW))
    b = _bars([7274.0, 7273.0], NOW)                                             # الحقيقي: فشل الكسر؛ الظل: −7 فقط فيبقى
    assert at.b3_exits(st, {C: {"bid": 3.0}}, 7273.0, b, T(10)) and not st["positions"]
    sh = at.sh8_run(st, T(10), Q(3.0), 7273.0, b)
    assert len(sh["positions"]) == 1 and at.sh8_text(st, DAY) == ""
    sh = at.sh8_run(st, T(20), Q(6.2), 7290.0, _bars([7274.0, 7273.0, 7285.0, 7290.0], NOW))      # +55%: النصف
    assert sh["positions"][0]["qty"] == 1 and at.sh8_load()["positions"][0]["half"]
    sh = at.sh8_run(st, T(30), Q(8.0), 7300.5, _bars([7290.0], T(20)))
    assert not sh["positions"] and len(sh["closed"]) == 2
    txt = at.sh8_text(st, DAY)
    assert "الفعلي -200$" in txt and "الظل +620$" in txt                         # (6.2−4)+(8−4) بعقد لكل منهما
    assert len(at.sh8_run(st, T(31), Q(8.0), 7300.5, b)["closed"]) == 2          # لا تُعاد


def test_shadow_eight_points_and_expired(monkeypatch, tmp_path):
    monkeypatch.setattr(at, "STATE", str(tmp_path / "ai_trader_state.json"))
    st = {"cash": 2000.0, "positions": [], "closed": []}
    at.open_position(st, MENU[1], 1, {}, NOW)
    st["positions"][0]["spx_entry"] = 7280.0
    sh = at.sh8_run(st, T(6), lambda s: [{"symbol": P, "bid": 2.5, "ask": 2.6}], 7288.5, _bars([7288.0], NOW))
    assert "ظل" in sh["closed"][0]["why"] and sh["closed"][0]["pnl"] == -150
    at.open_position(st, MENU[0], 1, {}, T(20))
    st["positions"][-1]["spx_entry"] = 7280.0
    at.sh8_run(st, T(21), lambda s: [], 7280.0, _bars([], NOW))
    sh = at.sh8_run(st, NOW + timedelta(days=1), lambda s: [], 7280.0, _bars([], NOW))
    assert not sh["positions"] and len(sh["lost"]) == 1


def test_fallback_schema_drops_big_fields():
    sent = {}

    class R:
        stop_reason = "end_turn"
        usage = type("U", (), {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0})()
        content = []

    class M:
        def create(self, **k):
            sent.update(k)
            return R()
    import pytest
    mp = pytest.MonkeyPatch()
    mp.setattr(at, "spent_today", lambda now: 0)
    mp.setattr(at, "_agent_log", lambda *a: 0)
    try:
        at.ask_agent("x", NOW, "s", {}, schema=at.b3_schema(DAY), client=type("C", (), {"messages": M()})())
    finally:
        mp.undo()
    sc = sent["output_config"]["format"]["schema"]
    assert "market_view" in sc["properties"] and not set(at.B_BIG) & (set(sc["properties"]) | set(sc["required"]))
