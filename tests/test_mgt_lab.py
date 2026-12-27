"""اختبارات مختبر التطوّر (H-MGTLAB). لا شبكة."""
import random
from datetime import datetime

import mgt_lab as ml

N = datetime(2026, 11, 5, 10, 0, tzinfo=ml.NY)


def test_initial_variants_and_control():
    vs = ml.initial_variants("2026-11-05")
    assert len(vs) == 12 and vs[0]["control"] and vs[0]["params"] == ml.CONTROL
    for v in vs[1:]:
        assert all(v["params"][k] in ml.GRID[k] for k in ml.GRID)
    assert len({ml.fmt(v["params"]) for v in vs}) >= 10                       # نسخ مختلفة


def test_side_pick_and_ladder():
    p = dict(ml.CONTROL)
    assert ml.side_for(p, 4, 20) == "CALL" and ml.side_for(p, -3, 16) == "PUT"
    assert ml.side_for(p, 4, 12) is None and ml.side_for(p, 2, 30) is None
    ch = [{"side": "CALL", "strike": 7720.0, "ask": 6.8}, {"side": "CALL", "strike": 7730.0, "ask": 3.4},
          {"side": "CALL", "strike": 7745.0, "ask": 1.6}]
    assert ml.pick(ch, "CALL", 7700, 3.5)["strike"] == 7730 and ml.pick(ch, "CALL", 7700, 1.5)["strike"] == 7745
    assert ml.pick(ch, "CALL", 7700, 7.0)["strike"] == 7720 and ml.pick(ch, "PUT", 7700, 3.5) is None
    v = {"params": dict(p, ladder=10, cap=2), "open": [{"side": "CALL", "tdate": "d", "t": "1", "S": 7700}], "closed": []}
    assert not ml.can_add(v, "CALL", 7705, "d") and ml.can_add(v, "CALL", 7710, "d")
    v["open"].append({"side": "CALL", "tdate": "d", "t": "2", "S": 7710})
    assert not ml.can_add(v, "CALL", 7730, "d")                               # السقف 2


def test_manage_exits():
    p = dict(ml.CONTROL)
    e = {"entry": 3.5, "tdate": "2026-11-05"}
    assert ml.manage(e, p, 5.3, N) == (True, "هدف") and e["usd"] == 180.0
    e = {"entry": 3.5, "tdate": "2026-11-05"}
    assert ml.manage(e, p, 1.7, N) == (True, "وقف")
    h = dict(p, exit="half")
    e = {"entry": 3.0, "tdate": "2026-11-05"}
    assert ml.manage(e, h, 6.5, N) == (False, "") and e["half"]
    assert ml.manage(e, h, 12.0, N) == (False, "")
    closed, why = ml.manage(e, h, 5.9, N)
    assert closed and why == "متحرك" and e["usd"] == round(0.5 * 350 + 0.5 * 290, 2)
    e = {"entry": 3.5, "tdate": "2026-11-05"}
    assert ml.manage(e, p, 3.0, N.replace(hour=15, minute=56))[1] == "انتهاء"


def test_evolve_replaces_losers_keeps_control():
    st = {"gen": 1, "variants": ml.initial_variants("2026-11-05")}
    for i, v in enumerate(st["variants"]):
        v["closed"] = [{"tdate": "2026-11-05", "usd": (i - 6) * 50.0} for _ in range(4)]
    txt = ml.evolve(st, "2026-11-05", random.Random(1))
    assert st["gen"] == 2 and "استُبدلت" in txt and "ضابطة" in txt
    assert st["variants"][0]["params"] == ml.CONTROL and st["variants"][0]["closed"]          # الضابطة باقية
    fresh = [v for v in st["variants"] if not v["closed"]]
    assert 1 <= len(fresh) <= 6 and all(v["vid"].endswith("g2") for v in fresh)
    st2 = {"gen": 1, "variants": ml.initial_variants("2026-11-05")}
    assert "لا استبدال" in ml.evolve(st2, "2026-11-05", random.Random(1))


def test_daily_message_is_plain():
    st = {"gen": 1, "variants": ml.initial_variants("2026-11-05")}
    for i, v in enumerate(st["variants"]):
        v["closed"] = [{"tdate": "2026-11-05", "usd": (i - 6) * 50.0} for _ in range(4)]
    board = ml.leaderboard(st, "2026-11-05")
    assert "أفضل 3 نسخ" in board and "الضابطة" in board and "🥇" in board and "🥉" in board
    assert "tp" not in board and "mml" not in board and "ADX" not in board
    ml.evolve(st, "2026-11-05", random.Random(1))
    txt = ml.changes_text(st)
    assert "خرجت" in txt and "عشوائية" in txt and "generations.md" in txt
    assert "لا استبدال" in ml.changes_text({"last_changes": []})
    assert "نصف العقد" in ml.plain(dict(ml.CONTROL, exit="half"))



def test_late_stages_exit():
    p = dict(ml.CONTROL, exit="late", stop=0.5)
    e = {"entry": 2.0, "tdate": "2026-11-05"}
    assert ml.manage(e, p, 2.9, N) == (False, "") and ml.manage(e, p, 4.2, N) == (False, "") and e["sl"] == 2.0
    assert ml.manage(e, p, 6.5, N) == (False, "") and e["sl"] == 3.0
    assert ml.manage(e, p, 8.5, N) == (False, "") and abs(e["sl"] - 5.1) < 1e-9
    assert ml.manage(e, p, 5.0, N) == (True, "وقف مرحلي") and e["usd"] == 300.0
    h = dict(p, exit="late_half")
    e = {"entry": 2.0, "tdate": "2026-11-05"}
    ml.manage(e, h, 4.0, N)
    assert e["half"] and e["half_usd"] == 100.0
    assert ml.manage(e, h, 2.0, N) == (True, "وقف مرحلي") and e["usd"] == 100.0
    e = {"entry": 2.0, "tdate": "2026-11-05"}
    assert ml.manage(e, p, 3.0, N.replace(hour=15, minute=56))[1] == "انتهاء"
    assert ml.manage({"entry": 2.0, "tdate": "2026-11-05"}, p, 0.9, N)[1] == "وقف مرحلي"
    assert "مراحل متأخرة" in ml.plain(p)


def test_ensure_exits_keeps_control_and_trades():
    st = {"gen": 2, "variants": ml.initial_variants("2026-11-05")}
    for v in st["variants"]:
        if v["params"]["exit"] in ("late", "late_half"):
            v["params"]["exit"] = "tp50"
    for v in st["variants"][:8]:
        v["closed"] = [{"usd": 1}]
    before = [dict(v["params"]) for v in st["variants"][:8]]
    ml.ensure_exits(st)
    exits = [v["params"]["exit"] for v in st["variants"]]
    assert exits.count("late") == 1 and exits.count("late_half") == 1
    assert [v["params"] for v in st["variants"][:8]] == before
    ml.ensure_exits(st)
    assert [v["params"]["exit"] for v in st["variants"]] == exits


def test_after_exit_tracking():
    c = {"symbol": "S", "tdate": "2026-11-05", "t": "x", "side": "PUT", "strike": 7000.0, "entry": 2.0, "exit_px": 3.0, "exit_t": "10:00", "usd": 100.0}
    old = {"symbol": "O", "tdate": "2026-11-05", "usd": 1.0}
    st = {"variants": [{"vid": "v1", "open": [], "closed": [c, old]}]}
    assert ml.tracked_symbols(st, "2026-11-05") == {"S"} and ml.tracked_symbols(st, "2026-11-06") == set()
    ml.track_after(st, {"S": {"bid": 5.0}, "O": {"bid": 9.0}}, N)
    ml.track_after(st, {"S": {"bid": 4.0}}, N.replace(hour=11))
    assert c["after_hi"] == 5.0 and c["after_hi_t"] == "10:00" and "after_hi" not in old
    assert ml.after_rows(st, "2026-11-05")[0]["after_hi"] == 5.0
    assert "+200$" in ml.left_text(st["variants"][0], "2026-11-05")


# ====================== H-TRENDPB: النسخ الثابتة s0–s3 ======================
import pandas as pd  # noqa: E402

D = "2026-11-05"


def _st5(events, fvgs, N, zone):
    return {"events": events, "fvgs": fvgs, "N": N, "pd": {"zone": zone}}


def _ctx(st5=None, h1="up", m5=None, orng=None):
    idx = pd.date_range("2026-11-05 09:30", periods=12, freq="5min", tz=ml.NY)
    return {"st5": st5, "h1_trend": h1, "m5": m5 if m5 is not None else pd.DataFrame({"c": range(12)}, index=idx), "or": orng}


def test_strat_variants_fixed_and_outside_evolution():
    sv = ml.strat_variants(D)
    names = ["s0", "s1", "s2", "s3", "s0b", "s0f", "s0v", "s0q", "s0j", "s0x", "s0h", "s0d", "s0r", "s0k", "s0p", "s0w", "s0i", "s0e", "s0o", "s0L", "s0G", "s0N"]
    assert [v["vid"] for v in sv] == names and all(v["pinned"] for v in sv)
    assert sv[0]["params"] == ml.V9 and all(v["params"] == dict(ml.V9, exit="struct") for v in sv[1:4])
    assert sv[4]["params"] == dict(ml.V9, ladder=5, cap=6) and sv[4]["level"] == 0       # v7g7 مجمّدة
    assert sv[5]["params"] == dict(ml.V9, flip=True) and sv[5]["level"] == 0             # H-FLIP
    assert sv[6]["params"] == dict(ml.V9, vwap=True, fastrev=True) and sv[6]["level"] == 0   # H-FASTREV
    assert sv[7]["params"] == dict(ml.V9, fast=True, score=3) and sv[7]["level"] == 0   # H-FASTTF
    assert sv[8]["params"] == dict(ml.V9, adx=20, adx_up=True, day_stops=3) and sv[8]["level"] == 0   # حماية J
    assert sv[9]["params"] == dict(ml.V9, adx=20, adx_up=True, day_stops=3, exit="half")             # s0x
    assert sv[10]["params"] == dict(ml.V9, exit="half") and sv[10]["level"] == 0                     # s0h
    assert sv[11]["params"] == dict(ml.V9, daybias=3, not_before="09:45") and sv[11]["level"] == 0  # s0d
    st = {"gen": 1, "variants": ml.initial_variants(D), "strat": sv}
    for v in st["variants"]:
        v["closed"] = [{"tdate": D, "usd": -500.0}] * 3
    ml.evolve(st, D, random.Random(1))
    assert [v["vid"] for v in st["strat"]] == names   # التطور لا يمس النسخ الثابتة
    assert len(ml.all_variants(st)) == 34
    old = {"strat": [dict(v, closed=[{"tdate": D, "usd": 1.0}]) for v in sv[:4]]}
    ml.ensure_strat(old, D)
    assert [v["vid"] for v in old["strat"]] == names and old["strat"][0]["closed"]
    assert "v7g7" in ml.strat_text(st, D) and "الانقلاب" in ml.strat_text(st, D)
    assert "s3" in ml.strat_text(st, D) and "دخول الهيكل" in ml.strat_text(st, D)


def test_flip_closes_all_then_allows_opposite(tmp_path, monkeypatch):
    monkeypatch.setattr(ml, "DIR", str(tmp_path))
    monkeypatch.setattr(ml, "TRADES", str(tmp_path / "t.csv"))
    v = [x for x in ml.strat_variants(D) if x["vid"] == "s0f"][0]
    e = {"t": f"{D}T09:35", "tdate": D, "side": "PUT", "strike": 6980.0, "symbol": "P1", "entry": 5.1, "S": 7150.0, "peak": 5.1}
    v["open"] = [dict(e), dict(e, symbol="P2", t=f"{D}T09:40", entry=5.0)]
    qs = {"P1": {"bid": 3.1}, "P2": {"bid": 3.0}}
    s0 = [x for x in ml.strat_variants(D) if x["vid"] == "s0"][0]
    s0["open"] = [dict(e)]
    assert ml.flip_close(s0, 5, 22, True, qs, N) == 0 and s0["open"]              # s0 لا تنقلب
    assert ml.flip_close(v, 5, 22, False, qs, N) == 0                              # لا شمعة جديدة
    assert ml.flip_close(v, 3, 22, True, qs, N) == 0                               # أصوات دون 4
    assert ml.flip_close(v, 5, 12, True, qs, N) == 0                               # ADX دون 15
    assert ml.flip_close(v, -5, 22, True, qs, N) == 0                              # الجهة نفسها
    assert ml.flip_close(v, 5, 22, True, {"P1": qs["P1"]}, N) == 0                 # سعر ناقص
    assert ml.flip_close(v, 5, 22, True, qs, N) == 2 and v["open"] == []
    assert [c["usd"] for c in v["closed"]] == [-200.0, -200.0] and all(c["flip"] for c in v["closed"])
    ok, _, _ = ml.strat_wants(v, None, N, "CALL", 5, 22, 7200.0, D, True)
    assert ok                                                                       # بعد الإغلاق يدخل الجهة الجديدة


def test_manage_struct_half_runner_and_exits():
    p = dict(ml.V9, exit="struct")
    e = {"entry": 5.0, "tdate": D}
    assert ml.manage_struct(e, p, 1.9, N) == (True, "وقف") and e["usd"] == -310.0
    e = {"entry": 5.0, "tdate": D}
    assert ml.manage_struct(e, p, 10.0, N) == (False, "") and e["half"] and e["half_usd"] == 250.0
    assert ml.manage_struct(e, p, 16.0, N) == (False, "") and e["sl"] == 7.5      # قمة +220% ← الوقف +50%
    closed, why = ml.manage_struct(e, p, 7.4, N)
    assert closed and why == "وقف مرحلي" and e["usd"] == round(250 + 0.5 * 240, 2)
    e = {"entry": 5.0, "tdate": D}
    ml.manage_struct(e, p, 10.0, N)
    assert ml.manage_struct(e, p, 9.0, N, broken=True) == (True, "كسر الهيكل") and e["usd"] == 450.0
    e = {"entry": 5.0, "tdate": D}
    assert ml.manage_struct(e, p, 4.0, N.replace(hour=15, minute=45)) == (True, "وقت")
    e = {"entry": 5.0, "tdate": D}
    assert ml.manage_struct(e, p, 4.0, N, broken=True) == (False, "")             # الكسر يخص الباقي فقط


def test_structure_broken_only_after_entry():
    t = pd.Timestamp("2026-11-05 11:00", tz=ml.NY)
    st5 = {"events": [{"dir": "down", "t": t}]}
    assert ml.structure_broken({"st5": st5}, "CALL", "2026-11-05T11:02-05:00")     # الشمعة أُغلقت 11:05 بعد الدخول
    assert not ml.structure_broken({"st5": st5}, "CALL", "2026-11-05T11:10-05:00")
    assert not ml.structure_broken({"st5": st5}, "PUT", "2026-11-05T10:00-05:00")
    assert not ml.structure_broken(None, "CALL", "2026-11-05T10:00-05:00")


def test_day_filter_window_chop_and_events():
    idx = pd.date_range("2026-11-05 09:30", periods=12, freq="5min", tz=ml.NY)
    trend = pd.DataFrame({"c": [100, 101, 102, 101, 102, 103, 104, 105, 106, 107, 108, 109]}, index=idx)
    chop = pd.DataFrame({"c": [100, 101, 102, 101, 102, 103, 104, 99, 97, 101, 100, 100]}, index=idx)
    assert not ml.chop_day(_ctx(m5=trend, orng=(103.5, 99.5)))
    assert ml.chop_day(_ctx(m5=chop, orng=(103.5, 99.5)))
    ok = _ctx(m5=trend, orng=(103.5, 99.5))
    assert ml.day_ok(ok, N.replace(hour=10, minute=30)) and not ml.day_ok(ok, N.replace(hour=9, minute=55))
    assert not ml.day_ok(ok, N.replace(hour=14, minute=31))
    assert ml.near_event(datetime(2026, 12, 9, 13, 30, tzinfo=ml.NY))                 # قبل قرار الفيدرالي 14:00
    assert ml.near_event(datetime(2026, 12, 9, 14, 10, tzinfo=ml.NY))
    assert not ml.near_event(datetime(2026, 12, 9, 14, 20, tzinfo=ml.NY))
    assert not ml.near_event(datetime(2026, 11, 13, 10, 30, tzinfo=ml.NY))             # PPI 08:30 انتهت نافذته


def test_smc_setup_needs_every_condition():
    p = dict(ml.V9)
    ev = {"dir": "up", "kind": "MSS", "fvg": True, "i": 8, "origin": 4}
    f = {"dir": "up", "i": 6, "touch_i": 11, "touch": "strong", "ce": 101.25}
    good = _ctx(_st5([ev], [f], 12, "discount"))
    su = ml.smc_setup(good, "CALL", 4, 20, p)
    assert su and su["kind"] == "MSS" and su["ce"] == 101.25
    assert ml.smc_setup(good, "CALL", 3, 20, p) is None                               # الأصوات أقل من 4
    assert ml.smc_setup(good, "PUT", -4, 20, p) is None
    assert ml.smc_setup(_ctx(_st5([ev], [f], 12, "discount"), h1="down"), "CALL", 4, 20, p) is None
    assert ml.smc_setup(_ctx(_st5([ev], [f], 12, "premium")), "CALL", 4, 20, p) is None
    assert ml.smc_setup(_ctx(_st5([dict(ev, fvg=False)], [f], 12, "discount")), "CALL", 4, 20, p) is None
    assert ml.smc_setup(_ctx(_st5([ev], [dict(f, touch="normal")], 12, "discount")), "CALL", 4, 20, p) is None
    assert ml.smc_setup(_ctx(_st5([ev], [dict(f, touch_i=10)], 12, "discount")), "CALL", 4, 20, p) is None
    assert ml.smc_setup(_ctx(_st5([ev], [dict(f, i=3)], 12, "discount")), "CALL", 4, 20, p) is None   # فجوة خارج ساق الكسر


def test_strat_wants_one_direction_cap_and_once():
    sv = {v["vid"]: v for v in ml.strat_variants(D)}
    now = N.replace(hour=10, minute=30)
    ctx = _ctx(_st5([{"dir": "up", "kind": "BOS", "fvg": True, "i": 8, "origin": 4}],
                    [{"dir": "up", "i": 6, "touch_i": 11, "touch": "strong", "ce": 1.0}], 12, "discount"), orng=(50, -5))
    s0 = sv["s0"]
    assert ml.strat_wants(s0, None, now, "CALL", 4, 20, 7700, D, True)[0]
    assert not ml.strat_wants(s0, None, now, "CALL", 4, 20, 7700, D, False)[0]      # بلا شمعة جديدة ولا مركز
    s0["open"].append({"side": "PUT", "tdate": D, "t": "1", "S": 7700})
    assert not ml.strat_wants(s0, None, now, "CALL", 4, 20, 7700, D, True)[0]       # لا CALL مع PUT مفتوح
    assert not ml.strat_wants(sv["s2"], ctx, N.replace(hour=9, minute=50), "CALL", 4, 20, 7700, D, True)[0]
    assert ml.strat_wants(sv["s2"], ctx, now, "CALL", 4, 20, 7700, D, True)[0]
    s3 = sv["s3"]
    ok, trig, su = ml.strat_wants(s3, ctx, now, "CALL", 4, 20, 7700, D, True)
    assert ok and trig == "BOS"
    s3["open"].append({"side": "CALL", "tdate": D, "t": "x", "S": 7700, "setup": su["key"]})
    assert not ml.strat_wants(s3, ctx, now, "CALL", 4, 20, 7700, D, True)[0]        # الإعداد نفسه مرة واحدة
    s3["open"] = [{"side": "CALL", "tdate": D, "t": str(i), "S": 7700, "setup": f"k{i}"} for i in range(3)]
    assert not ml.strat_wants(s3, dict(ctx), now, "CALL", 4, 20, 7700, D, True)[0]  # السقف 3 في اليوم


def test_strat_ctx_on_minute_bars():
    import numpy as np
    idx = pd.date_range("2026-11-04 09:30", "2026-11-05 11:00", freq="1min", tz=ml.NY)
    px = 7600 + np.cumsum(np.sin(np.arange(len(idx)) / 37.0) * 0.8 + 0.05)
    m1 = pd.DataFrame({"o": px, "h": px + 0.6, "l": px - 0.6, "c": px + 0.1, "v": 100.0}, index=idx)
    now = datetime(2026, 11, 5, 11, 0, tzinfo=ml.NY)
    ctx = ml.strat_ctx(m1, now)
    assert len(ctx["m5"]) == 18 and ctx["m5"].index[0].hour == 9                     # شموع اليوم المكتملة فقط
    assert ctx["or"] and ctx["or"][0] >= ctx["or"][1] and ctx["st5"] is not None
    assert ctx["h1_trend"] in ("up", "down", None)
    ml.chop_day(ctx), ml.day_ok(ctx, now)


def test_open_mirrors_same_side_by_delta():
    st = {"mirror": ml.mirror_variants(D)}
    e0 = {"t": f"{D}T10:00-05:00", "sess": "rth", "tdate": D, "side": "PUT", "score": -4, "adx": 20, "trigger": "any",
          "delta": -0.3}
    rows = [{"side": "PUT", "strike": 690.0, "bid": 0.4, "ask": 0.45, "delta": -0.31, "symbol": "P690"},
            {"side": "PUT", "strike": 680.0, "bid": 0.1, "ask": 0.12, "delta": -0.1, "symbol": "P680"},
            {"side": "CALL", "strike": 710.0, "bid": 0.4, "ask": 0.45, "delta": 0.3, "symbol": "C710"}]
    n = ml.open_mirrors(st, e0, None, chain_fn=lambda d, S, u, r: rows, spot_fn=lambda s: 700.0)
    assert n == 2 and all(v["open"][0]["symbol"] == "P690" and v["open"][0]["side"] == "PUT" for v in st["mirror"])
    assert ml.open_mirrors({"mirror": ml.mirror_variants(D)}, e0, None, chain_fn=lambda *a: rows, spot_fn=lambda s: None) == 0
    assert "مرآة" in ml.mirror_text(st, D)


def test_fastrev_vwap_total_and_block():
    det = {"session": -1, "M1": 1, "M5": 1}
    # السعر 7250 تحت الافتتاح 7275، وVWAP SPX = 720×7250/725 = 7200 فالسعر فوقه
    assert ml.vwap_total(-3, det, 7250.0, 7275.0, (720.0, 725.0)) == -3 - (-1) + 0   # افتتاح −1 وVWAP +1 → الجلسة 0
    assert ml.vwap_total(-3, det, 7250.0, 7275.0, None) == -3                         # تعذّر الجلب: المجموع الأصلي
    assert ml.vwap_total(-3, det, 7250.0, 7300.0, (735.0, 725.0)) == -3               # تحت الاثنين: −1 كما هو
    v = {"params": dict(ml.V9, fastrev=True), "open": [{"side": "PUT"}]}
    assert ml.fastrev_block(v, det, "PUT")                                            # M1 وM5 صاعدان ضد PUT
    assert not ml.fastrev_block(v, dict(det, M5=0), "PUT")
    assert not ml.fastrev_block(v, det, "CALL")                                       # لا CALL مفتوح
    assert not ml.fastrev_block(dict(v, params=ml.V9), det, "PUT")                    # s0 لا تتأثر
    assert not ml.fastrev_block(dict(v, open=[]), det, "PUT")                         # أول دخول لا يُحجب


def test_fast_frames_total_agree_and_retired():
    det = {"M1": 1, "M5": 1, "M15": -1, "M30": -1, "session": 1, "pressure": 0, "flow": 0}
    assert ml.fast_total(det) == 3                                    # البطيئان لا يدخلان
    assert ml.fast_agree(det, "CALL") and not ml.fast_agree(det, "PUT")
    assert not ml.fast_agree(dict(det, M5=0), "CALL")
    v = [x for x in ml.strat_variants(D) if x["vid"] == "s0q"][0]
    assert ml.side_for(v["params"], ml.fast_total(det), 20.0) == "CALL"   # 3 من 5 تكفي
    assert ml.side_for(v["params"], ml.fast_total(det), 12.0) is None     # ADX كما في v9
    st = {"strat": [{"vid": "s0c", "open": [], "closed": []}, {"vid": "s0", "open": [], "closed": []}], "chop_hist": []}
    ml.ensure_strat(st, D)
    assert "s0c" not in [x["vid"] for x in st["strat"]] and "s0q" in [x["vid"] for x in st["strat"]] and "chop_hist" not in st


def test_s0j_adx_rising_and_day_stops():
    from datetime import datetime, timedelta
    now = datetime(2026, 12, 2, 10, 30, tzinfo=ml.NY)
    v = [x for x in ml.strat_variants(D) if x["vid"] == "s0j"][0]
    st = {}
    assert ml.j_block(v, st, now, 25.0, D)                           # بلا تاريخ = لا دخول
    for i, a in enumerate((20.0, 21.0, 22.0, 23.0, 24.0, 25.0)):
        ml.note_adx(st, now - timedelta(minutes=6 - i), a)
    assert not ml.adx_rising(st, now, 21.0) and ml.adx_rising(st, now, 21.5)   # قبل 5د كانت 21
    assert not ml.j_block(v, st, now, 26.0, D)
    assert ml.j_block(v, st, now, 20.5, D)                           # هابط
    ml.note_adx(st, now, float("nan"))                                # NaN لا يُحفظ
    assert all(a == a for _, a in st["adx_hist"])
    v["closed"] = [{"tdate": D, "why": "وقف"}] * 2 + [{"tdate": D, "why": "هدف"}]
    assert not ml.j_block(v, st, now, 26.0, D)
    v["closed"].append({"tdate": D, "why": "وقف"})
    assert ml.j_block(v, st, now, 26.0, D)                           # 3 وقوف = توقف اليوم
    s0 = ml.strat_variants(D)[0]
    s0["closed"] = v["closed"]
    assert not ml.j_block(s0, {}, now, 16.0, D)                       # s0 لا تتأثر


def test_day_capital_and_split_totals():
    v = {"vid": "s0", "params": ml.V9, "open": [{"tdate": D, "t": f"{D}T11:00-05:00", "entry": 5.0}],
         "closed": [{"tdate": D, "t": f"{D}T10:00-05:00", "exit_t": "10:30", "entry": 5.0, "usd": 500.0},
                    {"tdate": D, "t": f"{D}T10:10-05:00", "exit_t": "11:00", "entry": 4.0, "usd": -240.0},
                    {"tdate": "2026-01-01", "t": "2026-01-01T10:00-05:00", "exit_t": "10:30", "entry": 9.0, "usd": 900.0}]}
    assert ml.day_capital(v, D) == 900.0                       # 5$ و4$ مفتوحان معاً؛ خروج 11:00 قبل دخول 11:00
    line = ml.day_line(v, D)
    assert "+260$" in line and "2 صفقة" in line and "900$" in line and "+1,160" not in line
    st = {"gen": 1, "variants": ml.initial_variants(D), "strat": [v], "mirror": [], "vp": []}
    tot = ml.totals_text(st, D)
    assert "الإجمالي" in tot and "s0: +1,160$ في 3 صفقة" in tot
    assert "رأس المال" in ml.strat_text(st, D) and "+1,160" not in ml.strat_text(st, D)


def test_chase_block_s0_only():
    import pandas as pd
    import mgt_lab as ml
    now = pd.Timestamp("2026-12-02 09:50", tz=ml.NY).to_pydatetime()
    idx = pd.date_range(now - pd.Timedelta(minutes=30), now, freq="1min")
    m1 = pd.DataFrame({"c": [7385.0] * 11 + [7385.0 + i * 1.65 for i in range(1, 21)]}, index=idx)   # +33 في 20د
    s0, s0f = {"vid": "s0"}, {"vid": "s0f"}
    assert ml.chase_block(s0, m1, now, "CALL") == 33.0
    assert ml.chase_block(s0, m1, now, "PUT") is None
    assert ml.chase_block(s0f, m1, now, "CALL") is None
    calm = m1.assign(c=7400.0)
    assert ml.chase_block(s0, calm, now, "CALL") is None and ml.chase_block(s0, None, now, "CALL") is None


def test_s0d_day_bias_block(tmp_path, monkeypatch):
    D = "2026-12-04"
    v = [x for x in ml.strat_variants(D) if x["vid"] == "s0d"][0]
    s0 = [x for x in ml.strat_variants(D) if x["vid"] == "s0"][0]
    t935 = datetime(2026, 12, 4, 9, 35, tzinfo=ml.ms.NY)
    t1000 = t935.replace(hour=10, minute=0)
    assert ml.bias_block(v, t935, "PUT", D, bias=(1.0, 5.0))            # قبل 09:45
    assert ml.bias_block(v, t1000, "CALL", D, bias=(1.0, 5.0))          # عكس الميل الهابط
    assert not ml.bias_block(v, t1000, "PUT", D, bias=(1.0, 5.0))
    assert not ml.bias_block(v, t1000, "CALL", D, bias=(3.0, 4.0))      # فارق 1 = مسموح
    assert ml.bias_block(v, t1000, "PUT", D, bias=(5.0, 2.0))
    assert not ml.bias_block(s0, t935, "CALL", D, bias=(1.0, 7.0))      # s0 لا تتأثر
    f = tmp_path / "lb.csv"
    f.write_text("\n".join(["time,status,bull_live,bear_live,bull_yahoo,bear_yahoo",
                            "2026-12-03T15:00-05:00,ok,6,1,6,1",
                            "2026-12-04T09:45-05:00,ok,1.0,5.0,1,6",
                            "2026-12-04T09:50-05:00,ok,,,2,7",
                            "2026-12-04T10:30-05:00,ok,4,0,4,0"]) + "\n", encoding="utf-8")
    assert ml.day_bias(D, t935, str(f)) is None                          # لا صف لليوم بعد
    assert ml.day_bias(D, t935.replace(hour=9, minute=47), str(f)) == (1.0, 5.0)
    assert ml.day_bias(D, t1000, str(f)) == (2.0, 7.0)                  # احتياط ياهو
    assert ml.day_bias(D, t1000.replace(hour=11), str(f)) == (4.0, 0.0)


def _m1(points):
    """شموع دقيقة من [(دقائق منذ 09:30، سعر)] بخطوط مستقيمة بينها."""
    import numpy as np
    t0 = datetime(2026, 12, 4, 9, 30, tzinfo=ml.ms.NY)
    xs, ys = zip(*points)
    mins = np.arange(0, xs[-1] + 1)
    c = np.interp(mins, xs, ys)
    idx = pd.DatetimeIndex([t0 + pd.Timedelta(minutes=int(m)) for m in mins])
    return pd.DataFrame({"o": c, "h": c + 0.5, "l": c - 0.5, "c": c, "v": 1.0}, index=idx)


def test_market_regime_states():
    t = lambda m: datetime(2026, 12, 4, 9, 30, tzinfo=ml.ms.NY) + pd.Timedelta(minutes=m)
    # يوم 4/12: قمة 7374 ثم قاع 7300 (جدار) يصمد ثلاث مرات ثم ارتداد إلى 7326
    day = [(0, 7354), (5, 7374), (40, 7300.5), (50, 7312), (60, 7301), (70, 7310), (80, 7301.5), (95, 7322), (100, 7330)]
    m1 = _m1(day)
    r = ml.market_regime(m1, t(101), 7330.0, (1.25, 3.5), ([7300.0], [7400.0]))
    assert r["state"] == "انقلاب صاعد" and r["close"] == "PUT" and r["allow"] == {"CALL": True, "PUT": False}
    r = ml.market_regime(m1, t(101), 7335.0, (1.0, 9.0), ([7300.0], [7400.0]))       # الميل هابط بقوة والسعر ابتعد عن الجدار
    assert r["state"] == "اتجاه هابط" and not r["allow"]["CALL"]
    m1b = _m1(day[:7])                                                                  # عند الجدار قبل الارتداد
    r = ml.market_regime(m1b, t(81), 7330.0, (1.0, 9.0), ([7300.0], []))
    assert r["state"].startswith("صمود") and r["allow"]["CALL"]
    r = ml.market_regime(_m1(day[:3]), t(41), 7340.0, (1.0, 9.0), ([], []))          # اتجاه هابط واندفاع
    assert r["state"] == "اتجاه هابط" and r["allow"] == {"CALL": False, "PUT": False}
    r = ml.market_regime(_m1(day[:3] + [(55, 7312)]), t(56), 7340.0, (1.0, 9.0), ([], []))   # ارتداد داخل الاتجاه
    assert r["state"] == "اتجاه هابط" and r["allow"] == {"CALL": False, "PUT": True}
    r = ml.market_regime(_m1([(0, 7354), (10, 7358)]), t(11), 7356.0, (1.0, 2.0), ([], []))
    assert r["state"] == "نطاق ضيق" and not any(r["allow"].values())
    r = ml.market_regime(_m1([(0, 7354), (20, 7380), (40, 7350), (60, 7356)]), t(61), 7360.0, (2.0, 2.0), ([], []))
    assert r["state"] == "تذبذب" and r["allow"] == {"CALL": True, "PUT": False}


def test_regime_close_and_skip_s0(tmp_path, monkeypatch):
    monkeypatch.setattr(ml, "DIR", str(tmp_path))
    monkeypatch.setattr(ml, "TRADES", str(tmp_path / "t.csv"))
    now = datetime(2026, 12, 4, 11, 10, tzinfo=ml.ms.NY)
    e = {"t": "2026-12-04T10:20", "tdate": "2026-12-04", "side": "PUT", "strike": 7260.0, "symbol": "P1", "entry": 4.0, "S": 7305.0, "peak": 4.0}
    v = [x for x in ml.strat_variants("2026-12-04") if x["vid"] == "s0d"][0]
    s0 = [x for x in ml.strat_variants("2026-12-04") if x["vid"] == "s0"][0]
    v["open"], s0["open"] = [dict(e), dict(e, side="CALL", symbol="C1")], [dict(e)]
    qs = {"P1": {"bid": 2.5}, "C1": {"bid": 3.0}}
    assert ml.regime_close(v, "PUT", qs, now) == 1 and [x["side"] for x in v["open"]] == ["CALL"]
    assert v["closed"][-1]["usd"] == -150.0
    assert ml.regime_close(s0, "PUT", qs, now) == 0 and s0["open"]


def test_flow_walls(tmp_path):
    f = tmp_path / "fl.csv"
    f.write_text("date,time,spot,call_wall,put_wall,vol_call_wall,vol_put_wall\n"
                 "2026-12-04,10:27,7313,7400,7300,7400,7300\n2026-12-04,10:32,7320,7400,7300,7350,7290\n", encoding="utf-8")
    assert ml.flow_walls("2026-12-04", str(f)) == ([7300.0, 7290.0], [7400.0, 7350.0])
    assert ml.flow_walls("2026-12-05", str(f)) == ([], [])


def test_range_box_inside_break_and_entries():
    t = lambda m: datetime(2026, 12, 4, 9, 30, tzinfo=ml.ms.NY) + pd.Timedelta(minutes=m)
    # هبوط ثم صندوق 7300–7330 لقرابة 90 دقيقة ثم كسر فوق 7330
    pts = [(0, 7374), (40, 7302)]
    for i in range(9):
        pts += [(45 + i * 10, 7328), (50 + i * 10, 7302)]
    m1 = _m1(pts)
    b = ml.range_box(m1, t(136))
    assert b and b["status"] == "inside" and 7300 <= b["lo"] <= 7302 and 7328 <= b["hi"] <= 7330 and b["n"] >= 8
    v_in = [x for x in ml.strat_variants(D) if x["vid"] == "s0r"][0]
    v_bk = [x for x in ml.strat_variants(D) if x["vid"] == "s0k"][0]
    assert ml.box_wants(v_in, b, 7304.0, "CALL") and not ml.box_wants(v_in, b, 7315.0, "CALL")
    assert ml.box_wants(v_in, b, 7326.0, "PUT") and not ml.box_wants(v_bk, b, 7304.0, "CALL")
    m1k = _m1(pts + [(150, 7345), (160, 7331)])                      # كسر ثم عودة لإعادة الاختبار
    bk = ml.range_box(m1k, t(161))
    assert bk["status"] == "break_up"
    assert ml.box_wants(v_bk, bk, 7331.0, "CALL") and not ml.box_wants(v_bk, bk, 7345.0, "CALL")
    assert ml.box_close_side(v_in, bk, 7331.0) == "PUT"              # الكسر يغلق PUT داخل النطاق
    m1f = _m1(pts + [(145, 7336), (155, 7318)])                      # كسر فاشل
    bf = ml.range_box(m1f, t(156))
    assert bf["status"] == "inside" and ml.box_close_side(v_bk, bf, 7318.0) == "CALL"
    assert ml.range_box(_m1([(0, 7354), (30, 7300)]), t(31)) is None
    assert "s0r" in ml.REGIME_SKIP and "s0k" in ml.REGIME_SKIP
