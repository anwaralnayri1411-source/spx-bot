"""GEXMAP v1: مستويات خريطة الجاما ومنطق الإرسال (بلا شبكة)."""
from datetime import datetime

import pandas as pd

import gamma_map as gm

NY = gm.NY
T = 3 / (365 * 24)


def _chain(S=7100.0):
    rows = []
    for K in range(7030, 7175, 5):
        oi_c = 5000 if K == 7100 else (3000 if K == 7150 else (1500 if K == 7125 else 200))
        oi_p = 1000 if K == 7100 else (3000 if K == 7050 else (1500 if K == 7075 else 200))
        rows += [{"side": "C", "strike": float(K), "oi": oi_c, "iv": 0.18, "volume": 10},
                 {"side": "P", "strike": float(K), "oi": oi_p, "iv": 0.18, "volume": 10}]
    return pd.DataFrame(rows)


def test_levels_pivot_walls_supports():
    lv = gm.levels(_chain(), 7102.0, T)
    assert lv["pivot"] == 7100.0
    assert lv["call_wall"] == 7150.0 and lv["put_wall"] == 7050.0
    assert 7125.0 in lv["res"] and all(x > 7102 for x in lv["res"])
    assert 7075.0 in lv["sup"] and all(x < 7102 for x in lv["sup"])


def test_scenario_order():
    lv = {"pivot": 7100.0, "res": [7125.0, 7150.0], "sup": [7075.0, 7050.0], "call_wall": 7150.0,
          "put_wall": 7030.0, "flip": 7173.0}
    up, dn = gm.scenario(lv)
    assert up == [7125.0, 7150.0, 7173.0]
    assert dn == [7075.0, 7050.0, 7030.0]


def test_due_rules():
    lv = {"pivot": 7100.0, "call_wall": 7150.0, "put_wall": 7050.0, "flip": 7138.0}
    t0 = datetime(2026, 12, 14, 9, 20, tzinfo=NY)
    assert gm.due({}, lv, t0)[0]                                       # أول خريطة اليوم
    sent = {"day": "2026-12-14", "t": t0.isoformat(), "lv": lv}
    assert not gm.due(sent, dict(lv), datetime(2026, 12, 14, 10, 0, tzinfo=NY))[0]     # لا تغيّر
    moved = dict(lv, flip=7173.0)
    assert gm.due(sent, moved, datetime(2026, 12, 14, 10, 0, tzinfo=NY))[0]           # تحرك التحول 35
    assert not gm.due(sent, moved, datetime(2026, 12, 14, 9, 30, tzinfo=NY))[0]        # أقل من 15 دقيقة
    assert not gm.due(sent, dict(lv, pivot=7125.0), datetime(2026, 12, 14, 15, 50, tzinfo=NY))[0]   # بعد 15:45
    assert gm.due({"day": "2026-12-11", "lv": lv}, lv, datetime(2026, 12, 14, 9, 20, tzinfo=NY))[0]  # يوم جديد


def test_agent_line_and_card_html():
    lv = gm.levels(_chain(), 7102.0, T)
    line = gm.agent_line(lv, "10:00")
    assert "غير مختبرة" in line and "7,125" in line
    h = gm.card_html(lv, gm.strike_gex(_chain(), 7102.0, T), datetime(2026, 12, 14, 10, 0, tzinfo=NY))
    assert "نقطة الحسم" in h and "SPX" in h and "غير مختبرة" in h
    assert "7,173" not in gm.caption(dict(lv, flip=None), "أول خريطة اليوم")


def test_commands_bot_gamma_shortcut():
    import commands_bot as cb
    for t in ("الجاما", "/gamma", "جاما", "القاما", "خريطة الجاما"):
        assert cb.parse(t)[0] == "gamma", t
    assert any(c == "gamma" for c, _ in cb.MENU) and "الجاما" in cb.KEYBOARD


def test_morning_stability_marks(tmp_path, monkeypatch):
    monkeypatch.setattr(gm, "DIR", str(tmp_path))
    monkeypatch.setattr(gm, "MORNING", str(tmp_path / "m.json"))
    am = {"pivot": 7100.0, "res": [7125.0], "sup": [7075.0], "call_wall": 7150.0, "put_wall": 7000.0, "flip": 7138.0,
          "regime": "سالبة", "net_gex_m": -1.0}
    ms = gm.morning("2026-12-14", am)
    assert gm.morning("2026-12-14", dict(am, pivot=7050.0)) == ms          # الصباح لا يُستبدل
    now = dict(am, pivot=7050.0, flip=7110.0)
    st, nw = gm.split_stable(now, ms)
    assert 7150.0 in st and 7000.0 in st and 7050.0 in nw and 7110.0 in nw
    assert gm.stable(7138.4, ms) and not gm.stable(7050.0, ms)
    assert "ثابتة منذ الصباح" in gm.agent_line(now, "11:00", ms)
    assert "✦ جديدة: 7,050" in gm.caption(now, "x", False, ms)
    assert gm.morning("2026-12-15") is None
