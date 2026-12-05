"""اختبارات وكيل ظل MGT (H-MGTAGENT). لا شبكة ولا طلبات Claude."""
from datetime import datetime

import pandas as pd

import mgt_agent as ag
import mgt_shadow as ms


def _bars(closes, start="2026-12-07 09:30"):
    idx = pd.date_range(start, periods=len(closes), freq="5min", tz=ms.NY)
    return pd.DataFrame({"o": closes, "h": [c + 1 for c in closes], "l": [c - 1 for c in closes], "c": closes}, index=idx)


def test_events_both_directions():
    s = datetime(2026, 12, 7, 9, 30, tzinfo=ms.NY)
    assert ag.events(_bars([7000.0]), s) == ["أول شمعة في الجلسة"]
    up = ag.events(_bars([7000.0, 7003.0, 7012.0]), s)
    assert "إغلاق 5د فوق قمة الجلسة" in up and any("عبور رقم 7010 صعوداً" == x for x in up)
    dn = ag.events(_bars([7000.0, 6998.0, 6990.0]), s, mml=[6992.19])
    assert "إغلاق 5د تحت قاع الجلسة" in dn and any(x.startswith("عبور خط Murrey 6992.19 هبوطاً") for x in dn)
    assert ag.events(_bars([7000.0, 7001.0, 7000.5]), s) == []


def test_candidates_both_sides_priced():
    ch = [{"side": "CALL", "strike": k, "ask": a, "bid": a - .1} for k, a in ((7010, 6.0), (7020, 4.1), (7030, 2.0), (7040, 1.0))]
    ch += [{"side": "PUT", "strike": k, "ask": a, "bid": a - .1} for k, a in ((6990, 5.5), (6980, 3.9), (6970, 1.9))]
    c = ag.candidates(ch, 7000.0)
    assert [r["strike"] for r in c["CALL"]] == [7020, 7030]
    assert [r["strike"] for r in c["PUT"]] == [6970, 6980]


def test_manage_rule100_and_hold():
    e = {"entry": 4.0, "tdate": "2026-12-07", "side": "PUT", "strike": 6980}
    t = lambda h, m: datetime(2026, 12, 7, h, m, tzinfo=ms.NY)  # noqa: E731
    assert ag.manage(e, 4.5, t(10, 0)) is None
    assert ag.manage(e, 5.0, t(10, 5)) == "ask_hold" and e["stop_px"] == 4.0
    ag.apply_hold(e, {"action": "hold", "stop": 4.6, "reason": "زخم"}, 5.0, "10:05")
    assert e["stop_px"] == 4.6 and ag.usd_rule100(e) == 100.0
    ag.manage(e, 4.5, t(10, 20))
    assert e["exit"] == 4.5 and e["exit_why"] == "وقف" and ag.usd_agent(e) == 50.0
    l = {"entry": 4.0, "tdate": "2026-12-07"}
    ag.manage(l, 3.0, t(10, 0))
    assert l["exit"] == 3.0 and ag.usd_rule100(l) == -100.0
    s = {"entry": 4.0, "tdate": "2026-12-07"}
    assert ag.manage(s, 5.1, t(11, 0)) == "ask_hold"
    ag.apply_hold(s, {"action": "sell", "stop": 0, "reason": ""}, 5.1, "11:00")
    assert s["exit"] == 5.1 and ag.usd_agent(s) == 110.0
    c = {"entry": 4.0, "tdate": "2026-12-07"}
    ag.manage(c, 3.5, t(15, 56))
    assert c["exit_why"] == "إغلاق 15:55"


def test_match_and_review(tmp_path, monkeypatch):
    recs = tmp_path / "recs.csv"
    recs.write_text("date_ny,source,kind,contract,entry,peak,close,time_riyadh,time_ny,note\n"
                    "2026-12-07,MGT,rec_report,SPXW 6980 PUT 0DTE,4.30,9,,,,صافي معلن +400$\n"
                    "2026-12-07,MGT,rec_report,SPXW 7030 CALL 0DTE,4.00,4.1,,,,صافي معلن −100$\n"
                    "2026-12-07,MGT,daily_report,+300$,,,,,,\n", encoding="utf-8")
    monkeypatch.setattr(ag, "RECS", str(recs))
    monkeypatch.setattr(ag, "MEMORY", str(tmp_path / "mem.json"))
    mine = [{"t": "2026-12-07T10:05", "side": "PUT", "strike": 6975.0, "entry": 4.0, "last_bid": 5.0, "t_win100": "10:30"}]
    m = ag.match("2026-12-07", mine)
    assert m["n_mgt"] == 2 and m["n_hit"] == 1 and "50%" in m["text"]
    assert ag.match("2026-12-08", mine)["n_mgt"] == 0
    seen = {}
    monkeypatch.setattr(ag, "ask", lambda p, now, schema, kind, system=None: seen.update(p=p) or
                        {"lessons": ["كسر القاع بعد زخم 30د نجح"], "drop": [], "summary": "يوم هابط"})
    ag.review("2026-12-07", mine, [], m["text"], datetime(2026, 12, 7, 16, 6, tzinfo=ms.NY))
    mem = ag.load_memory()
    assert mem["lessons"] == ["[2026-12-07] كسر القاع بعد زخم 30د نجح"] and "بحساب MGT: رابحة" in seen["p"]
    assert "كسر القاع" in ag.system_prompt()


def test_report_agent_section(tmp_path, monkeypatch):
    monkeypatch.setattr(ag, "RECS", str(tmp_path / "none.csv"))
    e = {"t": "2026-12-07T10:05", "sess": "rth", "tdate": "2026-12-07", "side": "PUT", "strike": 6980.0, "entry": 4.0,
         "S": 7000.0, "version": 3, "reason": "كسر قاع الجلسة", "last_bid": 5.2, "t_win100": "10:30", "peak": 5.2}
    txt = ms.report({"open": [], "closed": [e]}, "2026-12-07")
    assert "وكيل ظل MGT" in txt and "بحساب MGT: 1 رابحة · 0 خاسرة" in txt and "لا تقرير MGT" in txt
    half = dict(e, t_win100=None, exit=4.5, exit_t="15:55", exit_why="إغلاق 15:55")   # +50$ دون بلوغ +100$
    txt = ms.report({"open": [], "closed": [half]}, "2026-12-07")
    assert not ag.mgt_win(half) and "بحساب MGT: 0 رابحة · 1 خاسرة" in txt and "بحسابنا الحقيقي: +50$** · 1 رابحة" in txt
