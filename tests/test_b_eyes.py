"""H-BEYES: عيون B المجانية (بلا شبكة)."""
import os
import sys
from datetime import datetime, timedelta

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import b_eyes as be  # noqa: E402
import options_bot as ob  # noqa: E402

N = datetime(2026, 12, 14, 10, 30, tzinfo=ob.NY)
SN = {"SPY": {"px": 700.0, "prev": 705.0, "open": 702.0, "hi": 703.0, "lo": 699.0},
      "NVDA": {"px": 176.0, "prev": 180.0, "open": 179.0, "hi": 180.5, "lo": 175.5}}


def news(tmp_path, rows):
    p = tmp_path / "n.csv"
    pd.DataFrame(rows, columns=["time_utc", "ticker", "title", "new", "importance"]).to_csv(p, index=False)
    return str(p)


def test_arm_disables_already_hit_and_cleans():
    w, notes = be.arm([{"sym": "$nvda", "op": "below", "level": 178, "note": ""},          # متحقق الآن: لا يُفعَّل
                       {"sym": "NVDA", "op": "below", "level": 174, "note": "كسر القاع"},
                       {"sym": "spx", "op": "above", "level": 7010, "note": ""},
                       {"sym": "", "op": "news", "level": 0, "note": ""},
                       {"sym": "X", "op": "bogus", "level": 1, "note": ""}], N, 10.0, snaps=SN)
    assert [(a["sym"], a["op"], a["on"]) for a in w] == [("NVDA", "below", False), ("NVDA", "below", True),
                                                         ("SPX", "above", True), ("MARKET", "news", True)]
    assert w[1]["ref"] == 176.0 and w[2]["ref"] == 7000.0
    assert len(notes) == 1 and "متحقق لحظة وضعه" in notes[0]


def test_check_price_change_and_consume():
    w, _ = be.arm([{"sym": "NVDA", "op": "chg_below", "level": -3, "note": ""},
                   {"sym": "SPX", "op": "below", "level": 6990, "note": "دعم"}], N, 10.0, snaps=SN)
    assert be.check(w, N, 10.0, snaps=SN) == []
    sn2 = {"SPY": dict(SN["SPY"], px=698.5), "NVDA": dict(SN["NVDA"], px=173.0)}
    hits = be.check(w, N, 10.0, snaps=sn2, consume=True)
    assert len(hits) == 2 and "NVDA تغير اليوم ≤ -3%" in hits[0] and "دعم" in hits[1]
    assert not any(a["on"] for a in w) and be.check(w, N, 10.0, snaps=sn2) == []


def test_news_alert(tmp_path):
    p = news(tmp_path, [[(N - timedelta(hours=2)).isoformat(), "AAPL", "old", "1", "high"],
                        [(N + timedelta(minutes=1)).isoformat(), "AAPL", "Apple cuts guidance", "1", "high"],
                        [(N + timedelta(minutes=2)).isoformat(), "MSFT", "low news", "1", "low"]])
    w, _ = be.arm([{"sym": "AAPL", "op": "news", "level": 0, "note": ""}], N, 10.0, snaps=SN)
    hits = be.check(w, N + timedelta(minutes=3), 10.0, snaps=SN, news_path=p, consume=True)
    assert len(hits) == 1 and "Apple cuts guidance" in hits[0]
    assert be.check(w, N + timedelta(minutes=4), 10.0, snaps=SN, news_path=p) == []      # لا يتكرر نفس الخبر


def test_indicator_alerts():
    idx = pd.date_range("2026-12-14 09:30", periods=30, freq="5min", tz=ob.NY)
    b = pd.DataFrame({"Open": 700.0, "High": 701.0, "Low": 699.0, "Close": [700 + i * 0.5 for i in range(30)], "Volume": 1}, index=idx)
    w, _ = be.arm([{"sym": "", "op": "rsi_below", "level": 5, "note": ""}, {"sym": "", "op": "vwap_below", "level": 0, "note": ""}],
                  N, 10.0, snaps=SN, bars=b)
    assert [a["sym"] for a in w] == ["SPX", "SPX"] and all(a["on"] for a in w)
    b2 = b.copy()
    b2.loc[b2.index[-1], "Close"] = 690.0
    hits = be.check(w, N, 10.0, snaps=SN, bars=b2)
    assert len(hits) == 1 and "تحت VWAP" in hits[0]


def test_since_and_quote(tmp_path, monkeypatch):
    w, _ = be.arm([{"sym": "NVDA", "op": "below", "level": 170, "note": ""}], N, 10.0, snaps=SN)
    t = be.since_text(w, N.isoformat(), N, 10.0, spx_then=7010.0, snaps={**SN, "NVDA": dict(SN["NVDA"], px=172.0)},
                      news_path=news(tmp_path, []))
    assert "SPX الآن 7,000.0 (-10.0 نقطة)" in t and "NVDA 172.00 (-2.27% منذ قرارك)" in t and "لا أخبار" in t
    assert "NVDA 7.5" in be.quote_text([], N)
    monkeypatch.setattr(be, "snapshots", lambda s: SN)
    monkeypatch.setattr(be, "NEWS_LOG", news(tmp_path, []))
    q = be.quote_text(["nvda", "ZZZ"], N)
    assert "NVDA | 176.00 | -2.22 |" in q and "ZZZ | لا سعر" in q


def test_wake_due_uses_eyes(monkeypatch):
    import ai_trader as at
    st = {"wake_day": "2026-12-14", "wake": {"set": N.isoformat(), "minutes": 60},
          "watch": [{"sym": "NVDA", "op": "below", "level": 174, "on": True, "set": N.isoformat()}]}
    monkeypatch.setattr(be, "snapshots", lambda s: {**SN, "NVDA": dict(SN["NVDA"], px=173.5)})
    due, why = at.b_wake_due(st, N + timedelta(minutes=3), 7000.0, None, 10.0, None, [], "2026-12-14")
    assert due and "تحقق من عيونك: NVDA تحت 174" in why and st["watch"][0]["on"] is False
    due, why = at.b_wake_due(st, N + timedelta(minutes=4), 7000.0, None, 10.0, None, [], "2026-12-14")
    assert not due


def test_eyes_run_quiet_without_alerts(tmp_path, monkeypatch, capsys):
    import ai_trader as at
    import json
    p = tmp_path / "ai_trader_state.json"
    json.dump({"wake_day": "2026-12-14", "watch": []}, open(tmp_path / "ai_trader_b_state.json", "w"))
    monkeypatch.setattr(at, "STATE", str(p))
    called = []
    monkeypatch.setattr(at, "run_book", lambda *a, **k: called.append(1))
    at.b_eyes_run(N, True, True)
    assert not called and "لا تنبيهات" in capsys.readouterr().out
