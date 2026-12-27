"""H-GGATE (V9.4): بوابة الجاما على V9. لا شبكة."""
from datetime import datetime

import gamma_gate as gg
import mgt_lab as ml

D = "2026-12-28"
N = datetime(2026, 12, 28, 10, 30, tzinfo=ml.NY)
HEAD = "date,time,spot,call_wall,put_wall,net_gex_m,flip\n"


def log(tmp_path, rows):
    p = tmp_path / f"flow{len(list(tmp_path.iterdir()))}.csv"     # ملف جديد لكل حالة: لا يخلطه الكاش
    p.write_text(HEAD + "".join(rows), encoding="utf-8")
    return str(p)


def test_block_reason_rules():
    assert gg.block_reason("CALL", 2500, 10) and gg.block_reason("PUT", 0, -50)       # منطقة 0..+5000 للجهتين
    assert gg.block_reason("CALL", 9000, -31) and gg.block_reason("PUT", -4000, 31)   # ضد التحول بأكثر من 30
    assert gg.block_reason("CALL", 9000, -30) is None and gg.block_reason("PUT", -4000, 30) is None
    assert gg.block_reason("CALL", 9000, 40) is None and gg.block_reason("PUT", -8000, -40) is None
    assert gg.block_reason("CALL", -3000, None) is None                              # ضد النظام وحده لا يمنع
    assert gg.block_reason("PUT", None, None) is None                                # بلا قراءة لا منع


def test_reading_fresh_only(tmp_path):
    p = log(tmp_path, [f"{D},10:10,7300,7400,7200,-3000,7350\n", f"{D},10:25,7310,7400,7200,2500,7300\n"])
    assert gg.reading(N, p) == (2500.0, 10.0)
    assert gg.blocked_now("CALL", N, p)
    old = log(tmp_path, [f"{D},10:00,7300,7400,7200,2500,7300\n"])
    assert gg.reading(N, old) == (None, None) and gg.blocked_now("CALL", N, old) is None   # أقدم من 15 دقيقة
    assert gg.reading(N, str(tmp_path / "none.csv")) == (None, None)


def test_s0_gated_s0N_not(tmp_path, monkeypatch):
    monkeypatch.setattr(ml, "FLOW_LOG", log(tmp_path, [f"{D},10:28,7310,7400,7200,2500,7300\n"]))
    st = {"strat": ml.strat_variants(D)}
    ml.ensure_strat(st, D)
    s0 = [v for v in st["strat"] if v["vid"] == "s0"][0]
    sn = [v for v in st["strat"] if v["vid"] == "s0N"][0]
    assert s0["params"]["ggate"] and s0["params"]["v94_from"] == D and "ggate" not in sn["params"]
    assert sn["params"]["side_cap"] == 3 and sn["params"]["sit"] and sn["params"]["trail"] == "A"
    assert not ml.strat_wants(s0, None, N, "CALL", 5, 22, 7310.0, D, True)[0]       # الجاما 2,500 = منطقة ممنوعة
    assert ml.strat_wants(sn, None, N, "CALL", 5, 22, 7310.0, D, True)[0]            # المرجع يدخل
    monkeypatch.setattr(ml, "FLOW_LOG", log(tmp_path, [f"{D},10:28,7310,7400,7200,9000,7300\n"]))
    assert ml.strat_wants(s0, None, N, "CALL", 5, 22, 7310.0, D, True)[0]            # جاما +9,000 مع النظام
