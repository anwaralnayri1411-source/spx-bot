"""H-V9TICK: منطق المراقب اللحظي لخروج V9 (بلا شبكة)."""
import csv
from datetime import datetime

import v9_tick as vt

P = {"stop": 0.6, "exit": "tp100"}


def _tr(E=5.0):
    tp, sl = vt.levels(P, E)
    return {"symbol": "SPXW  261214C07150000", "entry": E, "tp": tp, "sl": sl, "full": True}


def test_levels_from_s0_params():
    assert vt.levels(P, 5.0) == (10.0, 2.0)
    assert vt.levels({"stop": 0.5, "exit": "tp50"}, 4.0) == (6.0, 2.0)


def test_target_touch_between_minutes_beats_minute_exit():
    tr = _tr()
    assert not vt.on_quote(tr, 9.9, 1)
    assert vt.on_quote(tr, 10.2, 2)            # لمس الهدف لحظياً
    assert tr["tick_exit"] == "هدف" and tr["tick_px"] == 10.0
    assert not vt.on_quote(tr, 3.0, 3)         # بعد الخروج لا تغيير
    vt.finalize(tr, {"exit_px": 3.1, "exit_t": "15:55", "usd": -190.0})   # الدقيقة لم ترَ الهدف
    assert tr["tick_usd"] == 500.0 and tr["diff"] == 690.0


def test_stop_uses_first_bid_under_stop():
    tr = _tr()
    assert vt.on_quote(tr, 1.8, 5)
    assert tr["tick_exit"] == "وقف" and tr["tick_px"] == 1.8
    vt.finalize(tr, {"exit_px": 1.5, "exit_t": "10:01", "usd": -350.0})
    assert tr["tick_usd"] == -320.0 and tr["diff"] == 30.0


def test_no_touch_equals_minute_result():
    tr = _tr()
    for b in (5.5, 7.0, 4.0):
        vt.on_quote(tr, b, 1)
    vt.finalize(tr, {"exit_px": 6.2, "exit_t": "15:55", "usd": 120.0})
    assert tr["tick_exit"] == "كالدقيقة" and tr["diff"] == 0.0 and tr["tick_peak"] == 7.0


def test_sync_adds_open_and_closes_from_lab():
    day = "2026-12-14"
    e = {"t": "2026-12-14T09:35-05:00", "tdate": day, "side": "CALL", "strike": 7150.0,
         "symbol": "SPXW  261214C07150000", "entry": 5.0}
    v = {"params": P, "open": [e], "closed": []}
    t0 = datetime.fromisoformat(e["t"]).timestamp()
    track = {}
    new, rows = vt.sync(track, v, day, t0 + 30)
    assert new == [e["symbol"]] and not rows and track[vt.key(e)]["full"]
    late = dict(e, t="2026-12-14T09:54-05:00")
    vt.sync(track, {"params": P, "open": [late], "closed": []}, day, t0 + 3600)
    assert not track[vt.key(late)]["full"]                      # بدأ البث متأخراً
    closed = dict(e, exit_px=10.4, exit_t="10:05", usd=540.0)
    new, rows = vt.sync(track, {"params": P, "open": [], "closed": [closed]}, day, t0 + 900)
    assert len(rows) == 1 and rows[0][4] == "كالدقيقة" and rows[0][12] == 0.0


def test_report_verdict(tmp_path):
    p = tmp_path / "log.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(vt.COLS)
        for i in range(20):
            w.writerow([f"2026-12-{i + 1:02d}", f"2026-12-{i + 1:02d}T10:00-05:00|CALL|7150", "X", 5.0, "هدف", 10.0, "",
                        10.0, 9.0, "10:01", 400.0, 500.0, 100.0, 1])
    L = vt.report(str(p), str(tmp_path / "r.md"))
    assert any("اللحظي أفضل" in x for x in L)
