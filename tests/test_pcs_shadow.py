from datetime import date

import pcs_shadow as ps


def test_expiry_monthly_30_50():
    e = ps.expiry(date(2026, 11, 30))
    assert e == date(2027, 1, 15) and 30 <= (e - date(2026, 11, 30)).days <= 50


def test_week_starts():
    days = ["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-07"]
    assert ps.week_starts(days) == ["2026-11-30", "2026-12-07"]


def test_pick_short_near_95_long_below():
    e = date(2027, 1, 15)
    pr = {ps.occ("QQQ", e, k): 1.0 for k in range(530, 580)}
    assert ps.pick(pr, "QQQ", e, 600.0) == (570.0, 540.0)


def test_pick_needs_lower_strike():
    e = date(2027, 1, 15)
    assert ps.pick({ps.occ("QQQ", e, 570): 1.0}, "QQQ", e, 600.0) is None


def test_pnl_win_when_decays():
    assert ps.pnl(5.0, 2.0, 1.0, 0.3, 0.0) == round(((5 - 2 - 0.013) - (1 - 0.3 + 0.013)) * 100, 2)
    assert ps.pnl(5.0, 2.0, 1.0, 0.3, 0.025) < ps.pnl(5.0, 2.0, 1.0, 0.3, 0.0)


def test_spxw_root_and_step():
    e = date(2027, 1, 15)
    assert ps.occ("SPXW", e, 6550) == "SPXW270115P06550000"
    pr = {ps.occ("SPXW", e, k): 5.0 for k in range(6000, 6700, 5)}
    assert ps.pick(pr, "SPXW", e, 6900.0) == (6555.0, 6210.0)
