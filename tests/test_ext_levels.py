import importlib


def test_ext_levels_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("SPXBOT_DATA", str(tmp_path))
    import ext_levels as xl
    xl = importlib.reload(xl)
    assert xl.lines("2026-12-15") == []
    xl.save("2026-12-15", "3z", xl.parse("7000:أقوى سترايك, 7100:Zero Gamma,6900:Put Wall"), "GEX سالب")
    xl.set_record("3z", "صمد 1/5")
    ln = xl.lines("2026-12-15")
    assert len(ln) == 1 and "معلومة لا أمر" in ln[0]
    assert ln[0].index("7,100") < ln[0].index("7,000") < ln[0].index("6,900")
    assert "صمد 1/5" in ln[0] and "GEX سالب" in ln[0]
    assert xl.lines("2026-12-16") == []


def test_ai_trader_has_live_futures_line():
    src = open("ai_trader.py", encoding="utf-8").read()
    assert 'nw.fut_live("ES")' in src and "لا أرقام الأيام السابقة" in src
