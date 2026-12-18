"""H-ACOMMIT (18/12/2026): شرط A الملتزم."""
from datetime import datetime
from zoneinfo import ZoneInfo

import ai_trader as at

NY = ZoneInfo("America/New_York")


def test_gate_and_schema():
    assert at.is_acommit("2026-12-18") and not at.is_acommit("2026-12-17")
    assert "trigger" in at.SCHEMA_A_COMMIT["required"] and "own_limits" in at.SCHEMA_A_COMMIT["required"]
    assert "trigger" not in at.SCHEMA_A["required"]
    assert "فادخل الآن" in at.RULES_A_COMMIT


def test_commit_update_saves_and_clears_for_a():
    st, now = {}, datetime(2026, 12, 18, 10, 0, tzinfo=NY)
    d = {"action": "انتظار", "trigger": {"side": "CALL", "kind": "zone", "low": 7100, "high": 7110, "stop": 7085, "until": "15:00", "note": "تصحيح"}}
    note = at.commit_update(st, d, False, now, None, None, None, "")
    assert st["trigger"]["low"] == 7100 and "شرط" in note
    note = at.commit_update(st, {"action": "شراء"}, True, now, st["trigger"], "hit", "10:05", "")
    assert "trigger" not in st and "نُفّذ" in note
