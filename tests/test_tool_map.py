import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research"))
import tool_map as tm  # noqa: E402


def _prev():
    return np.array([[100, 101, 100, 100.5, 1000]] * 78, float)


def test_value_area_uses_lows():
    val, vah, _ = tm.value_area(_prev())
    assert val == 100.0 and vah > val


def test_accept_signal_direction():
    a = np.array([[103, 103.2, 102.8, 103, 1]] * 6 + [[100.6, 100.8, 100.4, 100.6, 1]] * 72, float)
    assert tm.va_signals(_prev(), a, 15) == [("قبول منطقة القيمة", 11, -1)]


def test_reject_signal_away_from_area():
    a = np.array([[103, 103.2, 102.8, 103, 1]] * 3 + [[100.8, 103, 100.6, 102, 1]] * 3
                 + [[102, 102.5, 101.8, 102.2, 1]] * 72, float)
    sig = tm.va_signals(_prev(), a, 15)
    assert sig[0][0] == "رفض منطقة القيمة" and sig[0][2] == 1


def test_outcomes_horizons():
    a = np.array([[100, 100, 100, 100 + i * 0.1, 1] for i in range(78)], float)
    a[:, 1] = a[:, 3] + 0.05
    a[:, 2] = a[:, 3] - 0.05
    assert tm.outcomes(a, 10, 1) == (True, True, True, True)
    assert tm.outcomes(a, 10, -1)[:3] == (False, False, False)


def test_labels():
    a = np.array([[100, 101, 99.5, 100.9, 1]] * 78, float)
    assert tm.labels("2026-12-09", a, 99.0) == ("اتجاه", "فجوة", "فيدرالي")
