#!/usr/bin/env python3
"""H-BLEARN البند 5: إعادة تقييم دروس B الحالية لمرة واحدة (مسجّل في CLAUDE.md 3/12/2026).

- «أيده» يبقى فقط لأيام فيها صفقات لـB.
- كل يوم منذ ولادة الدرس لم يشترِ فيه B: إن استُشهد بالدرس في قرار انتظار وتحرك SPY ≥0.5% خلال 60د بعده ← «فوّت فرصة».
- ثم تُطبَّق قاعدة الحذف والحالة الجديدة. يحفظ نسخة احتياطية قبل الكتابة.
تشغيل: python research/blearn_regrade.py [--write]
"""
import json
import os
import pickle
import shutil
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ai_trader as at  # noqa: E402
import trade_memory as tm  # noqa: E402


def regrade(mem, log, closed, bars):
    trade_days = {c["time"][:10] for c in closed}
    buy_days = set(log[log["action"] == "شراء"]["time"].str[:10]) | trade_days
    days = sorted(set(log["time"].str[:10]))
    rows = []
    for x in mem["lessons"]:
        before = (len(x["seen"]), len(x["against"]), len(x.get("missed", [])), at.lesson_status(x))
        x["seen"] = [d for d in x["seen"] if d in trade_days]
        x.setdefault("missed", [])
        for d in days:
            if d < x["born"] or d in buy_days or d in x["missed"] or d in x["against"]:
                continue
            waits = [(t, ids) for t, ids in at.waits_from_log(log, d) if x["id"] in ids]
            mv = at.missed_moves(bars.get(d), waits).get(x["id"], 0.0)
            if mv >= at.MISS_PCT:
                x["missed"].append(d)
        rows.append((x["id"], before, (len(x["seen"]), len(x["against"]), len(x["missed"]), at.lesson_status(x))))
    keep = [x for x in mem["lessons"] if not (at._neg(x) >= 2 and at._neg(x) >= len(x["seen"]))]
    gone = [x["id"] for x in mem["lessons"] if x not in keep]
    mem["lessons"] = keep
    return rows, gone


def main(argv):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    mpath = os.path.join(root, "ai_trader_b_memory.json")
    mem = json.load(open(mpath, encoding="utf-8"))
    log = pd.read_csv(os.path.join(root, "ai_trader_b_log.csv"), dtype=str, keep_default_na=False)
    closed = json.load(open(os.path.join(root, "ai_trader_b_state.json"), encoding="utf-8"))["closed"]
    bars = pickle.load(open(tm.BARS, "rb"))
    rows, gone = regrade(mem, log, closed, bars)
    print("الدرس | قبل (أيده، ضده، فائتة، الحالة) | بعد")
    for i, b, a in rows:
        print(i, "|", b, "|", a)
    print("حُذف:", gone or "لا شيء")
    if "--write" in argv:
        shutil.copy(mpath, mpath + ".before_blearn")
        json.dump(mem, open(mpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("كُتبت الذاكرة؛ النسخة السابقة:", mpath + ".before_blearn")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
