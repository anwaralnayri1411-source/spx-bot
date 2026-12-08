import pandas as pd

import day_plan as dp


def bars(rows, start="2026-12-08 09:30"):
    idx = pd.date_range(start, periods=len(rows), freq="5min", tz="America/New_York")
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)


PUT_BREAK = {"name": "كسر", "side": "PUT", "kind": "break", "low": 7230, "high": 7235, "stop": 7252,
             "target1": 7217, "target2": 7205, "note": ""}


def test_break_put_reaches_targets():
    b = bars([[7240, 7245, 7235, 7238], [7238, 7239, 7226, 7228], [7228, 7242, 7225, 7240],
              [7240, 7241, 7215, 7216], [7216, 7217, 7200, 7204]])
    c = dp.scenario_check(PUT_BREAK, b)
    assert c["at"] == "09:40" and c["t1"] == "09:50" and c["t2"] == "09:55" and c["state"] == "t2"


def test_break_put_stopped_after_trigger():
    b = bars([[7240, 7241, 7226, 7228], [7228, 7255, 7227, 7250]])
    c = dp.scenario_check(PUT_BREAK, b)
    assert c["state"] == "stop" and c["stop"] == "09:40"


def test_void_before_trigger_and_wait():
    b = bars([[7240, 7253, 7238, 7250]])
    assert dp.scenario_check(PUT_BREAK, b)["state"] == "void"
    assert dp.scenario_check(PUT_BREAK, bars([[7240, 7245, 7236, 7240]]))["state"] == "wait"


def test_zone_call_with_ratio():
    s = {"name": "ارتداد", "side": "CALL", "kind": "zone", "low": 7200, "high": 7205, "stop": 7190,
         "target1": 7220, "target2": 7240, "note": ""}
    b = bars([[721.0, 721.2, 720.3, 720.5], [720.5, 722.5, 720.4, 722.2]])   # SPY × 10
    c = dp.scenario_check(s, b, ratio=10.0)
    assert c["at"] == "09:35" and c["state"] == "t1"


def test_bias_ok():
    assert dp.bias_ok("هابط", 100, 99) is True
    assert dp.bias_ok("صاعد", 100, 99) is False
    assert dp.bias_ok("نطاق", 100, 100.3) is True
    assert dp.bias_ok("غير محسوم", 100, 99) is None


def test_clean_active_text_and_score():
    raw = {"bias": "هابط", "confidence": 0.6, "read": "تحت المتوسطات", "open_expect": "ارتداد", "levels": [],
           "scenarios": [PUT_BREAK], "no_trade_if": "", "action": "انتظار", "buy": {}}
    p = dp.clean(raw, dp.PLAN_SCHEMA)
    assert "action" not in p and p["bias"] == "هابط"
    plan = {"day": "2026-12-08", "prep": dict(p, at="2026-12-08T09:01")}
    assert dp.active(plan) is plan["prep"]
    b = bars([[7240, 7241, 7226, 7228], [7228, 7229, 7210, 7212]])
    t = dp.plan_text(plan, b)
    assert "هابط" in t and "تحقق 09:35" in t and "هدف1 09:40" in t
    sc = dp.score(plan, b)
    assert sc["prep"]["ok"] is True and sc["prep"]["scen"][0]["t1"] == "09:40"
    assert "✅" in dp.score_text(sc)
    plan["open"] = dict(p, status="ملغاة", verdict="خطأ", at="2026-12-08T09:36")
    assert dp.active(plan) is None and "ألغيت" in dp.plan_text(plan)


def test_card_and_yesterday():
    p = {"bias": "صاعد", "confidence": 0.5, "scenarios": [PUT_BREAK], "status": "معدّلة"}
    assert dp.card_line("B", p, "open").startswith("B: صاعد (50%) [معدّلة]")
    assert dp.card_line("A", None) == "A: تعذر"
    y = dp.yesterday_text(bars([[720, 722, 719, 721], [721, 721.5, 718, 718.5]], "2026-12-07 09:30"), 10.0)
    assert "2026-12-07" in y and "7,180.0" in y


def test_plans_path():
    assert dp.plans_path("/x/ai_trader_b_state.json").replace("\\", "/") == "/x/ai_trader_b_plans.jsonl"


def test_run_plan_prep_open_and_decision_text(tmp_path, monkeypatch):
    import json
    from datetime import datetime
    from zoneinfo import ZoneInfo
    import ai_trader as at
    ny = ZoneInfo("America/New_York")
    st_path = tmp_path / "ai_trader_state.json"
    st_path.write_text(json.dumps(at.new_state()), encoding="utf-8")
    monkeypatch.setattr(at, "STATE", str(st_path))
    monkeypatch.setattr(at, "JOURNAL", str(tmp_path / "j.md"))
    monkeypatch.setattr(at, "gather", lambda now: ("## تحليل", [], {"SPX": 7240.0, "SPY": 724.0}, []))
    y = bars([[722, 725, 719, 720]], "2026-12-07 15:55")
    monkeypatch.setattr(at, "today_bars", lambda now, days=1: y)
    raw = {"bias": "هابط", "confidence": 0.6, "read": "ر", "open_expect": "ا", "levels": [], "scenarios": [PUT_BREAK],
           "no_trade_if": ""}
    seen = []
    monkeypatch.setattr(at, "ask_claude", lambda prompt, now, schema, system, kind="": seen.append(prompt) or dict(raw))
    p = at.run_plan(datetime(2026, 12, 8, 9, 1, tzinfo=ny), "prep", False, {})
    assert p["bias"] == "هابط" and p["pre_pct"] == round((724 / 720 - 1) * 100, 2)
    assert "جلسة أمس 2026-12-07" in seen[0]
    assert at.run_plan(datetime(2026, 12, 8, 9, 6, tzinfo=ny), "prep", False, {}) is None   # مرة واحدة
    monkeypatch.setattr(at, "ask_claude", lambda prompt, now, schema, system, kind="": seen.append(prompt)
                        or dict(raw, bias="غير محسوم", verdict="الافتتاح أعلى", status="معدّلة"))
    o = at.run_plan(datetime(2026, 12, 8, 9, 36, tzinfo=ny), "open", False, {})
    assert o["status"] == "معدّلة" and "خطتك قبل الافتتاح" in seen[-1]
    st = json.loads(st_path.read_text(encoding="utf-8"))
    t = dp.plan_text(at.day_plan_of(st, "2026-12-08"))
    assert "مراجعة الافتتاح" in t and "تحضيرك قبل الافتتاح كان: هابط" in t
    card = at.plan_card("open", o, None, datetime(2026, 12, 8, 9, 36, tzinfo=ny))
    assert "A: غير محسوم" in card and "B: تعذر" in card
