"""H-V9BE (رفع الوقف إلى الدخول) وH-V9PROBE (أول توصية كاشف لليوم). الشروط في CLAUDE.md. يعمل على الخادم، قراءة فقط.
التشغيل: python research/v9_be_probe.py <مجلد الإخراج>"""
import json
import os
import sys
from datetime import date, datetime, timedelta, time as dtime

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from v9_flip_replay import DATA, NY, fetch, occ  # noqa: E402

START, LAST, MID, SLIP, MIN1 = "2026-11-13", "2026-12-09", "2026-11-27", 0.10, timedelta(minutes=1)


def at(day, hm):
    return datetime.combine(date.fromisoformat(day), dtime.fromisoformat(hm), NY)


def stop_be(g, lvl):
    return 1.0 if g >= lvl else 0.4


def stop_ramp(g):
    return min(1.0, 0.4 + 2 * max(g, 0))


def raise_stop(b, e, t, ex, fn, slip=SLIP):
    """نتيجة الصفقة بوقف مرفوع قبل الخروج المسجّل؛ وإلا النتيجة الحقيقية. fn(أعلى ربح) → الوقف كنسبة من الدخول."""
    E, peak = e["entry"], 0.0
    for ts, r in b[(b.index >= t) & (b.index + MIN1 < ex)].iterrows():
        bid = r.c - slip
        sl = fn(peak)
        if sl > 0.4 and bid <= E * sl:
            return (bid - E) * 100, True
        peak = max(peak, bid / E - 1)
    return e["usd"], False


def edges(side, K, S0, spx, t, ex):
    """(L1، L2) كل منهما (دعم، مقاومة)."""
    a, p = spx[spx.index + MIN1 <= ex], spx[(spx.index >= t) & (spx.index + MIN1 <= ex)]
    p = p if len(p) else a.iloc[-1:]
    if side == "CALL":
        return (float(a.Low.min()), K), (float(p.Low.min()), S0)
    return (K, float(a.High.max())), (S0, float(p.High.max()))


def range_trades(lo, hi, spx, B, day, ex):
    """صفقات الأطراف السريعة بعد خروج الكاشف."""
    out, free = [], ex
    for ts, r in spx[spx.index >= ex].iterrows():
        now, c = ts + MIN1, float(r.Close)
        if c <= lo - 5 or c >= hi + 5 or len(out) >= 4 or now.time() > dtime(15, 0):
            break
        if now < free:
            continue
        side = "PUT" if c >= hi - 3 else "CALL" if c <= lo + 3 else None
        if not side:
            continue
        sg, cand = (1 if side == "CALL" else -1), []
        for k in range(0, 27):
            K = round(c / 5) * 5 + sg * 5 * k
            b = B.get(occ(day, side, K))
            if (K - c) * sg <= 0 or b is None or now not in b.index:
                continue
            cand.append((abs(float(b.c[now]) + SLIP - 5), K))
        if not cand or min(cand)[0] > 1:
            continue
        K = min(cand)[1]
        b = B[occ(day, side, K)]
        E, usd, why, last, end = float(b.c[now]) + SLIP, None, "", None, now + MIN1
        for t2, q in b[b.index > now].iterrows():
            bid, end = q.c - SLIP, t2 + MIN1
            last = bid
            if bid >= 1.3 * E or bid <= 0.7 * E or end >= now + timedelta(minutes=31) or end.time() >= dtime(15, 55):
                usd = (bid - E) * 100
                why = "هدف" if bid >= 1.3 * E else "وقف" if bid <= 0.7 * E else "وقت"
                break
        if usd is None:
            usd, why = ((last if last is not None else E - 2 * SLIP) - E) * 100, "وقت"
        out.append({"day": str(day), "t": now, "side": side, "K": K, "S": c, "E": E, "usd": usd, "why": why})
        free = end
    return out


def spx_minutes():
    import yfinance as yf
    parts, d = [], date.fromisoformat(START)
    while d <= date.fromisoformat(LAST):
        x = yf.Ticker("^GSPC").history(start=d.isoformat(), end=(d + timedelta(days=6)).isoformat(), interval="1m")
        if len(x):
            parts.append(x[["Open", "High", "Low", "Close"]])
        d += timedelta(days=6)
    x = pd.concat(parts)
    x.index = x.index.tz_convert(NY)
    return x[~x.index.duplicated()].sort_index().between_time("09:30", "15:59")


def line(n, d):
    print(f"{n} | صافي {d.sum():+.0f} | أسوأ يوم {d.min():+.0f} | قبل 27/11 {d[d.index < MID].sum():+.0f} ومنه {d[d.index >= MID].sum():+.0f}")


def main(out):
    st = json.load(open(os.path.join(DATA, "mgt_lab", "state.json"), encoding="utf-8"))
    T = sorted((e for e in next(v for v in st["strat"] if v["vid"] == "s0")["closed"] if START <= e["tdate"] <= LAST), key=lambda e: e["t"])
    X = spx_minutes()
    print("صفقات", len(T), "مسجّل", sum(e["usd"] for e in T), "| أيام SPX", len(set(X.index.date)))
    rows, probes, R1, R2 = [], [], [], []
    for day in sorted({e["tdate"] for e in T}):
        g, d = [e for e in T if e["tdate"] == day], date.fromisoformat(day)
        spx = X[X.index.date == d]
        a, z = int(spx.Low.min() // 5 * 5) - 130, int(spx.High.max() // 5 * 5) + 135
        B = fetch({occ(d, s, k) for k in range(a, z, 5) for s in ("CALL", "PUT")} | {occ(d, e["side"], e["strike"]) for e in g}, d)
        for e in g:
            b, t, ex = B.get(occ(d, e["side"], e["strike"])), datetime.fromisoformat(e["t"]).astimezone(NY), at(day, e["exit_t"])
            row = {"day": day, "t": e["t"][11:16], "side": e["side"], "usd": e["usd"], "bars": b is not None}
            for n, f, s in (("BE30", lambda x: stop_be(x, .3), SLIP), ("RAMP30", stop_ramp, SLIP), ("BE50", lambda x: stop_be(x, .5), SLIP),
                            ("BE30_05", lambda x: stop_be(x, .3), .05), ("RAMP30_05", stop_ramp, .05), ("BE50_05", lambda x: stop_be(x, .5), .05)):
                row[n], row[n + "_hit"] = raise_stop(b, e, t, ex, f, s) if b is not None else (e["usd"], False)
            rows.append(row)
        p = g[0]
        t, ex = datetime.fromisoformat(p["t"]).astimezone(NY), at(day, p["exit_t"])
        rest = [e for e in g[1:] if e["t"][11:16] >= p["exit_t"]]
        rec = {"day": day, "side": p["side"], "probe": p["usd"], "exit": p["exit_t"], "before": sum(e["usd"] for e in g[1:] if e not in rest), "rest_n": len(rest), "rest": sum(e["usd"] for e in rest), "s0": sum(e["usd"] for e in g), "L1": 0.0, "L2": 0.0}
        if p["usd"] < 0:
            for n, (lo, hi), R in zip(("L1", "L2"), edges(p["side"], p["strike"], p["S"], spx, t, ex), (R1, R2)):
                x = range_trades(lo, hi, spx, B, d, ex)
                R += x
                rec[n], rec[n + "_n"], rec[n + "_rng"] = sum(r["usd"] for r in x), len(x), f"{lo:.0f}-{hi:.0f}"
        probes.append(rec)
    D = pd.DataFrame(rows)
    D.to_csv(os.path.join(out, "v9_be_trades.csv"), index=False)
    print("بلا شموع", (~D.bars).sum())
    line("s0 المسجّلة", D.groupby("day").usd.sum())
    for n in ("BE30", "RAMP30", "BE50", "BE30_05", "RAMP30_05", "BE50_05"):
        line(n, D.groupby("day")[n].sum())
        h = D[D[n + "_hit"]]
        l, w = h[h.usd < 0], h[h.usd > 0]
        print(f"   أُنقذت {len(l)} خاسرة ({(l[n] - l.usd).sum():+.0f}) | قُطعت {len(w)} رابحة ({(w[n] - w.usd).sum():+.0f})")
    P = pd.DataFrame(probes)
    print(P.round(0).to_string())
    for n, g in (("كاشف رابح", P[P.probe > 0]), ("كاشف خاسر", P[P.probe < 0])):
        print(f"{n}: أيام {len(g)} | بعده {g.rest_n.sum()} صفقة {g.rest.sum():+.0f} | قبل إغلاقه {g.before.sum():+.0f}")
    P = P.set_index("day")
    line("s0", P.s0)
    stop = P.probe + P.rest.where(P.probe > 0, 0)
    line("الكاشف ثم توقف إن خسر (بلا أطراف)", stop)
    for n, R in (("L1", R1), ("L2", R2)):
        r = pd.DataFrame(R)
        if len(r):
            print(f"{n} أطراف: {len(r)} صفقة {r.usd.sum():+.0f} رابحة {(r.usd > 0).mean():.0%} | {r.why.value_counts().to_dict()}")
            r.to_csv(os.path.join(out, f"v9_probe_{n}.csv"), index=False)
        line(f"النظام كاملاً {n}", stop + P[n])


if __name__ == "__main__":
    main(sys.argv[1])
