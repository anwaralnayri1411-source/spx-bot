"""H-AUTOTRIG: عقد الشرط يُشترى آلياً فور تحقق الشرط، ويُغلق إن عاد SPX إلى وقف الشرط."""
from datetime import datetime
from zoneinfo import ZoneInfo

import ai_trader as a

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 21, 10, 31, tzinfo=NY)
DAY = "2026-12-21"
SYM = "SPXW  261221C07300000"


def _trig(**kw):
    t = {"side": "CALL", "kind": "break", "low": 7280, "high": 7290, "stop": 7275, "until": "13:30", "note": "كسر القمة",
         "symbol": SYM, "qty": 2, "max_ask": 6.0, "target": 7310, "set": "2026-12-21T10:00-05:00"}
    t.update(kw)
    return t


def _st(**kw):
    s = {"cash": 10000.0, "positions": [], "closed": []}
    s.update(kw)
    return s


def q(ask):
    return lambda sym: {"symbol": sym, "ask": ask, "bid": ask - 0.1}


def test_buys_contract_when_break_hits():
    st, tr = _st(), _trig()
    ok, msg = a.trigger_autobuy(st, tr, NOW, 7292.0, False, DAY, quote=q(4.5))
    assert ok and "اشتريتُ آلياً 2" in msg
    p = st["positions"][0]
    assert p["entry"] == 4.5 and p["qty"] == 2 and p["spx_invalid"] == 7275 and p["spx_level"] == 7290 and p["auto_trigger"]
    assert st["cash"] == 10000 - 900
    ok2, msg2 = a.trigger_autobuy(st, _trig(), NOW, 7292.0, False, DAY, quote=q(4.5))   # الشرط نفسه مرة ثانية
    assert not ok2 and "نُفّذ آلياً اليوم" in msg2


def test_refusals():
    assert "كسر وقف" in a.trigger_autobuy(_st(), _trig(), NOW, 7270.0, False, DAY, quote=q(4.5))[1]
    assert "فوق الحد" in a.trigger_autobuy(_st(), _trig(), NOW, 7292.0, False, DAY, quote=q(7.0))[1]
    put_open = _st(positions=[{"id": "x", "under": "SPX", "side": "PUT", "symbol": "s", "qty": 1, "entry": 1}])
    assert a.trigger_autobuy(put_open, _trig(), NOW, 7292.0, False, DAY, quote=q(4.5))[0]      # H-OPPFREE: المركز العكسي لا يمنع
    late = NOW.replace(hour=15, minute=40)
    assert "خارج وقت" in a.trigger_autobuy(_st(), _trig(), late, 7292.0, False, DAY, quote=q(4.5))[1]
    assert a.trigger_autobuy(_st(), _trig(symbol=""), NOW, 7292.0, False, DAY, quote=q(4.5)) == (False, "")


def test_b_capped_by_b3_rules():
    st = _st()
    st["b_dir"] = {"day": DAY, "side": "CALL"}             # H-BDIR
    ok, _ = a.trigger_autobuy(st, _trig(qty=5, max_ask=0), NOW, 7292.0, True, DAY, quote=q(3.0))
    assert ok and st["positions"][0]["qty"] == a.B3_MAX_QTY
    assert "فوق الحد" in a.trigger_autobuy(dict(_st(), b_dir=st["b_dir"]), _trig(max_ask=0), NOW, 7292.0, True, DAY, quote=q(5.5))[1]


def test_stop_exit_on_spx_return():
    st = _st()
    a.trigger_autobuy(st, _trig(), NOW, 7292.0, False, DAY, quote=q(4.5))
    marks = {SYM: {"bid": 3.0}}
    assert a.stop_exits(st, marks, 7280.0, NOW) == []
    out = a.stop_exits(st, marks, 7274.0, NOW)
    assert len(out) == 1 and not st["positions"]


def test_schema_has_contract_fields():
    for sc in (a.SCHEMA_A_COMMIT, a.b3_schema()):
        t = sc["properties"]["trigger"]
        assert {"symbol", "qty", "max_ask", "target"} <= set(t["required"])
    assert "H-AUTOTRIG" in a.RULES_A_COMMIT and "H-AUTOTRIG" in a.RULES_B3

def test_a_capped_500():   # H-ACAP: عقد A الآلي ≤ 5$ حتى لو كتب max_ask أعلى
    assert "فوق الحد 5" in a.trigger_autobuy(_st(), _trig(max_ask=25.0), NOW, 7292.0, False, DAY, quote=q(20.7))[1]
    assert a.trigger_autobuy(_st(), _trig(max_ask=25.0), NOW, 7292.0, False, DAY, quote=q(4.9))[0]
    assert a.trigger_autobuy(_st(), _trig(max_ask=0), NOW, 7292.0, False, DAY, quote=q(4.9))[0]

def test_steps_to_cheaper_strike():   # H-STEP: عقد أبعد حتى 3 سترايكات إن غلا المكتوب
    px = {7300: 5.7, 7305: 5.2, 7310: 4.6, 7315: 4.0}
    lad = lambda sym: {"symbol": sym, "ask": px.get(int(sym[-8:]) // 1000, 0), "bid": 0}
    st = _st()
    ok, msg = a.trigger_autobuy(st, _trig(max_ask=4.8), NOW, 7292.0, False, DAY, quote=lad)
    assert ok and st["positions"][0]["symbol"] == "SPXW  261221C07310000" and st["positions"][0]["entry"] == 4.6
    assert "بدل SPXW  261221C07300000" in msg
    put = dict(_trig(), side="PUT", low=7300, high=7305, stop=7312, symbol="SPXW  261221P07270000", max_ask=4.8)
    pp = {7270: 5.7, 7265: 4.9, 7260: 4.3}
    lp = lambda sym: {"symbol": sym, "ask": pp.get(int(sym[-8:]) // 1000, 0), "bid": 0}
    st2 = _st(); assert a.trigger_autobuy(st2, put, NOW, 7298.0, False, DAY, quote=lp)[0]
    assert st2["positions"][0]["strike"] == 7260
    far = {7300: 9.0, 7305: 8.0, 7310: 7.0, 7315: 6.0, 7320: 4.0}   # الرابع لا يُجرَّب
    lf = lambda sym: {"symbol": sym, "ask": far.get(int(sym[-8:]) // 1000, 0), "bid": 0}
    assert "فوق الحد" in a.trigger_autobuy(_st(), _trig(), NOW, 7292.0, False, DAY, quote=lf)[1]
