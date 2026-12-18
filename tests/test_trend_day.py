"""H-TRENDDAY: يوم الاتجاه يحيّد المتوسطات اليومية المعاكسة ويسمح بالدخول عند الارتداد بدل منع الملاحقة كلياً."""
import options_bot as ob
import pytest


@pytest.fixture(autouse=True)
def live(monkeypatch):
    monkeypatch.setattr(ob, "TREND_DAY_LIVE", True)

EM = (7200.0, 60.0, "09:37")


def _c(S, hi, lo, ema9, **kw):
    c = {"S": S, "day_open": 7200.0, "day_hl": (hi, lo), "ema9": ema9, "ema21": ema9 - 5,
         "above_vwap": True, "em": EM}
    c.update(kw)
    return c


def test_trend_day_detection():
    assert ob.trend_day(_c(7270, 7275, 7195, 7262), "CALL")
    assert not ob.trend_day(_c(7270, 7275, 7195, 7262), "PUT")
    assert not ob.trend_day(_c(7220, 7275, 7150, 7215), "CALL")          # حركة صغيرة وجسم ضعيف
    assert not ob.trend_day(_c(7270, 7275, 7195, 7262, above_vwap=False), "CALL")
    assert not ob.trend_day({"S": 7270, "em": EM}, "CALL")                 # بلا بيانات اليوم


def test_em_block_trend_day_waits_for_pullback():
    top = _c(7272, 7274, 7195, 7255)                                       # عند القمة بعيداً عن المتوسط
    assert "ارتداد" in ob.em_block(top, "CALL")
    pulled = _c(7262, 7274, 7195, 7250)                                    # تراجع 12 ≥ 0.15×60
    assert ob.em_block(pulled, "CALL") is None
    at_ema = _c(7270, 7274, 7195, 7268)                                    # يلمس المتوسط السريع
    assert ob.em_block(at_ema, "CALL") is None
    spent = _c(7330, 7335, 7195, 7300)                                     # ≥200% من النطاق
    assert "مستنزفة" in ob.em_block(spent, "CALL")


def test_em_block_non_trend_unchanged():
    c = {"S": 7630.0, "day_open": 7590.0, "em": (7585.0, 35.0, "09:37")}
    assert "ملاحقة" in ob.em_block(c, "CALL")


def test_daily_row_neutral_on_trend_day():
    c = _c(7270, 7275, 7195, 7262, sma20=7300, sma50=7350, r30=0.003, map=None, gap=None,
           max_pain=None, n=ob.now_ny().replace(hour=11, minute=0))
    _, _, rows = ob.direction_points(c)
    assert rows[0][1:3] == (0, 0) and "يوم اتجاه" in rows[0][3]


def test_shadow_mode_changes_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(ob, "TREND_DAY_LIVE", False)
    monkeypatch.setenv("SPXBOT_DATA", str(tmp_path))
    top = _c(7262, 7274, 7195, 7250, n=ob.now_ny())
    assert "ملاحقة" in ob.em_block(top, "CALL")                             # السلوك القديم كما هو
    ob.trend_shadow_log(top, "CALL", None, "x")
    line = (tmp_path / "trend_day_shadow.csv").read_text(encoding="utf-8").splitlines()[1]
    assert ",True,True," in line                                           # القديم منع، والجديد كان سيسمح
