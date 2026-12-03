from datetime import date

import calendar_watch as cw


def test_tom_last_and_first_three_days():
    assert cw.is_tom(date(2026, 12, 31))          # آخر يوم تداول في ديسمبر
    assert cw.is_tom(date(2027, 1, 4)) and cw.is_tom(date(2027, 1, 5)) and cw.is_tom(date(2027, 1, 6))
    assert not cw.is_tom(date(2027, 1, 7))
    assert cw.is_tom(date(2026, 12, 1)) and cw.is_tom(date(2026, 12, 3)) and not cw.is_tom(date(2026, 12, 4))
    assert not cw.is_tom(date(2026, 12, 30))


def test_pre_holiday():
    assert cw.is_pre_holiday(date(2026, 12, 24))  # 25/12 عطلة
    assert cw.is_pre_holiday(date(2026, 12, 31))  # 1/1 عطلة
    assert cw.is_pre_holiday(date(2027, 1, 15))   # الاثنين 18/1 عطلة
    assert not cw.is_pre_holiday(date(2026, 12, 23))


def test_next_trading_skips_holiday_and_weekend():
    assert cw.next_trading(date(2026, 12, 24)) == date(2026, 12, 28)


def test_c3_three_down_closes():
    assert cw.window(date(2026, 12, 15), [100, 99, 98, 97])["C3"]
    assert not cw.window(date(2026, 12, 15), [100, 99, 99.5, 97])["C3"]
    assert not cw.window(date(2026, 12, 15), None)["C3"]


def test_fomc_window():
    assert cw.window(date(2026, 12, 9))["C4"]


def test_exit_day_runs_through_known_block():
    # 31/12 (C1+C2) ثم 4–6/1 (C1) ← الخروج إغلاق 6/1
    assert cw.exit_day(date(2026, 12, 31), None) == date(2027, 1, 6)
