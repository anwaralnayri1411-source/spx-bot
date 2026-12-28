"""اختبارات المتداول الذكي الورقي (H-AITRADER). لا شبكة ولا Claude."""
import json
from datetime import datetime
import pandas as pd

import ai_trader as at

N = datetime(2026, 11, 5, 10, 0, tzinfo=at.NY)
MENU = [
    {"symbol": "SPY 261105C00768000", "side": "CALL", "strike": 768.0, "expiry": "2026-11-05", "bid": 1.50, "ask": 1.55, "delta": 0.45},
    {"symbol": "SPY 261106C00770000", "side": "CALL", "strike": 770.0, "expiry": "2026-11-06", "bid": 2.90, "ask": 3.00, "delta": 0.40},
    {"symbol": "SPY 261105P00765000", "side": "PUT", "strike": 765.0, "expiry": "2026-11-05", "bid": 1.20, "ask": 1.25, "delta": -0.40},
]


def _dec(action="شراء", sym="SPY 261106C00770000", qty=5, stop=1.8, target=4.5):
    return {"market_read": "صعود", "factors": [{"name": "VWAP", "reading": "فوق", "direction": "صعود", "weight": "قوي", "used": True},
                                                {"name": "الأخبار", "reading": "سلبية", "direction": "هبوط", "weight": "ضعيف", "used": False}],
            "action": action, "sell_ids": [], "sell_reason": "", "confidence": 0.6, "wait_reason": "",
            "buy": {"symbol": sym, "qty": qty, "why_contract": "دلتا 0.40 وسيولة", "how_chosen": "قارنت 3 سترايكات",
                    "rejected": [{"contract": "768C اليوم", "why_not": "تآكل سريع"}], "stop_price": stop, "target_price": target,
                    "invalidation": "إغلاق تحت VWAP"}}


def test_validate_buy_budget_and_cap():
    st = at.new_state()
    why, q = at.validate_buy(st, MENU, _dec()["buy"], N, {})
    assert why is None and q == 2                         # 30% من 2,000 = 600$ ← عقدان بـ300$
    assert at.validate_buy(st, MENU, dict(_dec()["buy"], symbol="X"), N, {})[0] == "العقد ليس في القائمة"
    padded = [dict(MENU[0], symbol="SPY   261130C00728000")] + MENU[1:]
    assert at.find_row(padded, "SPY 261130C00728000") is padded[0]          # مسافة واحدة بدل الحشو
    assert at.find_row(padded, "spy261130c00728000") is padded[0] and at.find_row(padded, "") is None
    late = N.replace(hour=15, minute=20)
    assert at.validate_buy(st, MENU, _dec()["buy"], late, {})[0] == "لا شراء بعد 15:15"


def test_sharia_no_opposite_and_max_open():
    st = at.new_state()
    at.open_position(st, MENU[2], 1, _dec(sym=MENU[2]["symbol"])["buy"], N)       # PUT مفتوح
    assert at.validate_buy(st, MENU, _dec()["buy"], N, {})[0] == "مركز معاكس مفتوح (الشرط الشرعي)"
    st = at.new_state()
    for _ in range(3):
        at.open_position(st, MENU[0], 1, _dec(sym=MENU[0]["symbol"])["buy"], N)
    assert at.validate_buy(st, MENU, _dec()["buy"], N, {})[0] == "بلغ حد 3 مراكز"


def test_open_close_and_pnl():
    st = at.new_state()
    p = at.open_position(st, MENU[1], 2, _dec()["buy"], N)
    assert abs(st["cash"] - (2000 - 600)) < 1e-9 and p["stop"] == 1.8 and p["target"] == 4.5
    rec = at.close_position(st, p, 4.0, N, "هدف")
    assert rec["pnl"] == 200.0 and abs(st["cash"] - 2200) < 1e-9 and not st["positions"]


def test_auto_exits_stop_target_and_close_today():
    st = at.new_state()
    a = at.open_position(st, MENU[1], 1, _dec()["buy"], N)                           # غداً: وقف 1.8
    b = at.open_position(st, MENU[0], 1, _dec(sym=MENU[0]["symbol"], stop=0.5, target=9)["buy"], N)   # اليوم
    marks = {a["symbol"]: {"bid": 1.7}, b["symbol"]: {"bid": 1.6}}
    out = at.auto_exits(st, marks, N)
    assert [o["symbol"] for o in out] == [a["symbol"]] and "الوقف" in out[0]["why"]
    out = at.auto_exits(st, marks, N.replace(hour=15, minute=50))
    assert out and out[0]["symbol"] == b["symbol"] and "15:50" in out[0]["why"]


def test_messages_are_short_and_journal_keeps_reasoning():
    st = at.new_state()
    d = _dec()
    d["buy"]["short_reason"] = "السوق يهبط تحت متوسط الجلسة."
    p = at.open_position(st, MENU[1], 2, d["buy"], N)
    m = at.buy_message(d, p, MENU[1], 767.2)
    assert "SPY 770 CALL" in m and "عقد الغد" in m and "600$" in m and "السوق يهبط" in m and "وقف 1.80" in m
    assert "بدائل" not in m and m.count("\n") == 3
    rec = at.close_position(st, p, 2.5, N, "بلغ الوقف")
    assert "-100$" in at.sell_message(rec, "بلغ الوقف")
    rep = at.day_report(dict(st, decisions_today=4), N.replace(hour=16, minute=5), ["09:45 SPY CALL 765"])
    assert "نهاية الجلسة" in rep and "توصيات البوت اليوم: 1" in rep and "صافي اليوم: -100$" in rep and "(0د)" in rep
    assert at.short("قصيرة، وواضحة") == "قصيرة، وواضحة" and at.short("أولى. " + "ثانية " * 50) == "أولى"
    assert len(at.short("كلمة " * 100)) <= 151


def test_main_flow_with_fakes(tmp_path, monkeypatch):
    for k, f in (("STATE", "s.json"), ("LOG", "log.csv"), ("JOURNAL", "j.md"), ("USAGE", "u.csv")):
        monkeypatch.setattr(at, k, str(tmp_path / f))
    monkeypatch.setattr(at, "gather", lambda n, max_ask=None: ("مدخلات", MENU, 767.2, []))
    monkeypatch.setattr(at, "ask_claude", lambda p, n, *a, **k: _dec())
    monkeypatch.setattr(at, "price_path", lambda n, s: "## مسار السعر اليوم")
    monkeypatch.setattr(at, "quotes", lambda syms, meta=None: [{"symbol": s, "bid": 2.95, "ask": 3.0} for s in syms])

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return N
    monkeypatch.setattr(at, "datetime", FakeDT)
    at.main(["--no-send"])
    st = at.load_state()
    assert len(st["positions"]) == 1 and st["positions"][0]["qty"] == 5 and st["decisions_today"] == 1   # بلا سقف: الكمية المطلوبة (H-AIFREE)
    j = (tmp_path / "j.md").read_text(encoding="utf-8")
    assert "لماذا" in j and "رفض 768C اليوم" in j and "نُفّذ" in j
    assert "اشترى" in (tmp_path / "log.csv").read_text(encoding="utf-8")


def test_spx_menu_row_and_cross_underlying_sharia():
    spx = {"symbol": "SPXW  261106P07600000", "under": "SPX", "side": "PUT", "strike": 7600.0, "expiry": "2026-11-06",
           "bid": 2.40, "ask": 2.50, "delta": -0.08}
    menu = MENU + [spx]
    st = at.new_state()
    why, q = at.validate_buy(st, menu, _dec(sym=spx["symbol"], qty=9)["buy"], N, {})
    assert why is None and q == 2                         # 600$ ÷ 250$ = عقدان
    p = at.open_position(st, spx, q, _dec(sym=spx["symbol"])["buy"], N)
    assert p["under"] == "SPX" and "SPX" in p["id"]
    assert at.validate_buy(st, menu, _dec()["buy"], N, {})[0] is None                                 # CALL على SPY مع PUT على SPX: جائز
    spx_call = dict(spx, symbol="SPXW  261106C07700000", side="CALL", strike=7700.0)
    assert at.validate_buy(st, menu + [spx_call], _dec(sym=spx_call["symbol"])["buy"], N, {})[0] == "مركز معاكس مفتوح (الشرط الشرعي)"
    m = at.buy_message(_dec(sym=spx["symbol"]), p, spx, {"SPY": 767.2, "SPX": 7690.5})
    assert "SPX 7600 PUT" in m and "عقد الغد" in m
    assert "SPX 7600" in at.sell_message(at.close_position(st, p, 3.0, N, "هدف"), "هدف")
    assert at.spot_num({"SPY": 767.2, "SPX": 7690.5}) == 767.2 and at.spot_text(767.2) == "SPY 767.20"



def _rv(new=(), confirmed=(), contradicted=()):
    return {"summary": "جلسة", "new": list(new), "confirmed": list(confirmed), "contradicted": list(contradicted)}


L1 = {"condition": "السعر قرب جدار البيع بعد هبوط كبير", "action": "لا تدخل PUT جديداً", "evidence": "خسارتان"}


def test_memory_lifecycle():
    m = at.new_memory()
    assert [x["id"] for x in at.apply_review(m, _rv([L1]), "2026-11-05")] == ["L1"]
    assert at.apply_review(m, _rv([L1]), "2026-11-05") == [] and len(m["lessons"]) == 1     # مرة واحدة لليوم
    assert at.lesson_status(m["lessons"][0]) == "فرضية" and "[L1] (فرضية؛ أيدته 0 أيام تداول، ضده 0، فوّت فرصاً 0 أيام) إذا السعر" in at.memory_text(m)
    for d in ("2026-11-06", "2026-11-09", "2026-11-10"):
        at.apply_review(m, _rv(confirmed=["L1", "L9"]), d)
    assert at.lesson_status(m["lessons"][0]) == "قاعدة"
    at.mark_used(m, ["L1"])
    assert m["lessons"][0]["used"] == 1
    bad = {"condition": "هبوط", "action": "اشتر PUT", "evidence": ""}
    assert at.apply_review(m, _rv([bad]), "2026-11-11") == []                                # شرط غير قابل للفحص
    m = at.new_memory()
    at.apply_review(m, _rv([L1]), "2026-11-05")
    at.apply_review(m, _rv(contradicted=["L1"]), "2026-11-06")
    assert m["lessons"]
    at.apply_review(m, _rv(contradicted=["L1"]), "2026-11-09")
    assert not m["lessons"]                                                                  # تناقض يومين دون تأكيد


def test_memory_cap_keeps_rules():
    m = at.new_memory()
    at.apply_review(m, _rv([L1]), "2026-10-01")
    for i, d in enumerate(("2026-10-02", "2026-10-03", "2026-10-04")):
        at.apply_review(m, _rv(confirmed=["L1"]), d)
    for i in range(10):
        at.apply_review(m, _rv([dict(L1, condition=f"شرط سوقي رقم {i}")] * 3), f"2026-10-{10 + i}")
    assert len(m["lessons"]) == at.MAX_LESSONS and m["lessons"][0]["id"] == "L1"


def test_learner_runs_beside_a_with_shared_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "B_PAUSE_TO", "")            # منطق B نفسه (بعد انتهاء H-BPAUSE)
    for k, f in (("STATE", "ai_trader_state.json"), ("LOG", "ai_trader_log.csv"), ("JOURNAL", "ai_trader_journal.md"),
                 ("USAGE", "ai_trader_usage.csv"), ("MEMORY", "ai_trader_b_memory.json")):
        monkeypatch.setattr(at, k, str(tmp_path / f))
    calls, prompts, sent = [], [], []
    monkeypatch.setattr(at, "gather", lambda n, max_ask=None: calls.append(1) or ("مدخلات", MENU, 767.2, []))
    monkeypatch.setattr(at, "quotes", lambda syms, meta=None: [{"symbol": s, "bid": 2.95, "ask": 3.0} for s in syms])
    monkeypatch.setattr(at, "send", lambda text, no_send: sent.append((text, no_send)))

    def fake(prompt, now, schema=None, system=None, model=None, kind="decide"):
        prompts.append((prompt, schema))
        return dict(_dec(), lessons_used=["L1"]) if schema is at.SCHEMA_B else _dec()
    monkeypatch.setattr(at, "ask_claude", fake)
    monkeypatch.setattr(at, "ask_agent", lambda prompt, now, system, ctx, schema=None, client=None:   # H-BTOOLS: B وكيل بأدوات
                        (dict(fake(prompt, now, at.SCHEMA_B), playbook_used="ارتداد"), ["chart(5m)"]))
    m = at.new_memory()
    at.apply_review(m, _rv([L1]), "2026-11-04")
    at.save_memory(m)
    json.dump(dict(at.new_state(), cash=3195.0), open(at.STATE, "w", encoding="utf-8"))

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return N
    monkeypatch.setattr(at, "datetime", FakeDT)
    at.main([])
    assert len(calls) == 1 and len(prompts) == 2                     # جمع واحد وقراران
    assert "دروسك" not in prompts[0][0] and "[L1]" in prompts[1][0]
    b = json.load(open(tmp_path / "ai_trader_b_state.json", encoding="utf-8"))
    assert b["start_cash"] == 3195.0 and len(b["positions"]) == 1
    assert at.load_memory()["lessons"][0]["used"] == 1
    assert [q for _, q in sent] == [False, True]                     # A يرسل الشراء، والمتعلّم صامت
    assert "دروس: L1" in (tmp_path / "ai_trader_b_log.csv").read_text(encoding="utf-8")
    blog = (tmp_path / "ai_trader_b_log.csv").read_text(encoding="utf-8")
    assert "أدوات: chart(5m)" in blog and "دفتر: ارتداد" in blog and b["positions"][0]["playbook"] == "ارتداد"
    assert at.STATE.endswith("ai_trader_state.json")


def test_learner_report_and_review_once(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "MEMORY", str(tmp_path / "m.json"))
    monkeypatch.setattr(at, "after_exit", lambda cl: {})
    n = []
    monkeypatch.setattr(at, "ask_claude", lambda *a, **k: n.append(a) or _rv([L1]))
    st = at.new_state()
    at.close_position(st, at.open_position(st, MENU[1], 1, _dec()["buy"], N), 4.0, N, "هدف")
    t = N.replace(hour=16, minute=6)
    mem = at.load_memory()
    summary, added = at.run_review(st, t, str(tmp_path / "none.csv"), mem)
    assert summary == "جلسة" and added and n[0][2] is at.REVIEW_SCHEMA and "الصفقات المغلقة" in n[0][0]
    assert at.run_review(st, t, str(tmp_path / "none.csv"), at.load_memory()) == ("", []) and len(n) == 1
    txt = at.learner_report(st, t, [], summary, added, mem)
    assert "🧠 **المتعلّم" in txt and "دروس جديدة" in txt and "الذاكرة: 1 درساً" in txt



def test_after_exit_recorded_and_shown(monkeypatch):
    calls = []
    monkeypatch.setattr(at, "after_stats", lambda cl: calls.append(1) or {c["id"]: {"hi": 9.5, "lo": 1.0, "last": 4.0} for c in cl})
    st = at.new_state()
    at.close_position(st, at.open_position(st, MENU[1], 1, _dec()["buy"], N), 4.0, N, "هدف")
    at.record_after(st, "2026-11-05")
    at.record_after(st, "2026-11-05")
    c = st["closed"][0]
    assert c["after_hi"] == 9.5 and c["after_last"] == 4.0 and len(calls) == 1
    assert "ثم بلغ 9.50" in at.day_report(st, N.replace(hour=16, minute=5), [])
    assert "أعلى 9.50" in at.after_exit([c])[c["id"]]


def test_free_mode_no_caps():
    st = at.new_state()
    why, q = at.validate_buy(st, MENU, dict(_dec()["buy"], qty=50), N, {}, at.FREE_POS_PCT, at.FREE_OPEN)
    assert why is None and q == 6                         # كل النقد 2,000$ ← 6 عقود بـ300$
    for _ in range(5):
        at.open_position(st, MENU[0], 1, _dec(sym=MENU[0]["symbol"])["buy"], N)
    assert at.validate_buy(st, MENU, _dec()["buy"], N, {}, at.FREE_POS_PCT, at.FREE_OPEN)[0] is None
    assert at.validate_buy(at.new_state(), MENU, _dec()["buy"], N, {})[1] == 2   # الصقر يبقى 30%


def test_path_summary_and_record():
    import pandas as pd
    idx = pd.date_range("2026-12-02 09:30", periods=6, freq="5min", tz=at.NY)
    b = pd.DataFrame({"Open": [100, 101, 102, 103, 104, 103], "High": [101, 102, 103, 105, 104, 103.5],
                      "Low": [99.5, 100.5, 101.5, 102.5, 102.8, 102.0], "Close": [101, 102, 103, 104, 103, 102.5]}, index=idx)
    t = at.path_summary(b, 10.0)
    assert "أعلى 1,050.00 (09:45)" in t and "أدنى 995.00 (09:30)" in t and "آخر 20د +5.0" in t and t.count("|") > 20
    assert "لا شموع" in at.path_summary(b.iloc[:0])
    st = at.new_state()
    p = at.open_position(st, MENU[0], 1, _dec(sym=MENU[0]["symbol"])["buy"], N)
    at.close_position(st, p, 1.0, N.replace(hour=11), "وقف")
    r = at.own_record(st, N)
    assert "-55$" in r and "مجموع آخر 5 جلسات" in r


def test_blearn_wait_days_do_not_confirm_and_missed_counts_against():
    m = at.new_memory()
    at.apply_review(m, _rv([L1]), "2026-11-05")
    at.apply_review(m, _rv(confirmed=["L1"]), "2026-11-06", traded=False, missed={"L1": 0.3})
    x = m["lessons"][0]
    assert x["seen"] == [] and x.get("missed", []) == []                    # انتظار بلا فرصة فائتة: لا تأييد ولا ضد
    at.apply_review(m, _rv(confirmed=["L1"]), "2026-11-09", traded=False, missed={"L1": 0.8})
    assert m["lessons"][0]["missed"] == ["2026-11-09"]
    at.apply_review(m, _rv(), "2026-11-10", traded=False, missed={"L1": 0.6})
    assert not m["lessons"]                                                  # فرصتان فائتتان دون تأييد ← يُحذف


def test_blearn_missed_moves_and_waits_from_log():
    import numpy as np
    import pandas as pd
    idx = pd.date_range("2026-12-03 09:30", periods=30, freq="5min", tz="America/New_York")
    c = np.r_[np.full(10, 700.0), np.linspace(700, 706, 20)]
    b = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c}, index=idx)
    log = pd.DataFrame({"time": ["2026-12-03T10:20-05:00", "2026-12-03T10:25-05:00", "2026-12-02T10:00-05:00"],
                        "action": ["انتظار", "شراء", "انتظار"], "note": ["x | دروس: L2, L4", "دروس: L2", "دروس: L9"]})
    w = at.waits_from_log(log, "2026-12-03")
    assert w == [("2026-12-03T10:20-05:00", ["L2", "L4"])]
    mv = at.missed_moves(b, w)
    assert mv["L2"] > 0.5 and mv["L2"] == mv["L4"]
    assert "فرصة فائتة" in at.wait_cost_text(mv)


def test_date_context_names_day_next_session_and_released_event():
    t = datetime(2026, 12, 4, 10, 11, tzinfo=at.NY)
    s = at.date_context(t)
    assert "الجمعة 2026-12-04" in s and "الاثنين 2026-12-07" in s
    assert "تقرير الوظائف NFP" in s and "صدر بالفعل" in s
    assert "قرار الفيدرالي (FOMC) الأربعاء 2026-12-09" in s
    assert "لم يصدر بعد" in at.date_context(t.replace(hour=8, minute=0))


def _bars(rows):
    idx = pd.DatetimeIndex([datetime(2026, 12, 4, h, m, tzinfo=at.NY) for h, m, *_ in rows])
    return pd.DataFrame([dict(Open=o, High=hi, Low=lo, Close=c) for _, _, o, hi, lo, c in rows], index=idx)


def test_trigger_check_hit_wait_void():
    trig = dict(side="PUT", low=7342, high=7350, stop=7362, until="14:30", note="رفض", set="2026-12-04T09:51-05:00")
    bars = _bars([(9, 50, 734.5, 735.2, 734.1, 734.6),      # شمعة وضع الشرط: تُحسب ولم تلمس
                  (9, 55, 733.0, 733.4, 732.5, 733.1),      # 733.4×10.017 ≈ 7346.6 داخل المنطقة
                  (10, 0, 732.5, 732.6, 731.5, 731.9)])
    now = datetime(2026, 12, 4, 10, 1, tzinfo=at.NY)
    assert at.trigger_check(trig, bars, 7332.0, 10.017, now) == ("hit", "09:55")
    assert at.trigger_check(trig, bars.iloc[[0, 2]], 7332.0, 10.017, now) == ("wait", None)
    assert at.trigger_check(trig, bars, 7365.0, 10.017, now)[0] == "void"                  # كُسر الوقف
    assert at.trigger_check(dict(trig, until="09:59"), bars, 7332.0, 10.017, now)[0] == "void"
    assert at.trigger_check(dict(trig, side=""), bars, 7332.0, 10.017, now)[0] == "void"
    assert at.trigger_check(trig, None, 7345.0, 10.017, now) == ("hit", "10:01")             # السعر الآن داخلها


def test_commit_update_saves_logs_and_clears():
    now = datetime(2026, 12, 4, 9, 51, tzinfo=at.NY)
    st = {}
    d = dict(action="انتظار", trigger=dict(side="PUT", low=7342.0, high=7350.0, stop=7362.0, until="14:30", note="رفض"))
    note = at.commit_update(st, d, False, now, None, None, None, "")
    assert st["trigger"]["set"] == "2026-12-04T09:51-05:00" and "شرط: PUT 7342–7350" in note
    trig = st["trigger"]
    note = at.commit_update(st, dict(action="انتظار", trigger=dict(d["trigger"], side="")), False, now, trig, "hit", "09:55", "")
    assert "شرط ملتزم تحقق 09:55 ← لم يُنفّذ" in note and "trigger" not in st
    st["trigger"] = trig
    note = at.commit_update(st, dict(action="شراء"), True, now, trig, "hit", "09:55", "")
    assert "← نُفّذ" in note and "trigger" not in st
    assert "⚡" in at.trigger_text(trig, "hit", "09:55") and "القائم" in at.trigger_text(trig, "wait", None)


def test_commit_same_trigger_keeps_set_time():
    st = {}
    tr = dict(side="CALL", low=7298.0, high=7304.0, stop=7292.0, until="13:30", note="ارتداد")
    t1 = datetime(2026, 12, 4, 10, 31, tzinfo=at.NY)
    at.commit_update(st, dict(action="انتظار", trigger=tr), False, t1, None, None, None, "")
    old = st["trigger"]
    note = at.commit_update(st, dict(action="انتظار", trigger=dict(tr, note="نفسه")), False, t1.replace(minute=51), old, "wait", None, "")
    assert st["trigger"]["set"] == "2026-12-04T10:31-05:00" and "غيّر" not in note
    note = at.commit_update(st, dict(action="انتظار", trigger=dict(tr, low=7310.0, high=7315.0)), False, t1.replace(minute=56),
                            st["trigger"], "wait", None, "")
    assert st["trigger"]["set"] == "2026-12-04T10:56-05:00" and "غيّر الشرط" in note


def test_aown_limits_saved_enforced_and_shown():
    now = datetime(2026, 12, 4, 11, 45, tzinfo=at.NY)
    day = "2026-12-04"
    st = at.new_state()
    assert at.own_block(st, day) is None and "لم تضع قيوداً" in at.own_text(st, day)
    lim = dict(rules=["لا أدخل وسط النطاق"], max_loss_day=200.0, max_trades_day=2, change_reason="أول قيود")
    assert "قيوده" in at.own_update(st, dict(own_limits=lim), now)
    assert at.own_update(st, dict(own_limits=dict(lim, change_reason="نفسه")), now) == ""     # بلا تغيير
    assert len(st["own_hist"]) == 1 and "لا أدخل وسط النطاق" in at.own_text(st, day)
    st["closed"] = [dict(time=f"{day}T10:00", exit_time=f"{day}T10:20", pnl=-150.0)]
    assert at.own_block(st, day) is None
    st["closed"].append(dict(time=f"{day}T10:30", exit_time=f"{day}T10:50", pnl=-60.0))
    assert "حدك 200" in at.own_block(st, day)                                                  # خسارة 210 ≥ 200
    st["own_limits"]["max_loss_day"] = 0
    assert "صفقات اليوم 2" in at.own_block(st, day)
    st["own_limits"]["max_trades_day"] = 0
    assert at.own_block(st, day) is None
    assert "own_limits" in at.SCHEMA_A["required"] and "own_limits" not in at.SCHEMA_B["required"]
    assert at.FEAR_LINE in at.RULES_FREE and at.FEAR_LINE not in at.RULES_FREE_A


def test_commit2_stale_and_break():
    now = datetime(2026, 12, 4, 11, 50, tzinfo=at.NY)
    trig = dict(side="CALL", kind="zone", low=7298, high=7304, stop=7292, until="13:30", note="", set="2026-12-04T10:56-05:00")
    assert at.trigger_check(trig, None, 7318.0, 10.0, now) == ("wait", None)
    assert at.trigger_check(trig, None, 7320.0, 10.0, now) == ("stale", None)                 # +16 فوق المنطقة
    assert "أُلغي" in at.trigger_text(trig, "stale", None)
    put = dict(trig, side="PUT", low=7340, high=7345, stop=7360)
    assert at.trigger_check(put, None, 7324.0, 10.0, now) == ("stale", None)
    brk = dict(side="CALL", kind="break", low=7300, high=7330, stop=7318, until="14:30", note="", set="2026-12-04T11:30-05:00")
    bars = _bars([(11, 30, 732.0, 732.8, 731.9, 732.6),       # 7326 تحت المستوى
                  (11, 35, 732.6, 733.4, 732.5, 733.2),       # إغلاق 7332 ≥ 7330
                  (11, 40, 733.2, 733.9, 733.0, 733.5)])
    assert at.trigger_check(brk, bars, 7335.0, 10.0, now) == ("hit", "11:40")
    assert at.trigger_check(brk, bars.iloc[:1], 7360.0, 10.0, now) == ("wait", None)           # الكسر لا يبطل بالابتعاد
    assert "إغلاق 5د فوق" in at.trigger_text(brk, "wait", None)
    assert "kind" in at.SCHEMA_B["properties"]["trigger"]["required"]


# ---------- H-TRUETRADER (5/12/2026) ----------
def test_truetrader_schema_rules_and_brief():
    assert "scenarios" in at.SCHEMA_B["required"] and "scenarios" not in at.SCHEMA_A["required"]
    assert at.FEAR_LINE not in at.RULES_FREE_B and "بلا تأكيد ثانٍ" not in at.RULES_B
    assert "مطر" in at.B_KNOWLEDGE and "الجهتين" in at.RULES_TRUE
    note = at.scenario_note({"scenarios": {"day_type": "نطاق", "likely": "CALL من 7300", "alt": "PUT تحت 7288", "cancel": "إغلاق تحت 7288"}})
    assert note.startswith("يوم: نطاق") and "بديل: PUT" in note and at.scenario_note({}) == ""


def test_truetrader_hit_text_not_obligation():
    trig = {"side": "PUT", "kind": "break", "low": 7288.0, "high": 7288.0, "stop": 7315.0, "until": "15:15", "note": "", "set": "2026-12-04T14:56-05:00"}
    t = at.trigger_text(trig, "hit", "15:05")
    assert "⚡ شرطك تحقق" in t and "بلا تأكيد" not in t and "اقرأ رد فعل السعر" in t


def test_stop_uses_mid_not_collapsed_bid():
    st = at.new_state()
    p = at.open_position(st, MENU[1], 1, _dec(stop=9.0, target=15.5)["buy"], N)
    assert not at.auto_exits(st, {p["symbol"]: {"bid": 6.3, "ask": 12.5}}, N)          # منتصف 9.4 فوق الوقف
    out = at.auto_exits(st, {p["symbol"]: {"bid": 8.0, "ask": 9.6}}, N)                  # منتصف 8.8
    assert out and "الوقف" in out[0]["why"] and out[0]["exit"] == 8.0


def test_day_swings_and_opps_text():
    idx = pd.date_range("2026-12-04 09:30", periods=8, freq="5min", tz="America/New_York")
    c = [730.0, 728.0, 726.0, 727.0, 729.0, 731.0, 730.5, 728.5]
    b = pd.DataFrame({"Open": c, "High": [x + 0.2 for x in c], "Low": [x - 0.2 for x in c], "Close": c}, index=idx)
    s = at.day_swings(b)
    assert [round(x[4], 1) for x in s][:2] == [-0.6, 0.7] and s[0][1] == idx[2]
    txt = at.opps_text(s, [{"time": "2026-12-04T09:40-05:00", "exit_time": "2026-12-04T10:00-05:00", "side": "CALL", "id": "c1", "pnl": 120}], "2026-12-04")
    assert "PUT" in txt and "فرصة فائتة" in txt and "كنت فيها: c1 +120$" in txt
    assert at.day_swings(None) == [] and "لا حركة" in at.opps_text([], [], "2026-12-04")


def test_review_rules_and_prompt_carry_opportunities(tmp_path):
    assert "ممنوع الدرس المانع" in at.REVIEW_RULES and "فرص اليوم" in at.REVIEW_RULES
    st = at.new_state()
    txt = at.review_prompt(st, "2026-12-04", at.new_memory(), str(tmp_path / "none.csv"), {}, None, "## فرص اليوم\n- x")
    assert "## فرص اليوم" in txt


def test_b_prompt_has_no_leftover_limits():
    import ai_trader as at
    for t in ("15:15", "30%", "الانتظار قرار مشروع", "≤ 3 مراكز"):
        assert t not in at.RULES_B and t not in at.RULES_FREE_B
    assert "15:15" in at.RULES          # A بلا تغيير


def _wbars(closes, start="2026-12-09 09:30"):
    import pandas as pd
    idx = pd.date_range(start, periods=len(closes), freq="5min", tz="America/New_York")
    return pd.DataFrame({"High": [c + 0.2 for c in closes], "Low": [c - 0.2 for c in closes], "Close": closes}, index=idx)


def test_market_watch_wakes_on_10pt_move_and_new_high():
    import ai_trader as at
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    bars = _wbars([720, 721, 722, 723, 724, 725])              # حتى 09:55 (مكتملة 10:00)
    set_t = datetime(2026, 12, 9, 9, 51, tzinfo=ny)
    now = datetime(2026, 12, 9, 10, 1, tzinfo=ny)
    due, why = at.market_watch(now, set_t, 736.0, bars, 1.0)
    assert due and "تحرك" in why
    due, why = at.market_watch(now, set_t, 725.3, bars, 1.0)    # حركة صغيرة لكن قمة جديدة بعد القرار
    assert due and "قمة جديدة" in why


def test_market_watch_quiet_and_min_gap():
    import ai_trader as at
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    bars = _wbars([720, 724, 721, 723, 722, 722.5])
    set_t = datetime(2026, 12, 9, 9, 51, tzinfo=ny)
    assert at.market_watch(datetime(2026, 12, 9, 10, 1, tzinfo=ny), set_t, 722.4, bars, 1.0) == (False, "")
    assert at.market_watch(datetime(2026, 12, 9, 9, 55, tzinfo=ny), set_t, 760.0, bars, 1.0) == (False, "")   # أقل من 10د
