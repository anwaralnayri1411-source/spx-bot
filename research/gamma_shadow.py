"""ظل قواعد الجاما (H-GSHADOW، بأمر المستخدم 22/12/2026): لا يغيّر أي بوت.
يقرأ الصفقات الورقية المغلقة لكل البوتات بعد تاريخ البدء، ويصنّف كل صفقة بالقواعد الثلاث المسجّلة مسبقاً
في research/gamma_shadow_plan.md، ثم يطبع متوسط كل فئة لكل بوت. يُشغَّل يدوياً على الخادم في مراجعة الجمعة:
  /opt/spxbot/venv/bin/python research/gamma_shadow.py [START_DATE]
القراءة = آخر صف في سجل السيولة خلال 15 دقيقة قبل الدخول (net_gex_m و flip)، كما في خريطة 22/12."""
import json
import sys

import numpy as np
import pandas as pd
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
START = sys.argv[1] if len(sys.argv) > 1 else "2026-12-23"   # أول يوم خارج عينة الخريطة
GEX_CALL_MIN = 5000      # كول مع النظام: الجاما فوق +5,000 مليون
FLIP_AGAINST = 30        # ضد نقطة التحول بأكثر من 30 نقطة
FLOW = "/opt/spxbot/live/mgt-lab/spx_flow_log.csv"
SOURCES = (("A", "/opt/spxbot/live/ai-trader/ai_trader_state.json"),
           ("B", "/opt/spxbot/live/ai-trader/ai_trader_b_state.json"),
           ("Falcon", "/opt/spxbot/data/falcon/state.json"))


def classify(side, gex, flip_d):
    """يعيد (الفئة، هل في منطقة ممنوعة لو طُبّقت القواعد). flip_d = السعر − نقطة التحول."""
    d = 1 if side == "CALL" else -1
    if 0 <= gex <= GEX_CALL_MIN:
        return "منطقة 0..+5000", True
    if pd.notna(flip_d) and flip_d * d < -FLIP_AGAINST:
        return "ضد التحول >30ن", True
    with_ = (side == "CALL" and gex > GEX_CALL_MIN) or (side == "PUT" and gex < 0)
    return ("مع النظام" if with_ else "ضد النظام"), False


def load_trades():
    rows = []
    lab = pd.read_csv("/opt/spxbot/data/mgt_lab/trades.csv")
    lab = lab[(lab.sess == "rth") & lab.usd.notna() & lab.closed_at.notna()]
    lab = lab.assign(ret=(lab.usd / (lab.entry * 100)).clip(-1, 5))
    for r in lab.groupby(["t", "side"]).agg(ret=("ret", "mean"), s0=("vid", lambda v: "s0" in set(v))).reset_index().itertuples():
        rows.append(dict(src="V9" if r.s0 else "V9lab", ts=pd.Timestamp(r.t).tz_convert(NY), side=r.side, ret=r.ret))
    ls = pd.read_csv("/opt/spxbot/live/level-signals/level_signals_log.csv")
    for r in ls[pd.to_numeric(ls.exit_ret, errors="coerce").notna()].itertuples():
        rows.append(dict(src="levels", ts=pd.Timestamp(f"{r.date} {r.time}").tz_localize(NY), side=r.side, ret=float(r.exit_ret)))
    for nm, f in SOURCES:
        for c in json.load(open(f))["closed"]:
            if c.get("pnl") is None or not c.get("entry"):
                continue
            rows.append(dict(src=nm, ts=pd.Timestamp(c["time"]).tz_convert(NY), side=c["side"],
                             ret=float(c["pnl"]) / (float(c["entry"]) * 100 * int(c.get("qty") or 1))))
    d = pd.DataFrame(rows)
    return d[d.ts.dt.date >= pd.Timestamp(START).date()].reset_index(drop=True)


def main():
    fl = pd.read_csv(FLOW, dtype={"time": str})
    fl["ts"] = pd.to_datetime(fl.date + " " + fl.time).dt.tz_localize(NY)
    fl = fl.sort_values("ts")
    d = load_trades()
    out = []
    for r in d.itertuples():
        f = fl[(fl.ts <= r.ts) & (fl.ts >= r.ts - pd.Timedelta(minutes=15)) & (fl.ts.dt.date == r.ts.date())]
        if not len(f):
            continue
        x = f.iloc[-1]
        flip_d = float(x.spot - x.flip) if pd.notna(x.flip) else np.nan
        cat, blocked = classify(r.side, float(x.net_gex_m), flip_d)
        out.append(dict(src=r.src, day=str(r.ts.date()), time=r.ts.strftime("%H:%M"), side=r.side, ret=r.ret,
                        gex=round(float(x.net_gex_m)), flip_d=round(flip_d, 1) if pd.notna(flip_d) else None,
                        cat=cat, blocked=blocked))
    t = pd.DataFrame(out)
    print(f"ظل الجاما من {START}: {len(t)} صفقة بقراءة جاما من {len(d)} | أيام: {t.day.nunique() if len(t) else 0}")
    if not len(t):
        return
    agg = dict(n=("ret", "size"), avg=("ret", "mean"), win=("ret", lambda s: (s > 0).mean()))
    print("\n## حسب الفئة\n" + t.groupby("cat").agg(**agg).round(2).to_string())
    print("\n## البوت × الفئة\n" + t.groupby(["src", "cat"]).agg(**agg).round(2).to_string())
    kept = t[~t.blocked]
    print(f"\nكل الصفقات: متوسط {t.ret.mean():+.0%} | بعد حذف المنطقتين الممنوعتين: {kept.ret.mean():+.0%} (n={len(kept)})")
    t.to_csv("/tmp/gamma_shadow_rows.csv", index=False)


if __name__ == "__main__":
    main()
