"""اختبارات أدوات B (H-BTOOLS). لا شبكة ولا طلبات Claude."""
import json
import os
from datetime import datetime
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd

import ai_trader as at
import b_tools as bt


def _hist(days=60, drift=0.02):
    """أيام صناعية: كل شمعة 5د ترتفع drift% (أو تنخفض إن كان سالباً)."""
    out, pc = [], 100.0
    for i in range(days):
        o = pc
        c = o * (1 + drift / 100) ** np.arange(1, 79)
        op = np.concatenate([[o], c[:-1]])
        a = np.stack([op, np.maximum(op, c) + 0.01, np.minimum(op, c) - 0.01, c, np.full(78, 1000.0)], 1)
        out.append((f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", a, pc))
        pc = float(c[-1])
    return out


def test_backtest_direction_and_naive():
    h = _hist()
    txt, s = bt.backtest({"direction": "up", "conditions": [], "from": "10:00", "to": "10:00", "exit": "15:00"}, h)
    assert s["idea"]["n"] == 60 and s["idea"]["win"] == 100.0 and s["idea"]["avg"] > 0
    _, d = bt.backtest({"direction": "down", "conditions": [], "from": "10:00", "to": "10:00", "exit": "15:00"}, h)
    assert d["idea"]["win"] == 0.0
    _, t = bt.backtest({"direction": "up", "conditions": [], "from": "10:00", "to": "10:00", "exit": "15:50", "target_pct": 0.1}, h)
    assert t["idea"]["avg"] == 0.1                      # الهدف يُضرب
    _, n = bt.backtest({"direction": "up", "conditions": [{"feature": "move_pct", "op": ">", "value": 50}],
                        "from": "10:00", "to": "15:00", "exit": "15:50"}, h)
    assert n["idea"]["n"] == 0 and "فكرتك" not in bt.backtest({"direction": "up", "conditions": [{"feature": "move_pct", "op": ">", "value": 50}],
                                                              "from": "10:00", "to": "15:00", "exit": "15:50"}, h)[0]


def test_backtest_condition_first_bar_and_bad_feature():
    h = _hist(drift=0.02)
    f = bt.features(h)
    assert f["orb"][0, 5] == 0 and f["orb"][0, 10] == 1 and f["ema_trend"][0, 40] == 1
    _, s = bt.backtest({"direction": "up", "conditions": [{"feature": "move_pct", "op": ">=", "value": 0.5}],
                        "from": "09:30", "to": "15:00", "exit": "15:50"}, h)
    assert s["idea"]["n"] == 60
    txt, none = bt.backtest({"direction": "up", "conditions": [{"feature": "magic", "op": ">", "value": 1}], "from": "10:00",
                             "to": "11:00", "exit": "15:00"}, h)
    assert none is None and "غير مفهوم" in txt


def test_playbook_requires_backtest(tmp_path):
    pb, bl = str(tmp_path / "pb.json"), str(tmp_path / "bt.jsonl")
    now = datetime(2026, 12, 7, 10, 15, tzinfo=at.NY)
    assert "مرفوض" in bt.playbook({"action": "write", "name": "x", "backtest_id": "BT-0"}, now, [], pb, bl)
    _, s = bt.backtest({"direction": "up", "conditions": [], "from": "10:00", "to": "10:00", "exit": "15:00"}, _hist())
    bid = bt.bt_save({"direction": "up"}, s, now, bl)
    assert bid == "BT-1207-1015-1"
    assert "سُجّلت" in bt.playbook({"action": "write", "name": "ارتداد", "idea": "شراء", "when": "نطاق", "backtest_id": bid}, now, [], pb, bl)
    closed = [{"playbook": "ارتداد", "pnl": 50.0}, {"playbook": "ارتداد", "pnl": -20.0}, {"pnl": 9.0}]
    r = bt.playbook({"action": "read"}, now, closed, pb, bl)
    assert "ارتداد" in r and "حياً: 2 صفقة، رابحة 50%، صافي +30$" in r
    assert "ارتداد" in bt.playbook_brief(closed, pb)
    bt.playbook({"action": "retire", "name": "ارتداد", "reason": "فشل"}, now, closed, pb, bl)
    assert "فارغ" in bt.playbook({"action": "read"}, now, closed, pb, bl)


def test_indicators_and_contracts():
    idx = pd.date_range("2026-12-07 09:30", periods=60, freq="5min", tz=at.NY)
    c = 700 + np.arange(60) * 0.1
    b = pd.DataFrame({"Open": c - .05, "High": c + .1, "Low": c - .1, "Close": c, "Volume": 1000.0}, index=idx)
    assert "فوقه" in bt.indicator_text(b, "ema", 9)
    assert float(bt.indicator_text(b, "rsi").split("= ")[1].split(" (")[0].split(",")[-1]) > 70
    assert "ADX14" in bt.indicator_text(b, "adx") and "VWAP" in bt.indicator_text(b, "vwap")
    assert "POC" in bt.indicator_text(b, "profile") and "نطاق أول 30د" in bt.indicator_text(b, "orb")
    menu = [{"symbol": f"S{k}", "under": "SPY", "side": "CALL", "strike": k, "expiry": "2026-12-07", "bid": 1, "ask": 1.1,
             "delta": .4, "iv": .2, "volume": 10, "oi": 5} for k in (700, 705, 710)]
    t = bt.contracts_text(menu, {"SPY": 704}, {"under": "SPY", "side": "CALL", "n": 2})
    assert "S705" in t and "S700" in t and "S710" not in t
    assert "لا عقود" in bt.contracts_text(menu, {"SPY": 704}, {"under": "SPX", "side": "PUT"})


def test_b_menu_text_and_pace():
    menu = [{"symbol": "A", "ask": 4.9}, {"symbol": "B", "ask": 5.1}, {"symbol": "C", "ask": 0}]
    txt, keep = at.b_menu_text("## الأسعار\nx\n## قائمة العقود (symbol...)\nA|...\nB|...", menu)
    assert [m["symbol"] for m in keep] == ["A"] and "B|" not in txt and "1 عقداً" in txt
    t = lambda h, m: datetime(2026, 12, 7, h, m, tzinfo=at.NY)  # noqa: E731
    assert at.b_pace_ok(0.3, t(9, 50)) and not at.b_pace_ok(1.5, t(10, 30)) and at.b_pace_ok(2.5, t(15, 40))
    assert not at.b_pace_ok(2.9, t(15, 40))


def _resp(blocks, stop="tool_use"):
    return NS(content=blocks, stop_reason=stop,
              usage=NS(input_tokens=1000, output_tokens=200, cache_creation_input_tokens=5000, cache_read_input_tokens=0))


def test_ask_agent_tool_loop(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "USAGE", str(tmp_path / "ai_trader_b_usage.csv"))
    dec = {"market_read": "نطاق", "factors": [], "action": "انتظار", "sell_ids": [], "sell_reason": "", "confidence": 0.4,
           "buy": {"symbol": "", "qty": 0}, "wait_reason": "لا إشارة"}
    seen = []

    class C:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                seen.append(kw)
                if len(seen) == 1:
                    return _resp([NS(type="tool_use", name="contracts", id="t1", input={"under": "SPY", "side": "PUT"})])
                return _resp([NS(type="tool_use", name="decide", id="t2", input=dec)])
    ctx = {"now": datetime(2026, 12, 7, 10, 0, tzinfo=at.NY), "menu": [], "spot": {"SPY": 700}}
    d, trail = at.ask_agent("مدخلات", ctx["now"], "قواعد", ctx, client=C)
    assert d["action"] == "انتظار" and d["playbook_used"] == "" and trail and trail[0].startswith("contracts(")
    assert "tool_choice" not in seen[0] and seen[1]["messages"][-1]["content"][0]["type"] == "tool_result"
    assert "لا عقود SPY PUT" in seen[1]["messages"][-1]["content"][0]["content"]
    u = pd.read_csv(tmp_path / "ai_trader_b_usage.csv")
    assert list(u["kind"]) == ["agent0", "agent1"] and u["usd"].sum() > 0
    assert at.daily_cap() == at.B_DAILY_USD


def test_ask_agent_fallback_structured(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "USAGE", str(tmp_path / "ai_trader_b_usage.csv"))
    monkeypatch.setattr(at, "B_TOOL_TURNS", 2)
    seen = []

    class C:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                seen.append(kw)
                if "format" in (kw.get("output_config") or {}):
                    return _resp([NS(type="text", text='{"action": "شراء", "buy": {"symbol": "X", "qty": 1}}')], "end_turn")
                return _resp([NS(type="tool_use", name="news", id=f"n{len(seen)}", input={"scope": "week"})])
    now = datetime(2026, 12, 7, 10, 0, tzinfo=at.NY)
    d, trail = at.ask_agent("p", now, "s", {"now": now, "menu": []}, client=C)
    assert len(seen) == 3 and "tools" not in seen[2] and "ما جمعته بأدواتك" in seen[2]["messages"][0]["content"]
    assert seen[1]["messages"][2]["content"][-1]["type"] == "text" and "الأخيرة" in seen[1]["messages"][2]["content"][-1]["text"]
    assert d["action"] == "شراء" and d["lessons_used"] == [] and trail[-1] == "قرار-احتياطي"


def test_ask_agent_accepts_decide_without_tools(tmp_path, monkeypatch):   # H-BSELF: لا إلزام بقراءة أداة
    monkeypatch.setattr(at, "USAGE", str(tmp_path / "ai_trader_b_usage.csv"))
    seen = []

    class C:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                seen.append(len(kw["messages"]))
                if len(seen) == 2:
                    return _resp([NS(type="tool_use", name="chart", id="c", input={"tf": "5m"})])
                return _resp([NS(type="tool_use", name="decide", id=f"d{len(seen)}", input={"action": "انتظار"})])
    now = datetime(2026, 12, 7, 10, 0, tzinfo=at.NY)
    monkeypatch.setattr(bt, "run", lambda n, a, c: "شموع")
    d, trail = at.ask_agent("p", now, "s", {"now": now, "menu": []}, client=C)
    assert seen == [1] and trail == [] and d["action"] == "انتظار"


def test_lab_uses_reserve(tmp_path, monkeypatch):
    """المختبر يعمل حتى لو استهلك B وتيرة الجلسة كاملة (2.9$)؛ القرار العادي يتوقف."""
    monkeypatch.setattr(at, "USAGE", str(tmp_path / "ai_trader_b_usage.csv"))
    monkeypatch.setattr(at, "spent_today", lambda now: 2.9)
    calls = []

    class C:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                calls.append(1)
                return _resp([NS(type="tool_use", name="decide", id="d", input={"tested": [], "summary": "x"})])
    now = datetime(2026, 12, 7, 16, 5, tzinfo=at.NY)
    assert at.ask_agent("p", now, "s", {"now": now, "menu": []}, client=C) == (None, []) and not calls
    at.ask_agent("p", now, "s", {"now": now, "menu": []}, schema=at.LAB_SCHEMA, client=C)
    assert calls


def test_run_lab_report(monkeypatch):
    seen = {}

    def fake(prompt, now, system, ctx, schema=None, client=None):
        seen.update(p=prompt, s=system, schema=schema)
        return {"tested": ["ارتداد بعد 3 هبوط: 57 صفقة، 65%"], "summary": "فكرة واحدة صمدت."}, ["backtest(up)→BT-1", "playbook(write,ارتداد)"]
    monkeypatch.setattr(at, "ask_agent", fake)
    now = datetime(2026, 12, 7, 16, 5, tzinfo=at.NY)
    st = dict(at.new_state(), closed=[{"side": "PUT", "strike": 7300.0, "time": "2026-12-07T10:05", "exit_time": "2026-12-07T11:00",
                                         "pnl": -40.0, "why": "وقف"}])
    txt = at.run_lab(st, now, at.new_memory(), {"pb_path": None})
    assert "مختبر B" in txt and "65%" in txt and "سجّل في دفتره 1" in txt
    assert "PUT 7300" in seen["p"] and seen["schema"] is at.LAB_SCHEMA and "backtest" in seen["s"]


BUY = {"symbol": "SPY   261210C00720000", "qty": 2, "stop_price": 1.5, "target_price": 3.0}


def _client(inputs, sent):
    """عميل وهمي: كل رد استدعاء decide بالمدخل التالي."""
    it = iter(inputs)

    class C:
        class messages:
            @staticmethod
            def create(**k):
                sent.append(k)
                return _resp([NS(type="tool_use", name="decide", id=f"t{len(sent)}", input=next(it))])
    return C


def test_agent_buy_as_json_string_is_parsed(tmp_path, monkeypatch):   # 10/12: شراء B ضاع لأن buy وصل نصاً أو ناقصاً
    monkeypatch.setattr(at, "USAGE", str(tmp_path / "ai_trader_b_usage.csv"))
    now, sent = datetime(2026, 12, 10, 10, 36, tzinfo=at.NY), []
    d, _ = at.ask_agent("p", now, "s", {"now": now, "menu": []}, client=_client([{"action": "شراء", "buy": json.dumps(BUY)}], sent))
    assert d["buy"] == BUY and len(sent) == 1


def test_agent_incomplete_buy_is_asked_again(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "USAGE", str(tmp_path / "ai_trader_b_usage.csv"))
    now, sent = datetime(2026, 12, 10, 10, 36, tzinfo=at.NY), []
    d, trail = at.ask_agent("p", now, "s", {"now": now, "menu": []},
                            client=_client([{"action": "شراء"}, {"action": "شراء", "buy": BUY}], sent))
    assert d["buy"] == BUY and trail == ["شراء-ناقص"]
    res = sent[1]["messages"][2]["content"][0]
    assert res["is_error"] and res["tool_use_id"] == "t1" and "symbol" in res["content"]


def test_journal_survives_incomplete_buy(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "JOURNAL", str(tmp_path / "j" / "j.md"))
    now = datetime(2026, 12, 10, 10, 36, tzinfo=at.NY)
    at.journal(now, 717.0, at._agent_decision({"action": "شراء"}), "لم يُنفَّذ", "رُفض")
    assert "رُفض" in open(at.JOURNAL, encoding="utf-8").read()


def test_structured_schema_stays_small():   # المخطط الكامل يرفضه الخادم (400 grammar too large) فتوقف الصقر 8–10/12
    assert not {"wake", "plan", "requests"} & set(at.SCHEMA_B_CORE["properties"])
    assert set(at.SCHEMA_B_CORE["required"]) == set(at.SCHEMA_B_CORE["properties"])
    src = open(os.path.join(os.path.dirname(at.__file__), "falcon.py"), encoding="utf-8").read()
    assert "at.SCHEMA_B_CORE" in src and "at.SCHEMA_B," not in src


def test_screens_tool(monkeypatch):
    import screens as sc
    assert any(t["name"] == "screens" for t in bt.TOOLS)
    monkeypatch.setattr(sc, "panel", lambda now: "## لوحة الشاشات")
    assert bt.run("screens", {}, {"now": None}) == "## لوحة الشاشات"
    monkeypatch.setattr(sc, "panel", lambda now: "")
    assert "لا قراءة شاشات" in bt.run("screens", {}, {"now": None})
    assert "screens_guide_ar.md" in bt.library_files()


def _zigzag(days=40):
    """أيام صناعية: صعود قصير، ثم هبوط 1% (وقف)، ثم صعود حتى الإغلاق (ارتداد)."""
    out, pc = [], 100.0
    for i in range(days):
        path = np.concatenate([np.linspace(pc, pc * 1.003, 4)[1:], np.linspace(pc * 1.003, pc * 0.99, 13)[1:],
                               np.linspace(pc * 0.99, pc * 1.01, 70)[1:]])[:78]
        op = np.concatenate([[pc], path[:-1]])
        a = np.stack([op, np.maximum(op, path) + 0.005, np.minimum(op, path) - 0.005, path, np.full(78, 1000.0)], 1)
        out.append((f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", a, pc))
        pc = float(path[-1])
    return out


def test_prev_day_levels_features():
    h = _hist(days=30, drift=0.02)
    f = bt.features(h)
    pdh = h[0][1][:, 1].max()
    assert np.isnan(f["dist_pdh_pct"][0, 0])
    assert abs(f["dist_pdh_pct"][1, 0] - (h[1][1][0, 3] / pdh - 1) * 100) < 1e-9
    assert f["dist_pdl_pct"][1, 0] > 0 and "dist_pdl_pct" in bt.FEATURES
    assert (f["vol"] >= 0.08).all()


def test_backtest_contract_partial_and_reentry():
    h = _hist(days=60, drift=0.02)
    base = {"direction": "up", "conditions": [], "from": "10:00", "to": "10:00", "exit": "15:00"}
    txt, c = bt.backtest({**base, "measure": "contract", "contract": {"delta": 0.5, "dte": 0}}, h)
    assert c["idea"]["n"] == 60 and c["idea"]["avg"] > 0 and "سعر العقد" in txt and "نظري" in txt
    _, cp = bt.backtest({**base, "measure": "contract", "contract": {"delta": 0.5}, "target_pct": 50}, h)
    assert cp["idea"]["avg"] < 50                       # الهدف 50% من العقد يُنفَّذ بالعرض بعد الفرق
    _, pt = bt.backtest({**base, "target_pct": 0.3, "partial_pct": 50, "partial_at_pct": 0.1}, h)
    assert abs(pt["idea"]["avg"] - 0.2) < 1e-9         # نصف عند 0.1 ونصف عند 0.3
    z = _zigzag()
    zz = {"direction": "up", "conditions": [{"feature": "bar_pct", "op": ">", "value": -0.05}],
          "from": "09:35", "to": "14:00", "exit": "15:50", "stop_pct": 0.3}
    _, one = bt.backtest(zz, z)
    _, two = bt.backtest({**zz, "reentry": "after_stop"}, z)
    assert one["idea"]["n"] == len(z)
    assert two["idea"]["n"] > one["idea"]["n"] and two["idea"]["avg"] > one["idea"]["avg"]   # الدخول بعد الارتداد مسموح
