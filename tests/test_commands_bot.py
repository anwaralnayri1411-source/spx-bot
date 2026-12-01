import json
from datetime import datetime

import commands_bot as cb
import mgt_lab as ml
import options_bot as ob


def test_parse_new_commands():
    assert cb.parse("المؤشر") == ("card", None)
    assert cb.parse("/لوحة_المؤشر") == ("card", None)
    assert cb.parse("لوحة الموشر") == ("card", None)
    assert cb.parse("/index") == ("card", None)
    assert cb.parse("سبكس") == ("spxboard", None)
    assert cb.parse("مختبر") == ("lab", None)
    assert cb.parse("مختبر الشركات") == ("stockslab", None)
    assert cb.parse("/stockslab") == ("stockslab", None)
    assert cb.parse("شركات") == ("stocksboard", None)
    assert cb.parse("الاوامر") == ("commands", None)
    assert cb.parse("/تحديث nvda") == ("company", "NVDA")
    assert cb.parse("NVDA") == ("company", "NVDA")
    assert cb.parse("كيف السوق اليوم") == (None, None)
    # كل زر في لوحة المفاتيح أمر معروف
    for row in json.loads(cb.KEYBOARD)["keyboard"]:
        for b in row:
            assert cb.parse(b)[0] is not None, b
    # قائمة «/» بأسماء لاتينية كلها معروفة
    for c, _ in cb.MENU:
        assert c.isascii() and cb.parse("/" + c)[0] is not None


def test_spx_board_text_reads_v9(tmp_path, monkeypatch):
    day = "2026-12-01"
    st = {"strat": [{"vid": "s0", "open": [
        {"t": f"{day}T10:56-05:00", "tdate": day, "sess": "rth", "side": "CALL", "strike": 7435.0, "entry": 4.8, "peak": 6.0}],
        "closed": [{"t": f"{day}T09:35-05:00", "tdate": day, "sess": "rth", "side": "PUT", "strike": 7300.0, "entry": 4.7,
                    "exit_px": 1.7, "exit_t": "09:50", "usd": -300.0},
                   {"t": "2026-11-30T09:35-05:00", "tdate": "2026-11-30", "sess": "rth", "side": "PUT", "strike": 7300.0,
                    "entry": 4.7, "exit_px": 9.4, "exit_t": "10:50", "usd": 470.0}]}]}
    p = tmp_path / "state.json"
    p.write_text(json.dumps(st), encoding="utf-8")
    monkeypatch.setattr(ml, "STATE", str(p))
    n = datetime(2026, 12, 1, 11, 0, tzinfo=ob.NY)
    t = cb.spx_board_text(n)
    assert "CALL 7435" in t and "PUT 7300" in t and "-300$" in t and "+470" not in t
    assert "مفتوحة (1)" in t and "مغلقة (1)" in t
    assert "لا توصيات" in cb.spx_board_text(datetime(2026, 12, 2, 11, 0, tzinfo=ob.NY))


def test_md_html_bold_and_escape():
    assert cb._md_html("**أ** <ب>") == "<b>أ</b> &lt;ب&gt;"
