"""H-STRAIL / H-SFLOW (18/12/2026، قرار المستخدم): وقف يلاحق أعلى ربح على بعد 30 نقطة، وخروج بانقلاب نسبة الكول/البوت مع تأكيد السعر."""
from datetime import datetime

import options_bot as ob
import stocks_bot as sb

NY = ob.NY
NOW = datetime(2026, 10, 20, 12, 0, tzinfo=NY)


def pos(**over):
    p = sb.make_pos("WMT", "CALL", "2026-10-30", 120, 1.00, "2026-10-20T10:45-04:00", entry_spot=118.9, entry_spy=768.0)
    p.update(over)
    return p


def ev(p, val, spot=119.5, flow=None, monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setattr(sb, "flow_against", lambda *a, **k: flow)
    return sb.evaluate(p, NOW, {"val": val, "spr": 0.05, "iv": 0.3}, spot, 768.0)


def test_trail_follows_peak(monkeypatch):
    p = pos(peak=0.66)                          # بلغ +66% → الوقف +36%
    ev(p, 1.40, monkeypatch=monkeypatch)        # +40%: فوق الوقف
    assert not sb.is_closed(p)
    _, new = ev(p, 1.35, monkeypatch=monkeypatch)   # +35% ≤ +36%
    assert sb.is_closed(p) and p["closed"]["why"] == "trail" and "وقف ملاحق" in new[0][1]


def test_trail_at_30_is_breakeven(monkeypatch):
    p = pos(peak=0.31)
    ev(p, 1.05, monkeypatch=monkeypatch)
    assert not sb.is_closed(p)
    ev(p, 0.99, monkeypatch=monkeypatch)
    assert sb.is_closed(p) and p["closed"]["why"] == "be"


def test_flow_exit_needs_price_confirmation(monkeypatch):
    p = pos(peak=0.15)
    ev(p, 1.12, spot=119.5, flow="انقلبت", monkeypatch=monkeypatch)     # السهم معك والعقد قرب قمته: لا خروج
    assert not sb.is_closed(p)
    _, new = ev(p, 1.04, spot=119.5, flow="انقلبت", monkeypatch=monkeypatch)   # نزل 11 نقطة عن القمة
    assert sb.is_closed(p) and p["closed"]["why"] == "flow" and "بالتدفق" in new[0][1]


def test_flow_against_reads_log(tmp_path):
    f = tmp_path / "flow.csv"
    f.write_text("time,ticker,call_vol,put_vol,ratio\n"
                 "2026-10-20T10:30-04:00,WMT,1000,500,2.0\n"
                 "2026-10-20T11:00-04:00,WMT,1000,700,1.5\n"
                 "2026-10-20T11:30-04:00,WMT,1000,800,1.4\n"
                 "2026-10-20T11:30-04:00,NVDA,1,9,0.1\n")
    p = pos()
    assert "انقلبت" in sb.flow_against(p, NOW, str(f))                     # 2.0 ← 1.5 و1.4 (≥20% ضد CALL)
    assert sb.flow_against(dict(p, side="PUT"), NOW, str(f)) is None      # للبوت هذا لصالحه
    assert sb.flow_against(p, datetime(2026, 10, 20, 11, 10, tzinfo=NY), str(f)) is None   # قراءة واحدة بعد الدخول
