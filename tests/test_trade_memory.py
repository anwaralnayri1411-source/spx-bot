import pickle

import numpy as np
import pandas as pd

import trade_memory as tm

NY = "America/New_York"


def day_bars(day, closes):
    idx = pd.date_range(f"{day} 09:30", periods=len(closes), freq="5min", tz=NY)
    c = np.array(closes, float)
    return pd.DataFrame({"Open": c, "High": c + 0.1, "Low": c - 0.1, "Close": c, "Volume": 1000.0}, index=idx)


def test_features_signed_by_side():
    g = day_bars("2026-11-20", np.linspace(700, 707, 40))   # صعود مستمر
    t = pd.Timestamp("2026-11-20 11:00", tz=NY)
    fc = tm.features(g, t, "CALL", [0.004] * 5)
    fp = tm.features(g, t, "PUT", [0.004] * 5)
    assert fc["mv"] > 0 and fp["mv"] < 0
    assert fc["m20"] > 0 and fc["pos"] > 0.8 and fp["pos"] < 0.2
    assert abs(fc["tmin"] - 90) < 1e-9


def test_diagnose_categories():
    f = {"m20": 0.0, "mv": 0.0}
    assert tm.diagnose(True, f, 0).startswith("الدخول صحيح")
    assert "الخروج" in tm.diagnose(False, f, 0.3)
    assert tm.diagnose(False, {"m20": 0.2, "mv": 0.5}, 0.05).startswith("مطاردة")
    assert tm.diagnose(False, {"m20": 0.0, "mv": -0.5}, 0.05) == "دخول عكس اتجاه اليوم"
    assert tm.diag_cat("الدخول كان جيداً (مشى معها +0.30%) والخروج/الإدارة ضيّعها") == "الدخول كان جيداً"


def test_outcome_and_day_type():
    g = day_bars("2026-11-20", [700] * 10 + [703] * 30)
    t = pd.Timestamp("2026-11-20 10:00", tz=NY)
    fav, adv, to_close, day = tm.outcome(g, t, None, "CALL", 700.0)
    assert fav > 0.4 and adv < 0.1 and to_close > 0.4 and day == "صاعد"


def _trades():
    rows = []
    for i, src in enumerate(["lab", "lab", "lab", "ai_b"]):
        rows.append(tm._row(src, pd.Timestamp("2026-11-20 10:31", tz=NY) + pd.Timedelta(minutes=i), "CALL", np.nan if src == "lab" else 0.2,
                            50 if src == "lab" else np.nan, f"سبب {src}"))
    d = pd.DataFrame(rows)
    d["win"] = np.where(d["ret"].notna(), d["ret"] > 0, d["usd"] > 0)
    return d


def test_enrich_and_cluster_dedupes_same_quarter():
    bars = {"2026-11-19": day_bars("2026-11-19", np.linspace(700, 701, 78)),
            "2026-11-20": day_bars("2026-11-20", np.linspace(700, 705, 78))}
    e = tm.enrich(_trades(), bars)
    assert len(e) == 4 and set(e["day_type"]) == {"صاعد"}
    c = tm.clusters(e)
    assert len(c) == 1 and c.iloc[0]["n"] == 4 and c.iloc[0]["src"] == "ai_b" and bool(c.iloc[0]["win"])
    assert "أنت (B)" in c.iloc[0]["srcs"] and "المختبر" in c.iloc[0]["srcs"]


def test_similar_and_live_text(tmp_path, monkeypatch):
    rng = np.random.default_rng(0)
    n = 40
    c = pd.DataFrame({"t": pd.date_range("2026-11-02 10:00", periods=n, freq="D", tz=NY), "side": ["CALL", "PUT"] * (n // 2),
                      "tmin": rng.uniform(0, 380, n), "mv": rng.normal(0, .4, n), "m20": rng.normal(0, .1, n),
                      "vwd": rng.normal(0, .2, n), "pos": rng.uniform(0, 1, n), "ot": [None] * n, "win": rng.random(n) > .5,
                      "ret": rng.normal(0, .3, n), "srcs": "المختبر", "why_in": "زناد any", "diag": "مطاردة بعد اندفاع، والسعر عكس",
                      "news": "", "event": "", "day_type": "متذبذب", "n": 1, "day": "2026-11-02"})
    f = {"tmin": 100, "mv": 0.2, "m20": 0.1, "vwd": 0.1, "pos": 0.7, "ot": None}
    s = tm.similar(c, f, "CALL", n=10)
    assert len(s) == 10 and set(s["side"]) == {"CALL"}
    p = tmp_path / "tm.pkl"
    pickle.dump({"clusters": c, "lessons": "دروس"}, open(p, "wb"))
    monkeypatch.setattr(tm, "OUT", str(p))
    now = pd.Timestamp("2026-12-14 11:00", tz=NY).to_pydatetime()
    b5 = pd.concat([day_bars(d, np.linspace(700, 703, 78)) for d in ["2026-12-09", "2026-12-10", "2026-12-11"]]
                   + [day_bars("2026-12-14", np.linspace(700, 702, 18))])
    txt = tm.live_text(now, b5)
    assert "لو دخلت CALL الآن" in txt and "لو دخلت PUT الآن" in txt and "دخل لأن" in txt


def test_lessons_text():
    c = pd.DataFrame({"day": ["2026-11-02"] * 20, "n": 1, "win": [True] * 8 + [False] * 12, "mv": [0.3] * 10 + [-0.3] * 10,
                      "m20": 0.0, "vwd": 0.1, "pos": 0.5, "tmin": 60, "ot": np.nan, "event": "", "news": "",
                      "day_type": "صاعد", "side": "CALL", "diag": ["الدخول صحيح: مشى السعر معها"] * 8 + ["دخول عكس اتجاه اليوم"] * 12})
    txt = tm.lessons(c)
    assert "مع اتجاه اليوم 80% من 10" in txt and "عكس اتجاه اليوم 0% من 10" in txt and "دخول عكس اتجاه اليوم 12" in txt
