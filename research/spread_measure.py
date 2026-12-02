#!/usr/bin/env python3
"""قياس فروق عقود PUT الفعلية (عرض/طلب من Alpaca indicative) لعقود 0.85–0.98×S، الانتهاء الشهري بين 30 و50 يوماً.
يُستخدم لتحديد كلفة H-PCS2 قبل الحكم. قراءة فقط.

تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/spread_measure.py
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sip  # noqa: E402

H = {"APCA-API-KEY-ID": os.getenv("ALPACA_KEY", "").strip(), "APCA-API-SECRET-KEY": os.getenv("ALPACA_SECRET", "").strip()}
OUT = os.path.join(HERE, "spread_measure.md")


def get(url, q):
    for a in range(5):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(url + "?" + urllib.parse.urlencode(q), headers=H), timeout=30).read())
        except Exception:  # noqa: BLE001
            time.sleep(3 * (a + 1))
    return {}


def last_px(syms):
    out = {}
    for i in range(0, len(syms), 100):
        j = get("https://data.alpaca.markets/v2/stocks/snapshots", {"symbols": ",".join(syms[i:i + 100]), "feed": "iex"})
        for s, v in j.items():
            b = (v or {}).get("dailyBar") or {}
            if b.get("c"):
                out[s] = float(b["c"])
    return out


def main():
    import pcs_shadow as ps
    exp = ps.expiry(date.today())
    syms = ["QQQ", "IWM", "DIA", "SPY"] + [s for s in sip.universe() if s not in sip.ETF]
    P = last_px(syms)
    rows = []
    for s in syms:
        S = P.get(s)
        if not S:
            continue
        q = {"feed": "indicative", "type": "put", "expiration_date": exp.isoformat(), "limit": 1000,
             "strike_price_gte": f"{0.85 * S:.2f}", "strike_price_lte": f"{0.98 * S:.2f}"}
        j = get(f"https://data.alpaca.markets/v1beta1/options/snapshots/{s}", q)
        for o, v in (j.get("snapshots") or {}).items():
            lq = v.get("latestQuote") or {}
            a, b = lq.get("ap") or 0, lq.get("bp") or 0
            if a > 0 and b > 0 and a >= b:
                m = (a + b) / 2
                rows.append({"sym": s, "occ": o, "k": int(o[-8:]) / 1000, "S": S, "mid": m, "hs": (a - b) / 2 / m})
        time.sleep(0.3)
    R = pd.DataFrame(rows)
    R.to_csv(os.path.join(sip.DATA, "spread_measure.csv"), index=False)
    g = R.groupby("sym").agg(n=("hs", "size"), hs_med=("hs", "median"), mid_med=("mid", "median"))
    L = [f"# فروق عقود PUT (indicative، {date.today()}، انتهاء {exp})", "",
         f"- صناديق المؤشرات: {', '.join(f'{s} {g.hs_med.get(s, float('nan')):.2%}' for s in ('QQQ', 'IWM', 'DIA', 'SPY'))}",
         f"- الأسهم ({int((~g.index.isin(['QQQ','IWM','DIA','SPY'])).sum())}): وسيط نصف الفرق {g[~g.index.isin(['QQQ','IWM','DIA','SPY'])].hs_med.median():.2%}، "
         f"الربع الأدنى {g[~g.index.isin(['QQQ','IWM','DIA','SPY'])].hs_med.quantile(0.25):.2%}، الأعلى {g[~g.index.isin(['QQQ','IWM','DIA','SPY'])].hs_med.quantile(0.75):.2%}", "",
         "| الرمز | عقود | وسيط نصف الفرق | وسيط السعر |", "|---|---|---|---|"]
    for s, r in g.sort_values("hs_med").iterrows():
        L.append(f"| {s} | {int(r.n)} | {r.hs_med:.2%} | {r.mid_med:.2f} |")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L[:5]))


if __name__ == "__main__":
    main()
