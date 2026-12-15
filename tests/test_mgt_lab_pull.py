"""H-V9PULL (s0p): دخول الارتداد ولا إضافات في أيام الضيق. بلا شبكة."""
import os
import sys
from datetime import datetime

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mgt_lab as ml  # noqa: E402

NY = ml.NY


def t(h, m):
    return datetime(2026, 12, 8, h, m, tzinfo=NY)


def v0():
    return {"vid": "s0p", "open": [], "closed": [], "params": {**ml.V9, "pull": True}}


def test_s0p_registered():
    assert ("s0p", 0) in ml.STRAT and ml.STRAT_PARAMS["s0p"] == {"pull": True}
    assert "s0p" in ml.NOCHASE_VIDS and "s0p" in ml.REGIME_SKIP


def test_narrow_day_flag_and_cache():
    idx = [f"2026-11-{d:02d}" for d in range(1, 26)]
    r = pd.Series([40.0] * 22 + [20.0, 20.0, 20.0], index=idx)
    st = {}
    assert ml.narrow_day(st, "2026-11-30", r) is True and st["narrow"]["2026-11-30"] is True
    assert ml.narrow_day(st, "2026-11-30", pd.Series(dtype=float)) is True        # من الحفظ
    assert ml.narrow_day({}, "2026-11-30", pd.Series([30.0] * 25, index=idx)) is False
    assert ml.narrow_day({}, "2026-11-30", r.iloc[:10]) is False                    # أقل من 20 جلسة


def test_late_pos():
    idx = pd.date_range(t(9, 30), periods=60, freq="1min")
    m1 = pd.DataFrame({"h": [7210.0 + i for i in range(60)], "l": [7200.0 + i for i in range(60)]}, index=idx)
    assert ml.late_pos(m1, t(10, 29), 7269.0, "CALL") > 0.95
    assert ml.late_pos(m1, t(10, 29), 7269.0, "PUT") < 0.05


def test_pull_waits_then_enters_on_pullback():
    v = v0()
    assert ml.pull_step(v, t(9, 52), 7268.0, "CALL", True, 0.95, "2026-12-08") == (False, "انتظار ارتداد")
    assert v["pend"]["CALL"]["lim"] == 7258.0
    assert ml.pull_step(v, t(9, 55), 7262.0, "CALL", False, 0.5, "2026-12-08") == (False, None)
    assert ml.pull_step(v, t(9, 58), 7257.5, "CALL", False, 0.1, "2026-12-08") == (True, "ارتداد")
    assert "CALL" not in v["pend"]


def test_pull_expires_after_30_min_and_not_late_enters_now():
    v = v0()
    ml.pull_step(v, t(10, 0), 7268.0, "CALL", True, 0.9, "2026-12-08")
    assert ml.pull_step(v, t(10, 31), 7250.0, "CALL", False, 0.2, "2026-12-08") == (False, None)
    assert "CALL" not in v["pend"]
    assert ml.pull_step(v0(), t(10, 0), 7240.0, "PUT", True, 0.5, "2026-12-08") == (True, "any")


def test_no_adds_and_one_direction():
    v = v0()
    v["closed"].append({"side": "PUT", "tdate": "2026-12-08"})
    assert ml.pull_step(v, t(10, 40), 7225.0, "PUT", True, 0.2, "2026-12-08") == (False, "إضافة ممنوعة")
    v2 = v0()
    v2["open"].append({"side": "PUT", "tdate": "2026-12-08"})
    assert ml.pull_step(v2, t(10, 40), 7225.0, "CALL", True, 0.2, "2026-12-08") == (False, None)


# ============================ H-BOXDIR (s0w) ============================
def w0():
    return {"vid": "s0w", "open": [], "closed": [], "params": {**ml.V9, "box": "inside_dir", "box_min_w": 12.0}}


def test_s0w_registered():
    assert ("s0w", 0) in ml.STRAT and ml.STRAT_PARAMS["s0w"] == {"box": "inside_dir", "box_min_w": 12.0}


def test_s0w_trades_only_in_direction_of_last_break():
    v = w0()
    new = {"lo": 7205.0, "hi": 7222.0, "w": 17.0, "status": "inside", "end": "2026-12-08T11:25:00-05:00"}
    assert not ml.box_wants(v, new, 7220.0, "PUT", "2026-12-08")                     # قبل أي كسر: لا دخول
    ml.note_box_break(v, {"lo": 7232.0, "hi": 7245.0, "w": 13.0, "status": "break_down", "end": "2026-12-08T10:10:00-05:00"}, "2026-12-08")
    assert v["last_break"]["dir"] == "down" and v["last_break"]["edge"] == 7232.0
    assert ml.box_wants(v, new, 7219.0, "PUT", "2026-12-08")                          # قمة الصندوق الجديد بعد كسر هابط
    assert not ml.box_wants(v, new, 7206.0, "CALL", "2026-12-08")                     # لا شراء عند القاع ضد الكسر
    assert not ml.box_wants(v, new, 7212.0, "PUT", "2026-12-08")                      # منتصف الصندوق
    assert not ml.box_wants(v, new, 7219.0, "PUT", "2026-12-09")                      # كسر يوم سابق لا يُحتسب


def test_s0w_closes_like_inside_and_min_width():
    v = w0()
    assert ml.box_close_side(v, {"lo": 1, "hi": 2, "w": 1, "status": "break_up"}, None) == "PUT"
    idx = pd.date_range(t(9, 30), periods=12, freq="5min")
    rows = [(7206.0, 7221.0), (7205.0, 7222.0)] * 6                                  # صندوق 17 نقطة، 12 شمعة
    m1 = pd.DataFrame({"o": [7213.0] * 12, "h": [r[1] for r in rows], "l": [r[0] for r in rows], "c": [7213.0] * 12, "v": [1.0] * 12}, index=idx)
    assert ml.range_box(m1, t(10, 30)) is None                                       # الحد الأدنى 20 لا يراه
    b = ml.range_box(m1, t(10, 30), 12.0)
    assert b and b["lo"] == 7205.0 and b["hi"] == 7222.0 and b["status"] == "inside"


# ============================ H-V9FLIP (s0i) ============================
CH = [{"strike": 7230.0, "symbol": "C7230", "ask": 5.1, "bid": 5.0, "side": "CALL", "delta": 0.2},
      {"strike": 7170.0, "symbol": "P7170", "ask": 4.9, "bid": 4.8, "side": "PUT", "delta": -0.2}]


def _inv(monkeypatch, narrow=True):
    monkeypatch.setattr(ml, "narrow_day", lambda st, d: narrow)
    monkeypatch.setattr(ml, "pick", lambda chain, sd, S, px: next(r for r in chain if r["side"] == sd))
    return {"strat": ml.strat_variants("2026-12-14")}


def _e0(side="CALL", day="2026-12-14"):
    return {"t": day + "T10:00-05:00", "sess": "rth", "tdate": day, "side": side, "strike": 7230.0, "symbol": "X", "entry": 5.0,
            "S": 7200.0, "score": 5, "adx": 20.0, "trigger": "any", "peak": 5.0}


def test_s0i_opens_opposite_side_only_on_narrow_days(monkeypatch):
    st = _inv(monkeypatch)
    e0 = _e0()
    e = ml.open_inverted(st, e0, CH, 7200.0)
    v = next(x for x in st["strat"] if x["vid"] == "s0i")
    assert (e["side"], e["symbol"], e["entry"], e["t"]) == ("PUT", "P7170", 4.9, e0["t"]) and v["open"] == [e]
    assert e0 == _e0() and all(not x["open"] for x in st["strat"] if x["vid"] != "s0i")
    assert ml.open_inverted(_inv(monkeypatch, False), _e0(), CH, 7200.0) is None


def test_s0i_start_date_and_sharia(monkeypatch):
    st = _inv(monkeypatch)
    assert ml.open_inverted(st, _e0(day="2026-12-09"), CH, 7200.0) is None
    assert ml.open_inverted(st, _e0("CALL"), CH, 7200.0)["side"] == "PUT"
    assert ml.open_inverted(st, _e0("PUT"), CH, 7200.0) is None         # PUT مفتوح لها فلا CALL


def test_s0i_failure_never_raises(monkeypatch):
    st = _inv(monkeypatch)
    monkeypatch.setattr(ml, "pick", lambda *a: 1 / 0)
    assert ml.open_inverted(st, _e0(), CH, 7200.0) is None
    assert ml.strat_variants("2026-12-14")[0]["params"] == ml.V9        # v9 بلا تغيير


def test_s0e_raises_stop_to_entry_after_30pct():
    p = {**ml.V9, **ml.STRAT_PARAMS["s0e"]}
    e = {"entry": 5.0, "peak": 5.0, "tdate": "2026-12-08"}
    assert not ml.manage(e, p, 4.0, t(10, 0))[0]          # قبل +30%: الوقف الأصلي
    assert not ml.manage(e, p, 6.5, t(10, 1))[0]
    assert not ml.manage(e, p, 5.1, t(10, 2))[0]
    assert ml.manage(e, p, 4.9, t(10, 3)) == (True, "وقف مرفوع") and e["usd"] == -10.0
    e0 = {"entry": 5.0, "peak": 6.5, "tdate": "2026-12-08"}
    assert not ml.manage(e0, dict(ml.V9), 4.9, t(10, 3))[0]      # s0 لا تتغير


def test_s0e_copies_s0_entry_independently():
    st = {"strat": ml.strat_variants("2026-12-10")}
    e0 = {"t": "2026-12-10T10:00-05:00", "side": "PUT", "entry": 5.0, "peak": 5.0}
    ml.open_copies(st, e0)
    got = {v["vid"]: v["open"] for v in st["strat"] if v["open"]}
    assert got == {"s0e": [e0], "s0o": [e0], "s0L": [e0], "s0G": [e0]} and got["s0e"][0] is not e0 and got["s0o"][0] is not e0
    assert "s0e" in ml.REGIME_SKIP
