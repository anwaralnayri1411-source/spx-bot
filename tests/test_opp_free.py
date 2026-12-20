"""H-OPPFREE (20/12/2026): المركز المفتوح لا يمنع A وB من الجهة الأخرى؛ الصقر (الافتراضي) كما هو."""
from datetime import datetime
from zoneinfo import ZoneInfo

import ai_trader as at

NOW, DAY = datetime(2026, 12, 21, 11, 0, tzinfo=ZoneInfo("America/New_York")), "2026-12-21"
C, P = "SPXW  261221C07300000", "SPXW  261221P07260000"
MENU = [{"symbol": s, "side": x, "strike": k, "expiry": DAY, "under": "SPX", "ask": 2.0, "bid": 1.9} for s, x, k in ((C, "CALL", 7300), (P, "PUT", 7260))]
TR = {"side": "PUT", "kind": "break", "low": 7270, "high": 7270, "stop": 7285, "until": "15:00", "note": "", "symbol": P, "qty": 1, "max_ask": 5, "target": 0}


def _st():
    st = dict(at.new_state(), cash=2000.0)
    at.open_position(st, MENU[0], 1, {}, NOW)
    return st


def test_manual_and_auto_buy_opposite_side():
    buy = {"symbol": P, "qty": 1}
    assert "معاكس" in at.validate_buy(_st(), MENU, buy, NOW, {})[0]                     # الصقر
    assert at.validate_buy(_st(), MENU, buy, NOW, {}, opp_ok=at.opp_free(DAY)) == (None, 1)
    for learner in (False, True):
        st = dict(_st(), b_dir={"day": DAY, "side": "PUT"})
        ok, msg = at.trigger_autobuy(st, dict(TR), NOW, 7268.0, learner, DAY, quote=lambda s: {"ask": 2.0})
        assert ok, msg
        assert {p["side"] for p in st["positions"]} == {"CALL", "PUT"}
    old = at.trigger_autobuy(_st(), dict(TR), NOW, 7268.0, False, "2026-12-18", quote=lambda s: {"ask": 2.0})
    assert not old[0] and "عكسي" in old[1]


def test_b_direction_rule_still_applies():
    st = dict(_st(), b_dir={"day": DAY, "side": "CALL"})
    assert not at.trigger_autobuy(st, dict(TR), NOW, 7268.0, True, DAY, quote=lambda s: {"ask": 2.0})[0]


def test_rules_text_for_both_bots():
    for t in (at.RULES + at.RULES_FREE_A, at.RULES_B3 + at.RULES_SELF):
        new = at.opp_rules(t, DAY)
        assert "شرعي" in t and "شرعي" not in new and "الشرعي" not in new and "لا يمنعك" in new
        assert at.opp_rules(t, "2026-12-18") == t


def test_a_own_saved_rule_dropped():
    r = "لا أشتري CALL وPUT على الأداة نفسها معاً"
    st = dict(_st(), own_limits={"rules": [r, "الوقف يحدد قبل الشراء"], "max_loss_day": 300})
    assert r not in at.own_text(st, DAY) and "الوقف يحدد" in at.own_text(st, DAY) and r in at.own_text(st, "2026-12-18")
    at.own_update(st, {"own_limits": {"rules": [r, "أتوقف بعد خسارتين"], "max_loss_day": 300, "max_trades_day": 4}}, NOW)
    assert st["own_limits"]["rules"] == ["أتوقف بعد خسارتين"]
