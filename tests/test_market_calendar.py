"""H-MKTCAL: العطل والإغلاق المبكر."""
from datetime import date, datetime, time as dtime

from zoneinfo import ZoneInfo

import market_calendar as mc
import mgt_shadow as ms

NY = ZoneInfo("America/New_York")


def at(y, m, d, h, mi):
    return datetime(y, m, d, h, mi, tzinfo=NY)


def test_holidays_and_weekends():
    assert not mc.market_day(date(2026, 12, 25))
    assert not mc.market_day(date(2027, 1, 1))
    assert not mc.market_day(date(2026, 12, 26))
    assert mc.market_day(date(2026, 12, 24)) and mc.market_day("2026-12-31")
    assert mc.is_early_close(at(2026, 12, 24, 10, 0)) and not mc.is_early_close(date(2026, 12, 31))


def test_shift_once_on_early_close_only():
    ns = {"END": dtime(16, 0), "LAST": dtime(15, 15)}
    assert not mc.shift_close_times(ns, ("END", "LAST"), date(2026, 12, 23))
    assert ns["END"] == dtime(16, 0)
    assert mc.shift_close_times(ns, ("END", "LAST"), at(2026, 12, 24, 9, 0))
    assert ns == {"END": dtime(13, 0), "LAST": dtime(12, 15)}
    assert not mc.shift_close_times(ns, ("END", "LAST"), at(2026, 12, 24, 9, 1))   # مرة واحدة
    assert ns["END"] == dtime(13, 0)


def test_session_skips_holidays():
    assert ms.session(at(2026, 12, 25, 11, 0)) is None            # عيد الميلاد
    assert ms.session(at(2026, 12, 24, 21, 0)) is None            # ليلة عقد يوم عطلة
    assert ms.session(at(2026, 12, 31, 21, 0)) is None            # ليلة رأس السنة
    assert ms.session(at(2026, 12, 23, 21, 0)) == "gth"           # ليلة عقد 24/12
    assert ms.session(at(2026, 12, 24, 11, 0)) == "rth"
    assert ms.session(at(2027, 1, 17, 21, 0)) is None             # الأحد قبل عطلة الاثنين
    assert ms.session(at(2027, 1, 18, 21, 0)) == "gth"


def test_trade_date_skips_holidays():
    assert ms.trade_date(at(2026, 12, 24, 17, 0)) == date(2026, 12, 28)
    assert ms.trade_date(at(2026, 12, 31, 17, 0)) == date(2027, 1, 4)
    assert ms.trade_date(at(2026, 12, 23, 11, 0)) == date(2026, 12, 23)
