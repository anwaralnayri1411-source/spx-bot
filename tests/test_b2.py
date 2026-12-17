"""H-B2 (16/12/2026): ورقة القراءة، تصحيح الفرضيات، ومراقبة المركز."""
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import read_sheet as rs  # noqa: E402
import ai_trader as at  # noqa: E402

NY = ZoneInfo("America/New_York")


def bars(rows, start="2026-12-16 12:00"):
    idx = pd.date_range(start, periods=len(rows), freq="5min", tz=NY)
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)


# صندوق 16/12: رفض عند 6944 مرتين، وقاع 6932 صمد
BOX = bars([(6930, 6942.6, 6928, 6942), (6942, 6943.8, 6931.7, 6932.7), (6932.6, 6940.3, 6932.6, 6939.1),
            (6939, 6939, 6929.7, 6931.3), (6931.2, 6937.2, 6931.2, 6932.8), (6932.6, 6935.7, 6928.4, 6928.5),
            (6928, 6936.3, 6927.2, 6931.6), (6931.5, 6939.1, 6929.1, 6938.7), (6938.7, 6947.1, 6934.5, 6947.1),
            (6947, 6953.9, 6946.5, 6948.2)])


def test_levels_find_repeated_rejection():
    lv = rs.levels(BOX.iloc[:5])
    # كما قرأها المستخدم: 6944 رفض شمعتين، 6940 شمعتين، وقاع 6931–6933 أربع شموع
    assert any(x["kind"] == "مقاومة" and abs(x["level"] - 6943.2) < 1 and x["touches"] == 2 for x in lv)
    assert any(x["kind"] == "مقاومة" and abs(x["level"] - 6939.6) < 1 and x["touches"] == 2 for x in lv)
    assert any(x["kind"] == "دعم" and abs(x["level"] - 6931.3) < 1 and x["touches"] == 4 for x in lv)


def test_control_labels():
    assert rs.control(6894.9, 6900.8, 6885.9, 6900.8).startswith("المشترون")
    assert "ذيل سفلي" in rs.control(6895, 6901, 6886, 6900.5)
    assert rs.control(6940, 6941, 6930, 6930.5).startswith("البائعون")


def test_box_and_sheet():
    b = rs.box(BOX.iloc[:6])
    assert b and b[0] == 6928.0 and b[1] == 6943.8
    assert rs.box(BOX) is None                      # الاختراق إلى 6953.9 يوسّع المدى
    now = datetime(2026, 12, 16, 12, 52, tzinfo=NY)
    txt = rs.sheet(BOX, now, prev=(6893.76, 6955, 6890), br={"SPY": 0.29, "RSP": 0.02})
    assert "ورقة القراءة" in txt and "فجوة الافتتاح" in txt and "شركات قليلة" in txt
    assert "توصية" in txt.splitlines()[0]


def test_sheet_without_bars():
    assert "لا شموع" in rs.sheet(None, datetime(2026, 12, 17, 9, 5, tzinfo=NY))


def test_grade_target_invalid_and_not_met():
    h = {"t": "2026-12-16T12:26", "side": "CALL", "kind": "close_above", "level": 6944, "target": 6950, "invalid": 6925}
    st, txt = rs.grade(h, BOX)
    assert st == "هدف" and "12:40" in txt
    h2 = dict(h, side="PUT", kind="close_below", level=6929, target=6910, invalid=6945)
    assert rs.grade(h2, BOX)[0] == "إلغاء"
    h3 = dict(h, level=6960, target=6970)
    assert rs.grade(h3, BOX)[0] == "لم يتحقق"


def test_log_grade_and_record(tmp_path):
    p = str(tmp_path / "reads.jsonl")
    now = datetime(2026, 12, 16, 12, 26, tzinfo=NY)
    n = rs.log_reads([{"side": "CALL", "kind": "close_above", "level": 6944, "target": 6950, "invalid": 6925, "note": "صندوق"},
                      {"side": "X", "level": 1}], now, path=p)
    assert n == 1
    open(p, "a", encoding="utf-8").write(json.dumps({"id": "u", "who": "user", "t": "2026-12-16T12:26"}, ensure_ascii=False) + "\n")
    s = rs.grade_day("2026-12-16", BOX, path=p)
    assert "هدف 1" in s
    rows = [json.loads(x) for x in open(p, encoding="utf-8")]
    assert rows[0]["grade"] == "هدف" and "grade" not in rows[1]          # قراءات المستخدم لا تُمس
    assert "الهدف أولاً 1 من 1" in rs.record_text("B", path=p)


def test_b2_switch_and_text_filter():
    assert not at.is_b2("2026-12-16") and at.is_b2("2026-12-17")
    t = "## تحليل البوت (SPX)\nx\n\n## نقاط الاتجاه (العامل)\ny\n\n## خلاصة البوت\nz\n\n## الأسعار الآن: 1"
    out = at.b2_text(t)
    assert "نقاط الاتجاه" not in out and "خلاصة البوت" not in out and "الأسعار الآن" in out
    for k in ("hypotheses", "wake", "watch", "buy", "action"):
        assert k in at.SCHEMA_B2["required"]
    assert "lessons_used" not in at.SCHEMA_B2["properties"]
    assert "lessons_used" not in at.RULES_B2


def test_pos_wake_near_target_then_giveback():
    st = {"positions": [{"symbol": "S", "side": "CALL", "strike": 6960, "entry": 4.8, "target": 9.6}]}
    assert at.pos_wake(st, {"S": {"bid": 6.0}}) == ""
    assert "اقترب من هدفه" in at.pos_wake(st, {"S": {"bid": 8.7}})
    assert at.pos_wake(st, {"S": {"bid": 8.8}}) == ""                    # مرة واحدة
    assert "أعاد نصف ربحه" in at.pos_wake(st, {"S": {"bid": 6.5}})
    assert st["positions"][0]["peak"] == 8.8


def test_b_wake_due_uses_b2_reason():
    now = datetime(2026, 12, 17, 11, 0, tzinfo=NY)
    st = {"wake_day": "2026-12-17", "b2_wake": "مركزك اقترب من هدفه"}
    due, why = at.b_wake_due(st, now, 6940, None, 10.0, None, [], "2026-12-17")
    assert due and "اقترب" in why and "b2_wake" not in st


def test_spx_real_bars_uses_yahoo_and_fills_tail():
    import datetime as dt
    from zoneinfo import ZoneInfo
    import pandas as pd
    import ai_trader as at
    ny = ZoneInfo("America/New_York")
    now = dt.datetime(2026, 12, 16, 13, 52, tzinfo=ny)
    idx = pd.date_range("2026-12-16 13:00", periods=8, freq="5min", tz=ny)          # ياهو حتى 13:35 (متأخر)
    ix = pd.DataFrame({"Open": 6930.0, "High": 6945.0, "Low": 6925.0, "Close": 6940.0, "Volume": 0}, index=idx)
    calls = {}

    def build(x, n):
        calls["n"] = n
        tail = pd.DataFrame({"Open": [6955.0, 6952.0, 6978.0], "High": [6957.0, 6978.8, 6993.8], "Low": [6951.7, 6951.6, 6975.9],
                             "Close": [6952.3, 6978.0, 6975.9], "Volume": 0.0},
                            index=pd.date_range("2026-12-16 13:40", periods=3, freq="5min", tz=ny))
        return pd.concat([x, tail]), {"status": "ok"}

    b = at.spx_real_bars(now, fetch=lambda: ix, build=build)
    assert calls["n"] == now
    assert float(b["Close"].iloc[0]) == 6940.0                                   # الماضي من SPX الحقيقي كما هو
    assert b.index[-1] == pd.Timestamp("2026-12-16 13:45", tz=ny)                # المكتملة فقط (13:50 جارية)
    assert float(b["High"].max()) == 6978.8
    assert at.spx_real_bars(now, fetch=lambda: ix, build=lambda x, n: (x, {"status": "no_spy"})).index[-1] == idx[-1]
    assert at.spx_real_bars(now, fetch=lambda: pd.DataFrame()) is None



def test_b2_wakes_at_open_and_after_first_bar():
    """17/12/2026 بطلب المستخدم: B2 يستيقظ مع الافتتاح وبعد اكتمال أول شمعة 5د مهما كان موعده، مرة واحدة لكل منهما."""
    d = "2026-12-17"
    t = lambda h, m, s=0: datetime(2026, 12, 17, h, m, s, tzinfo=NY)  # noqa: E731
    st = {"wake_day": d, "wake": {"minutes": 45, "set": f"{d}T09:01-05:00", "spx": 7054.0}}
    assert not at.b_wake_due(dict(st), t(9, 29), 7050, None, 10.0, None, [], d)[0]
    due, why = at.b_wake_due(dict(st), t(9, 30, 40), 7060, None, 10.0, None, [], d)
    assert due and "افتتح" in why
    st["wake"]["set"] = f"{d}T09:30-05:00"
    assert at.open_wake(st, t(9, 33), d) == ""                          # لا تكرار داخل أول 5 دقائق
    assert "أول شمعة" in at.open_wake(st, t(9, 35, 40), d)
    st["wake"]["set"] = f"{d}T09:35-05:00"
    assert at.open_wake(st, t(9, 40), d) == ""
    st2 = {"wake_day": d, "wake": {"set": f"{d}T09:01-05:00"}}            # إن فاته الافتتاح كله: إيقاظ واحد لا اثنان
    assert "أول شمعة" in at.open_wake(st2, t(9, 36), d)
    assert at.open_wake({"wake_day": "2026-12-16", "wake": {"set": "2026-12-16T15:00-05:00"}}, t(9, 30, 40), "2026-12-16") == ""   # قبل B2


def _bars17():
    import pandas as pd
    idx = pd.date_range("2026-12-17 09:40", periods=6, freq="5min", tz=NY)
    c = [7092.5, 7108.8, 7109.8, 7118.5, 7120.7, 7129.3]
    return pd.DataFrame({"Open": c, "High": [x + 3 for x in c], "Low": [x - 3 for x in c], "Close": c}, index=idx)


def test_hypothesis_commitment_17_12():
    """17/12/2026: CALL فوق 7101 تحقق بإغلاق 09:45 (7108.8) ولم يدخل B2 ورفع المستوى. الآن يوقَظ بتحققها ولا يُستبدل."""
    import read_sheet as rs
    now = datetime(2026, 12, 17, 9, 46, tzinfo=NY)
    hyps, note = rs.hyp_merge([], [{"side": "CALL", "kind": "close_above", "level": 7101, "target": 7150, "invalid": 7082, "note": ""},
                                   {"side": "PUT", "kind": "close_below", "level": 7080, "target": 7050, "invalid": 7100, "note": ""}], now)
    assert len(hyps) == 2 and "2" in note
    b = _bars17()
    msg = rs.hyp_update(hyps, b[b.index <= "2026-12-17 09:45-05:00"])
    assert "CALL" in msg and "09:45" in msg and "7,108.8" in msg and hyps[0]["status"] == "تحققت"
    assert hyps[1]["status"] == "ألغيت قبل الشرط"                       # PUT: لمس 7100 قبل الشرط
    assert rs.hyp_update(hyps, b) == ""                                   # لا إيقاظ مكرر
    later = datetime(2026, 12, 17, 9, 51, tzinfo=NY)
    hyps, note = rs.hyp_merge(hyps, [{"side": "CALL", "kind": "close_above", "level": 7113, "target": 7148, "invalid": 7092, "note": ""}], later)
    assert len(hyps) == 2 and "بقيت القائمة" in note                      # لا تحريك للمستوى
    txt = rs.hyp_text(hyps)
    assert "تحققت عند 09:45" in txt and "7,101.0" in txt
    b2 = b.copy(); b2.iloc[-1, b2.columns.get_loc("High")] = 7151
    rs.hyp_update(hyps, b2)
    assert hyps[0]["status"] == "هدف" and "وأنت خارجها" in rs.hyp_text(hyps)


def test_hyp_seed_takes_last_group(tmp_path):
    import json as js
    import read_sheet as rs
    p = tmp_path / "r.jsonl"
    rows = [{"side": "CALL", "kind": "close_above", "level": 7101, "target": 7150, "invalid": 7082, "note": "", "who": "B", "t": "2026-12-17T09:46-05:00"},
            {"side": "CALL", "kind": "close_above", "level": 7142, "target": 7165, "invalid": 7130, "note": "", "who": "B", "t": "2026-12-17T11:11-05:00"},
            {"side": "PUT", "kind": "close_below", "level": 7124, "target": 7100, "invalid": 7137, "note": "", "who": "B", "t": "2026-12-17T11:11-05:00"}]
    p.write_text("\n".join(js.dumps(r) for r in rows), encoding="utf-8")
    s = rs.hyp_seed("2026-12-17", path=str(p))
    assert [h["level"] for h in s] == [7142, 7124] and all(h["status"] == "تنتظر" for h in s)
