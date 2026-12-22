"""تقويم السوق الموحّد (H-MKTCAL، 22/12/2026): عطل بورصة نيويورك وأيام الإغلاق المبكر.
الإغلاق المبكر 13:00 بتوقيت نيويورك (عقود SPX حتى 13:15)، فتُقدَّم مواعيد آخر الجلسة 3 ساعات بنفس بعدها عن الإغلاق.
البوتات مهام تعمل مرة كل دقيقة (oneshot)، فتعديل الثوابت في بداية main يسري على تلك الدورة وحدها."""
from datetime import date, datetime, timedelta

HOLIDAYS = {"2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
            "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}
EARLY_CLOSE = {"2026-11-27", "2026-12-24", "2027-11-26"}
EARLY_SHIFT = timedelta(hours=3)          # 16:00 ← 13:00
_applied = set()


def _iso(d):
    if isinstance(d, datetime):
        d = d.date()
    return d.isoformat() if isinstance(d, date) else str(d)[:10]


def is_holiday(d):
    return _iso(d) in HOLIDAYS


def is_early_close(d):
    return _iso(d) in EARLY_CLOSE


def market_day(d):
    if isinstance(d, datetime):
        d = d.date()
    if not isinstance(d, date):
        d = date.fromisoformat(str(d)[:10])
    return d.weekday() < 5 and not is_holiday(d)


def shift_close_times(ns, names, d):
    """يوم الإغلاق المبكر: يقدّم أوقات dtime المسمّاة في القاموس ns (globals() أو vars(module)) 3 ساعات، مرة واحدة."""
    key = (id(ns), _iso(d))
    if not is_early_close(d) or key in _applied:
        return False
    for n in names:
        t = ns[n]
        ns[n] = (datetime(2000, 1, 1, t.hour, t.minute, t.second) - EARLY_SHIFT).time()
    _applied.add(key)
    return True
