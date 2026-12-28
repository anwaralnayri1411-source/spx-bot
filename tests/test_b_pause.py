"""H-BPAUSE (28/12/2026): B موقوف حتى مراجعة 8/1 بلا Claude؛ A لا يتأثر. لا شبكة."""
from datetime import datetime

import ai_trader as at


def test_b_paused_until_review(monkeypatch):
    called = []
    monkeypatch.setattr(at, "load_state", lambda: {"positions": [], "closed": [], "cash": 836.0, "day": "2026-12-29"})
    monkeypatch.setattr(at, "quotes", lambda *a, **k: called.append("quotes") or [])
    monkeypatch.setattr(at, "gather", lambda *a, **k: called.append("gather") or ("", [], {}, []))
    assert at.run_book(datetime(2026, 12, 29, 10, 0, tzinfo=at.NY), True, True, False, {}, learner=True) is None
    assert at.run_book(datetime(2027, 1, 8, 10, 0, tzinfo=at.NY), True, True, False, {}, learner=True) is None
    assert called == []                                    # لا أسعار ولا مدخلات ولا Claude


def test_b_with_open_position_is_still_managed(monkeypatch):
    seen = []
    monkeypatch.setattr(at, "load_state", lambda: {"positions": [{"symbol": "SPY   261229C00740000"}], "closed": [], "cash": 0, "day": "2026-12-29"})
    def q(*a, **k):
        seen.append(1)
        raise RuntimeError("stop here")
    monkeypatch.setattr(at, "quotes", q)
    try:
        at.run_book(datetime(2026, 12, 29, 10, 0, tzinfo=at.NY), True, True, False, {}, learner=True)
    except RuntimeError:
        pass
    assert seen                                            # المركز المفتوح يُسعَّر ويُدار
