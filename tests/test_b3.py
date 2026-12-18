"""H-B3 (18/12/2026): قواعد المستخدم لـB — الحجم والعدد والوقت، ونصف الربح، وفشل الكسر، وانقلاب الدلتا مع شمعة ضد."""
import datetime as dt
from zoneinfo import ZoneInfo

import pandas as pd

import ai_trader as at

NY = ZoneInfo("America/New_York")


def T(h, m):
    return dt.datetime(2026, 12, 18, h, m, tzinfo=NY)


def st0():
    return {"cash": 2000.0, "positions": [], "closed": []}


def buy(st, side="CALL", qty=2, entry=4.0, lv=7180, tg=7190, t=T(10, 0)):
    row = {"symbol": f"SPXW  261218{side[0]}07185000", "under": "SPX", "side": side, "strike": 7185, "expiry": "2026-12-18", "ask": entry}
    return at.open_position(st, row, qty, {"stop_price": 0, "target_price": 0, "spx_level": lv, "spx_target": tg}, t)


def bars(rows, start=T(10, 0)):
    idx = pd.DatetimeIndex([start + dt.timedelta(minutes=5 * i) for i in range(len(rows))])
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)


def test_gate_and_rules_text():
    assert not at.is_b3("2026-12-17") and at.is_b3("2026-12-18")
    assert "spx_level" in at.b3_schema()["properties"]["buy"]["required"]
    assert "spx_level" not in at.SCHEMA_B["properties"]["buy"]["required"]       # A وB القديم بلا تغيير
    assert len(at.RULES_B3 + at.RULES_TOOLS + at.RULES_SELF) < 7000


def test_block_time_count_qty():
    st = st0()
    d = {"buy": {"qty": 8, "stop_price": 1.5}}
    assert at.b3_block(st, d, "2026-12-18", T(10, 0)) is None
    assert d["buy"]["qty"] == 2 and d["buy"]["stop_price"] == 0
    assert "15:00" in at.b3_block(st, {"buy": {"qty": 1}}, "2026-12-18", T(15, 1))
    for i in range(3):
        st["closed"].append({"time": f"2026-12-18T1{i}:00"})
    assert "3 صفقات" in at.b3_block(st, {"buy": {"qty": 1}}, "2026-12-18", T(13, 0))


def test_half_profit_then_protect_entry():
    st = st0()
    p = buy(st, qty=2, entry=4.0)
    ex = at.b3_exits(st, {p["symbol"]: {"bid": 6.1}}, 7183, None, T(10, 20))
    assert len(ex) == 1 and ex[0]["qty"] == 1 and ex[0]["pnl"] == 210
    assert len(st["positions"]) == 1 and st["positions"][0]["qty"] == 1 and st["positions"][0]["half"]
    assert at.b3_exits(st, {p["symbol"]: {"bid": 5.0}}, 7183, None, T(10, 25)) == []
    ex = at.b3_exits(st, {p["symbol"]: {"bid": 3.9}}, 7181, None, T(10, 30))
    assert ex and "سعر الدخول" in ex[0]["why"] and not st["positions"]


def test_single_contract_sold_whole_at_50():
    st = st0()
    p = buy(st, qty=1, entry=4.0)
    ex = at.b3_exits(st, {p["symbol"]: {"bid": 6.0}}, 7183, None, T(10, 20))
    assert ex[0]["qty"] == 1 and not st["positions"]


def test_spx_target_and_failed_break():
    st = st0()
    p = buy(st, side="CALL", entry=4.0, lv=7180, tg=7190)
    assert at.b3_exits(st, {p["symbol"]: {"bid": 5.0}}, 7190.2, None, T(10, 20))[0]["why"].startswith("لمس SPX الهدف")
    st = st0()
    p = buy(st, side="CALL", entry=4.0, lv=7180, tg=7190)
    b = bars([[7178, 7182, 7177, 7181], [7181, 7183, 7178, 7179.5]])       # الثانية (10:05–10:10) أغلقت تحت 7180
    assert at.b3_exits(st, {p["symbol"]: {"bid": 3.0}}, 7179.5, b, T(10, 9)) == []   # لم تكتمل بعد: لا خروج
    ex = at.b3_exits(st, {p["symbol"]: {"bid": 3.0}}, 7179.5, b, T(10, 11))
    assert ex and "فشل الكسر" in ex[0]["why"]


def test_bar_before_entry_ignored():
    st = st0()
    p = buy(st, side="PUT", entry=4.0, lv=7180, tg=7170, t=T(10, 6))
    b = bars([[7182, 7185, 7181, 7184]])                                   # 10:00–10:05 قبل الدخول
    assert at.b3_exits(st, {p["symbol"]: {"bid": 3.0}}, 7179, b, T(10, 8)) == []


def test_delta_flip_needs_candle(tmp_path):
    f = tmp_path / "flow.csv"
    f.write_text("date,time,spot,net_delta\n2026-12-18,09:57,7181,300000\n2026-12-18,10:02,7182,-200000\n2026-12-18,10:07,7181,-400000\n")
    st = st0()
    p = buy(st, side="CALL", entry=4.0, lv=7170, tg=7190)
    up = bars([[7180, 7183, 7179, 7182]])
    assert at.b3_exits(st, {p["symbol"]: {"bid": 3.5}}, 7182, up, T(10, 8), str(f)) == []     # الدلتا ضد لكن الشمعة معك
    dn = bars([[7182, 7183, 7179, 7180]])
    ex = at.b3_exits(st, {p["symbol"]: {"bid": 3.5}}, 7180, dn, T(10, 8), str(f))
    assert ex and "الدلتا" in ex[0]["why"] and ex[0]["pnl"] == -100
