"""اختبارات الأوردر فلو الحي (H-CVDMATAR-FWD). لا شبكة."""
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import b_tools as bt
import orderflow_live as ol

NY = ZoneInfo("America/New_York")


def _ticks(day, n_bars=78, seed=1, start=6000.0):
    rng = np.random.default_rng(seed)
    t0 = pd.Timestamp(f"{day} 09:30", tz=NY)
    rows, p = [], start
    for k in range(n_bars):
        for j in range(20):
            side = "B" if rng.random() < 0.5 else "A"
            p += 0.25 if side == "B" else -0.25
            ms = int((t0 + pd.Timedelta(minutes=5 * k, seconds=j * 14)).timestamp() * 1000)
            rows.append((ms, p, int(rng.integers(1, 5)), side))
    return pd.DataFrame(rows, columns=["ms", "price", "size", "side"])


def test_day_bars_and_gaps(tmp_path):
    p = tmp_path / "2026-12-14.csv"
    _ticks("2026-12-14").to_csv(p, index=False)
    b = ol.day_bars(str(p), "2026-12-14")
    assert len(b) == 78 and (b["buy"] + b["sell"] == b["v"]).all()
    assert ((b["buy"] - b["sell"]).astype(float).corr(b["c"] - b["o"])) > 0.5     # B = مشترٍ عدواني
    assert ol.gaps(b) == 0
    assert ol.gaps(b.drop(index=range(10, 14))) == 20


def _hist_csv(path, days):
    rows = []
    rng = np.random.default_rng(3)
    p = 6000.0
    for d in days:
        for k in range(78):
            t = pd.Timestamp(f"{d} 09:30", tz=NY) + pd.Timedelta(minutes=5 * k)
            o = p
            p += rng.normal(0, 2)
            b, s = int(rng.integers(500, 1500)), int(rng.integers(500, 1500))
            rows.append(dict(t=t.isoformat(), o=o, h=max(o, p) + rng.random(), l=min(o, p) - rng.random(), c=p,
                             v=b + s, buy=b, sell=s, n=10, day=d))
    pd.DataFrame(rows).to_csv(path, index=False)


def test_evaluate_and_state(tmp_path, monkeypatch):
    days = [str(d.date()) for d in pd.bdate_range("2026-10-01", "2026-12-11")]
    h = tmp_path / "hist.csv"
    _hist_csv(h, days)
    live = tmp_path / "live"
    live.mkdir()
    _ticks("2026-12-14", start=6050).to_csv(live / "2026-12-14.csv", index=False)
    _ticks("2026-12-15", n_bars=40, start=6050).to_csv(live / "2026-12-15.csv", index=False)     # ناقص ← مستبعد
    monkeypatch.setattr(ol, "HIST", [str(h)])
    monkeypatch.setattr(ol, "LIVE", str(live))
    monkeypatch.setattr(ol, "SHADOW", str(live / "shadow.csv"))
    monkeypatch.setattr(ol, "REPORT", str(tmp_path / "rep.md"))
    monkeypatch.setattr(ol, "SHADOW_SCORE", str(live / "score.csv"))
    assert ol.evaluate() == 0
    rep = (tmp_path / "rep.md").read_text(encoding="utf-8")
    assert "2026-12-15" in rep and "لا حكم" in rep and "H-OFSCORE-FWD" in rep
    txt = ol.state_text(datetime(2026, 12, 15, 13, 0, tzinfo=NY))
    assert "اتجاه الساعة" in txt and "ES" in txt and "تعذر" not in txt and "H-OFSCORE" in txt
    out = bt.run("orderflow", {}, {"now": datetime(2026, 12, 15, 13, 0, tzinfo=NY)})
    assert "اتجاه الساعة" in out
    assert "orderflow_guide_ar.md" in bt.library_files()
