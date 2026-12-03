import json

import platform_export as pe


def test_build_and_write(tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    st = {"cash": 100.0, "positions": [], "day": "2026-12-03", "decisions_today": 3,
          "closed": [{"id": "x", "time": "2026-12-03T10:00-05:00", "pnl": 50.0}, {"id": "y", "time": "2026-12-02T10:00-05:00", "pnl": -20.0}]}
    (root / "ai_trader_state.json").write_text(json.dumps(st), encoding="utf-8")
    (root / "ai_trader_log.csv").write_text(
        "time,spot,action,side,strike,expiry,price,confidence,market_read,factors,why_contract,wait_reason,invalidation\n"
        '2026-12-03T15:41-05:00,738.7,انتظار,,,,,0.9,قراءة,"[{""name"": ""الوقت"", ""used"": true}]",,سبب,\n', encoding="utf-8")
    monkeypatch.setattr(pe, "ROOT", str(root))
    monkeypatch.setattr(pe, "OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(pe, "OUT", str(tmp_path / "out" / "spx_now.json"))
    s = pe.build()
    a = s["traders"]["A"]
    assert a["total_pnl"] == 30.0 and a["wins"] == 1 and a["losses"] == 1
    assert len(a["today"]) == 1 and a["last"]["reason"] == "سبب" and a["last"]["factors"][0]["used"]
    assert s["traders"]["B"]["last"] is None and s["news"] == [] and s["spy"] == 738.7
    pe.write(s)
    assert json.load(open(pe.OUT, encoding="utf-8"))["traders"]["A"]["cash"] == 100.0


def test_main_never_fails(monkeypatch):
    monkeypatch.setattr(pe, "build", lambda: 1 / 0)
    assert pe.main([]) == 0


def test_market_and_markers(tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    (root / "live_bars_log.csv").write_text("time,status,ratio,S_live,bull_live,bear_live,side_live,r30_live\n"
                                            "2026-12-03T16:00-05:00,ok,10.02,7404.5,3.45,3.15,CALL,0.0008\n", encoding="utf-8")
    (root / "spx_flow_log.csv").write_text("date,time,spot,call_wall,put_wall,vol_call_wall,vol_put_wall,net_gex_m,flip,call_prem,put_prem,net_delta,contracts\n"
                                           "2026-12-03,15:57,7402.4,7500,7300,7410,7390,-5479.2,7406.1,4967215,1098562,-1080003,88\n", encoding="utf-8")
    (root / "ai_trader_b_state.json").write_text(json.dumps({"day": "2026-12-03", "positions": [], "closed": [
        {"id": "x", "side": "PUT", "strike": 7370, "time": "2026-12-03T10:31-05:00", "entry": 8.4,
         "exit_time": "2026-12-03T10:51-05:00", "exit": 4.9, "pnl": -350}]}), encoding="utf-8")
    monkeypatch.setattr(pe, "ROOT", str(root))
    m = pe.market("2026-12-03")
    assert m["ratio"] == 10.02 and m["bias"]["side"] == "CALL" and m["flow"]["call_wall"] == 7500.0
    assert len(m["flow_hist"]) == 1 and m["levels"] is None
    mk = pe.markers("2026-12-03")
    assert [x["kind"] for x in mk] == ["in", "out"] and mk[1]["pnl"] == -350
