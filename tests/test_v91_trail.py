from datetime import datetime
from zoneinfo import ZoneInfo

import mgt_lab as ml
import v9_live as vl

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 15, 11, 0, tzinfo=NY)


def _e():
    return {"entry": 5.0, "tdate": "2026-12-15", "peak": 5.0, "t": "2026-12-15T10:00-05:00", "side": "CALL", "strike": 7100.0}


def test_trail_levels():
    p = {"trail": "A"}
    assert ml.trail_level(p, 5, 6.4) is None
    assert ml.trail_level(p, 5, 6.5) == 1.0
    assert abs(ml.trail_level(p, 5, 7.5) - 1.2) < 1e-9
    assert abs(ml.trail_level(p, 5, 8.75) - 1.45) < 1e-9
    assert ml.trail_level({}, 5, 9) is None


def test_manage_v91_path():
    p = {**ml.V9, "trail": "A"}
    e = _e()
    for bid in (6.0, 7.6, 6.5):          # +52% ثم رجوع: الوقف 6.00
        done, why = ml.manage(e, p, bid, NOW)
        assert not done
    assert e["sl_px"] == 6.0
    done, why = ml.manage(e, p, 5.9, NOW)
    assert done and why == "وقف مرفوع" and e["usd"] == 90.0
    old = {**ml.V9}
    e2 = _e()
    for bid in (7.6, 5.9):
        assert not ml.manage(e2, old, bid, NOW)[0]   # V9 القديمة لا ترفع الوقف


def test_live_messages():
    e = dict(_e(), exit_px=6.0, why="وقف مرفوع")
    assert "وقف مرفوع" in vl.exit_kind(e) and "+20%" in vl.exit_kind(e)
    assert "ارفع الوقف" in vl.raise_msg(dict(_e(), peak=7.6), 6.0)


def test_state_migration():
    st = {"strat": [{"vid": "s0", "params": dict(ml.V9), "open": [], "closed": []}]}
    ml.ensure_strat(st, "2026-12-15")
    s0 = next(v for v in st["strat"] if v["vid"] == "s0")
    assert s0["params"]["trail"] == "A"
    s0o = next(v for v in st["strat"] if v["vid"] == "s0o")
    assert s0o["params"].get("copy") and not s0o["params"].get("trail")


def test_tick_trail():
    import v9_tick as vt
    tr = {"entry": 5.0, "tp": 10.0, "sl": 2.0, "trail": "A"}
    for b in (7.6, 6.2):
        assert not vt.on_quote(tr, b, 1)
    assert vt.on_quote(tr, 5.95, 2) and tr["tick_exit"] == "وقف مرفوع"


def test_sit_copy_stops_after_first_loss():
    st = {"strat": [{"vid": "s0L", "params": {"copy": True, "sit": True}, "open": [], "closed": []}]}
    e0 = {"tdate": "2026-12-15", "t": "a"}
    ml.open_copies(st, e0)
    assert len(st["strat"][0]["open"]) == 1
    st["strat"][0]["closed"].append(dict(st["strat"][0]["open"].pop(), usd=-200.0))
    ml.open_copies(st, dict(e0, t="b"))
    assert st["strat"][0]["open"] == []
    ml.open_copies(st, {"tdate": "2026-12-16", "t": "c"})
    assert len(st["strat"][0]["open"]) == 1
