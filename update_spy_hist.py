#!/usr/bin/env python3
"""يُلحق بـSPXBOT_DATA/spy_5m.csv.gz شموع SPY 5د (SIP) للأيام المكتملة الناقصة. يومياً بعد الإغلاق (مهمة spy_hist).

سبب الإضافة (13/12/2026): B لاحظ أن تاريخ backtest/similar/daytype متوقف عند 27/11 (كان يُحدَّث يدوياً).
"""
import gzip
import os
import shutil
import urllib.parse
from datetime import datetime, timedelta, timezone

import pandas as pd

PATH = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "spy_5m.csv.gz")


def fetch(start, end, get=None):
    import live_quotes as lq
    get = get or lq._get
    rows, page = [], None
    while True:
        q = {"timeframe": "5Min", "start": start, "end": end, "feed": "sip", "limit": 10000, "adjustment": "raw"}
        if page:
            q["page_token"] = page
        j = get(f"{lq.DATA}/v2/stocks/SPY/bars?{urllib.parse.urlencode(q)}")
        rows += j.get("bars") or []
        page = j.get("next_page_token")
        if not page:
            return rows


def main(path=PATH, get=None, now=None):
    now = now or datetime.now(timezone.utc)
    old = pd.read_csv(path)
    last = pd.Timestamp(old["t"].iloc[-1])
    start = (last + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = (now - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if start >= end:
        print("لا جديد.")
        return 0
    rows = fetch(start, end, get)
    if not rows:
        print("لا شموع جديدة.")
        return 0
    new = pd.DataFrame([{"t": pd.Timestamp(r["t"]).strftime("%Y-%m-%dT%H:%M:%SZ"), "o": r["o"], "h": r["h"], "l": r["l"],
                         "c": r["c"], "v": float(r.get("v", 0))} for r in rows])
    new = new[new["t"] > old["t"].iloc[-1]]
    tmp = path + ".tmp"
    with gzip.open(tmp, "wt", newline="") as f:
        pd.concat([old, new]).to_csv(f, index=False)
    shutil.move(tmp, path)
    print(f"أُضيفت {len(new)} شمعة حتى {new['t'].iloc[-1]}.")
    return len(new)


if __name__ == "__main__":
    main()
