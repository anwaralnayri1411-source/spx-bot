from datetime import datetime, timedelta, timezone

import b_mirror as bm

NY = timezone(timedelta(hours=-5))
NOW = datetime(2026, 12, 7, 10, 40, tzinfo=NY)


class FakeApi:
    def __init__(self, open_=True, held=None, code=201):
        self.open_, self.held, self.code, self.orders = open_, held or {}, code, []

    def is_open(self):
        return self.open_

    def position_qty(self, sym):
        return self.held.get(sym, 0)

    def order(self, sym, qty, side, cid):
        self.orders.append((sym, qty, side, cid))
        return self.code, {"id": "o" + cid, "status": "accepted", "message": "no"}

    def by_cid(self, cid):
        return 200, {"status": "filled", "symbol": "X", "filled_qty": "1", "filled_avg_price": "8.5", "id": "o", "side": "buy"}


def pos(pid="1207-1030-SPX-PUT-7370", t="2026-12-07T10:30-05:00", sym="SPXW  261207P07370000", qty=1):
    return {"id": pid, "symbol": sym, "qty": qty, "entry": 8.4, "time": t}


def fresh():
    return {"open": {}, "done": [], "pending": []}


def test_occ_and_allowed():
    assert bm.occ("SPXW  261207P07370000") == "SPXW261207P07370000"
    assert bm.allowed("SPY   261207C00713000") and bm.allowed("SPXW  261207P07370000")
    assert not bm.allowed("AAPL  261207C00200000") and not bm.allowed("SPX")


def test_buy_then_sell(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "LOG", str(tmp_path / "log.csv"))
    api, mst = FakeApi(held={"SPXW261207P07370000": 1}), fresh()
    acts, _ = bm.step(api, {"positions": [pos()], "closed": []}, mst, NOW)
    assert api.orders == [("SPXW261207P07370000", 1, "buy", "bm-1207-1030-SPX-PUT-7370")]
    assert "1207-1030-SPX-PUT-7370" in mst["open"]
    bm.step(api, {"positions": [pos()], "closed": []}, mst, NOW)     # لا تكرار
    assert len(api.orders) == 1
    closed = [dict(pos(), exit=9.9, why="هدف")]
    bm.step(api, {"positions": [], "closed": closed}, mst, NOW)
    assert api.orders[-1] == ("SPXW261207P07370000", 1, "sell", "bmx-1207-1030-SPX-PUT-7370")
    assert not mst["open"] and "1207-1030-SPX-PUT-7370" in mst["done"]


def test_skips_old_foreign_and_closed_market(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "LOG", str(tmp_path / "log.csv"))
    old = pos(pid="a", t="2026-12-07T09:30-05:00")
    foreign = pos(pid="b", sym="AAPL  261207C00200000")
    assert bm.plan({"positions": [old, foreign]}, fresh(), NOW) == []
    api, mst = FakeApi(open_=False), fresh()
    acts, why = bm.step(api, {"positions": [pos()]}, mst, NOW)
    assert why == "market closed" and not api.orders and not mst["open"]


def test_sell_without_position_and_qty_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "LOG", str(tmp_path / "log.csv"))
    api, mst = FakeApi(), fresh()
    bm.step(api, {"positions": [pos(qty=40)]}, mst, NOW)
    assert api.orders[0][1] == bm.MAX_QTY
    bm.step(api, {"positions": [], "closed": []}, mst, NOW)          # لا مركز في Alpaca
    assert len(api.orders) == 1 and not mst["open"]


def test_rejected_buy_not_retried_and_reconcile(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "LOG", str(tmp_path / "log.csv"))
    api, mst = FakeApi(code=403), fresh()
    bm.step(api, {"positions": [pos()]}, mst, NOW)
    bm.step(api, {"positions": [pos()]}, mst, NOW)
    assert len(api.orders) == 1 and not mst["open"]
    mst["pending"] = ["bm-x"]
    bm.reconcile(FakeApi(), mst, NOW)
    assert mst["pending"] == [] and "8.5" in open(bm.LOG, encoding="utf-8").read()


def test_main_without_keys(monkeypatch):
    monkeypatch.delenv("DESK_ALPACA_KEY", raising=False)
    assert bm.main([]) == 0


def test_options_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "LOG", str(tmp_path / "log.csv"))
    f = tmp_path / "o.json"
    monkeypatch.setattr(bm, "OPTIONS", str(f))
    assert bm.load_options() == {"enabled": True, "underlyings": ["SPX", "SPY"], "max_qty": 10}
    f.write_text('{"enabled": true, "underlyings": ["SPY"], "max_qty": 3}', encoding="utf-8")
    assert bm.plan({"positions": [pos()]}, fresh(), NOW) == []          # SPX غير مسموح
    spy = pos(pid="s", sym="SPY   261207P00713000", qty=8)
    api, mst = FakeApi(), fresh()
    bm.step(api, {"positions": [spy]}, mst, NOW)
    assert api.orders[0][1] == 3
    f.write_text('{"enabled": false}', encoding="utf-8")                   # إيقاف: لا شراء، والإغلاق يستمر
    assert bm.plan({"positions": [pos(pid="n")]}, fresh(), NOW) == []
    api.held = {"SPY261207P00713000": 3}
    bm.step(api, {"positions": [], "closed": []}, mst, NOW)
    assert api.orders[-1][2] == "sell"
    f.write_text("not json", encoding="utf-8")
    assert bm.load_options()["enabled"] is True
