"""H-V9FAILLVL، التوسيع الاستكشافي: أول لمسة لمستوى كل صفقة s0 فاشلة. الشروط في CLAUDE.md. قراءة فقط."""
import json
import os
import random
import sys
from datetime import date, datetime, time as dtime

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from v9_be_probe import DATA, LAST, MIN1, MID, NY, SLIP, START, at, fetch, occ, spx_minutes  # noqa: E402
from v9_fail_level import holds, play, touches  # noqa: E402


def play_idx(b, now, L, sg, spx):
    E = float(b.c[now]) + SLIP
    bid, end = E - 2 * SLIP, now + MIN1
    for ts, r in spx[spx.index > now].iterrows():
        end, c = ts + MIN1, float(r.Close)
        x = b[b.index <= ts]
        bid = float(x.c.iloc[-1]) - SLIP
        if (L - c) * sg >= 10 or (L - c) * sg <= -10 or end.time() >= dtime(15, 55):
            break
    return E, (bid - E) * 100, end


st = json.load(open(os.path.join(DATA, "mgt_lab", "state.json"), encoding="utf-8"))
T = sorted((e for e in next(v for v in st["strat"] if v["vid"] == "s0")["closed"] if START <= e["tdate"] <= LAST), key=lambda e: e["t"])
X, R, H = spx_minutes(), {}, {}
for day in sorted({e["tdate"] for e in T}):
    d = date.fromisoformat(day)
    spx = X[X.index.date == d]
    ev = {"A": [], "B": []}
    for e in (e for e in T if e["tdate"] == day and e["usd"] < 0):
        t, ex, sg = datetime.fromisoformat(e["t"]).astimezone(NY), at(day, e["exit_t"]), 1 if e["side"] == "CALL" else -1
        p = spx[(spx.index >= t) & (spx.index + MIN1 <= ex)]
        far = (float(p.High.max()) if sg == 1 else float(p.Low.min())) if len(p) else e["S"]
        for n, L in (("A", e["S"]), ("B", (max if sg == 1 else min)(far, e["S"]))):
            for o in (0, -25, -15, 15, 25):
                H.setdefault((n, o != 0), []).append((day, holds(L + o, sg, spx, ex)))
            x = next(touches(L, sg, spx, ex), None)
            if x and x[0].time() <= dtime(15, 0):
                ev[n].append((x[0], x[1], L, sg))
    if not ev["A"] and not ev["B"]:
        continue
    a, z = int(spx.Low.min() // 5 * 5) - 130, int(spx.High.max() // 5 * 5) + 135
    B = fetch({occ(d, s, k) for k in range(a, z, 5) for s in ("CALL", "PUT")}, d)
    for n in ev:
        for m in ("idx", "fast"):
            free = None
            for now, c, L, sg in sorted(ev[n]):
                if free and now < free:
                    continue
                side, cand = "PUT" if sg == 1 else "CALL", []
                for k in range(0, 27):
                    K = round(c / 5) * 5 - sg * 5 * k
                    b = B.get(occ(d, side, K))
                    if (c - K) * sg > 0 and b is not None and now in b.index:
                        cand.append((abs(float(b.c[now]) + SLIP - 5), K))
                if not cand or min(cand)[0] > 1:
                    print("بلا عقد", n, now)
                    continue
                b = B[occ(d, side, min(cand)[1])]
                E, usd, free = play_idx(b, now, L, sg, spx) if m == "idx" else play(b, now, "fast")
                R.setdefault((n, m), []).append({"day": day, "t": now.strftime("%H:%M"), "side": side, "L": round(L), "E": round(E, 2), "exit": free.strftime("%H:%M"), "usd": round(usd)})
for k, x in R.items():
    r = pd.DataFrame(x)
    g = r.groupby("day").usd.sum()
    print(f"{k}: {len(r)} صفقة في {len(g)} يوماً | {r.usd.sum():+.0f} | رابحة {(r.usd > 0).mean():.0%} | ربح {r.usd[r.usd > 0].mean():+.0f} خسارة {r.usd[r.usd <= 0].mean():+.0f} | دون أفضل يوم {g.sum() - g.max():+.0f} | أسوأ {g.min():+.0f} | نصفان {g[g.index < MID].sum():+.0f} {g[g.index >= MID].sum():+.0f}")
    if k[1] == "idx":
        print(r.to_string(index=False))
random.seed(1)
for n in ("A", "B"):
    ds = sorted({a for a, _ in H[(n, False)]})
    q = {f: {d: [y for a, y in H[(n, f)] if a == d and y is not None] for d in ds} for f in (False, True)}

    def diff(s):
        a, c = ([y for d in s for y in q[f][d]] for f in (False, True))
        return sum(a) / len(a) - sum(c) / len(c) if a and c else 0
    b = sorted(diff(random.choices(ds, k=len(ds))) for _ in range(5000))
    print(n, f"أيام {sum(bool(v) for v in q[False].values())} فرق الصمود {diff(ds):+.0%} فاصل 95% {b[125]:+.0%} إلى {b[4875]:+.0%}")
