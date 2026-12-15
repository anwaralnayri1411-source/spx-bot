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


def test_v92_side_cap_and_stop_after_loss():
    import mgt_lab as ml
    v = {"vid": "s0", "open": [], "closed": [], "params": {**ml.V9, **ml.V92}}
    d = "2026-12-15"
    for i, S in enumerate((7020, 7010, 7000)):
        assert ml.can_add(v, "PUT", S, d)
        v["open"].append({"side": "PUT", "tdate": d, "t": f"{d}T09:3{i}", "S": S})
    assert not ml.can_add(v, "PUT", 6980, d)            # السقف 3 للجهة
    v2 = {"vid": "s0", "open": [], "params": {**ml.V9, **ml.V92},
          "closed": [{"side": "PUT", "tdate": d, "t": f"{d}T09:30", "S": 7020, "usd": -300}]}
    assert not ml.can_add(v2, "CALL", 7050, d)          # لا دخول بعد أول خسارة اليوم
    assert ml.can_add(v2, "CALL", 7050, "2026-12-16")   # يوم جديد يبدأ من جديد
    v3 = {"vid": "x", "open": [], "closed": [], "params": dict(ml.V9)}
    for i in range(5):                                  # بلا V9.2 يبقى السقف 12
        v3["open"].append({"side": "PUT", "tdate": d, "t": f"{d}T10:0{i}", "S": 7000 - 10 * i})
    assert ml.can_add(v3, "PUT", 6940, d)


def test_v92_migration_on_saved_state():
    import mgt_lab as ml
    st = {"strat": [{"vid": "s0", "open": [], "closed": [], "params": {**ml.V9, "trail": "A"}}]}
    ml.ensure_strat(st, "2026-12-15")
    p = [v for v in st["strat"] if v["vid"] == "s0"][0]["params"]
    assert p["side_cap"] == 3 and p["sit"] is True and p["v92_from"] == "2026-12-15"


def test_s0g_level_step_reject_and_break():
    import mgt_lab as ml
    lv = ml.gamma_levels({"res": [6950, 6975], "sup": [6925], "call_wall": 7000, "put_wall": 6900, "pivot": None, "flip": None})
    assert lv == [6900, 6925, 6950, 6975, 7000]
    e = {"side": "CALL"}
    assert ml.level_step(e, 6930, lv, "13:40") == (False, "") and e["lv"] == 6950
    assert ml.level_step(e, 6949.5, lv, "13:40") == (False, "")          # لمس داخل الشمعة نفسها
    assert ml.level_step(e, 6946, lv, "13:45") == (True, "رفض عند المستوى")
    e2 = {"side": "CALL"}
    ml.level_step(e2, 6930, lv, "13:40")
    ml.level_step(e2, 6951, lv, "13:40")
    assert ml.level_step(e2, 6953, lv, "13:45") == (False, "") and e2["lv_floor"] == 6950 and e2["lv"] == 6975
    assert ml.level_step(e2, 6949, lv, "13:50") == (True, "عودة خلف المستوى")
    e3 = {"side": "PUT"}
    ml.level_step(e3, 6945, lv, "14:30")
    assert e3["lv"] == 6925
    assert ml.level_step({"side": "CALL"}, None, lv, "x") == (False, "")


def test_s0g_registered_as_copy():
    import mgt_lab as ml
    assert ml.STRAT_PARAMS["s0G"] == {"copy": True, "trail": "A", "levels": "gamma"}
    st = {"strat": []}
    ml.ensure_strat(st, "2026-12-15")
    g = [v for v in st["strat"] if v["vid"] == "s0G"][0]
    assert g["params"]["exit"] == "tp100" and g["params"]["levels"] == "gamma"
