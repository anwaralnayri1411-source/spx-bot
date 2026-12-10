"""H-V9FAILLVL: سعر انعكاس التوصية الفاشلة مستوى، والدخول عكسها عند إعادة لمسه. الشروط في CLAUDE.md. يعمل على الخادم، قراءة فقط."""
import json
import os
import sys
from datetime import date, datetime, timedelta, time as dtime

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from v9_be_probe import DATA, LAST, MIN1, NY, SLIP, START, at, fetch, line, occ, spx_minutes  # noqa: E402


def touches(L, sg, spx, ex):
    """إغلاقات تلمس المستوى بعد ابتعاد 10. sg=+1: مقاومة (كول فاشل)، −1: دعم. تنتهي عند الكسر."""
    away = False
    for ts, r in spx[spx.index >= ex].iterrows():
        g = (L - float(r.Close)) * sg            # موجب = السعر في الجهة الصحيحة من المستوى
        if g <= -5:
            return
        if g >= 10:
            away = True
        elif g <= 3 and away:
            away = False
            yield ts + MIN1, float(r.Close)


def play(b, now, mode):
    E, peak = float(b.c[now]) + SLIP, 0.0
    bid, end = E - 2 * SLIP, now + MIN1
    for t2, q in b[b.index > now].iterrows():
        bid, end = q.c - SLIP, t2 + MIN1
        if mode == "fast":
            if bid >= 1.3 * E or bid <= 0.7 * E or end >= now + timedelta(minutes=31):
                break
        elif bid >= 2 * E or bid <= 0.4 * E or (peak >= .3 and bid <= E):
            break
        peak = max(peak, bid / E - 1)
        if end.time() >= dtime(15, 55):
            break
    return E, (bid - E) * 100, end


def level_trades(L, fail, spx, B, day, ex, mode):
    sg, out, free = (1 if fail == "CALL" else -1), [], ex
    side = "PUT" if fail == "CALL" else "CALL"
    for now, c in touches(L, sg, spx, ex):
        if len(out) >= 4 or now.time() > dtime(15, 0):
            break
        if now < free:
            continue
        cand = []
        for k in range(0, 27):
            K = round(c / 5) * 5 - sg * 5 * k
            b = B.get(occ(day, side, K))
            if (c - K) * sg > 0 and b is not None and now in b.index:
                cand.append((abs(float(b.c[now]) + SLIP - 5), K))
        if not cand or min(cand)[0] > 1:
            print("بلا عقد", now)
            continue
        K = min(cand)[1]
        E, usd, free = play(B[occ(day, side, K)], now, mode)
        out.append({"day": str(day), "t": now.strftime("%H:%M"), "side": side, "K": K, "L": round(L, 1), "E": round(E, 2), "exit": free.strftime("%H:%M"), "usd": round(usd)})
    return out


def holds(L, sg, spx, ex):
    """أول لمسة: True ارتد 10 أولاً، False اخترق 10، None بلا لمسة أو بلا حسم."""
    x = next(touches(L, sg, spx, ex), None)
    if x is None:
        return None
    for _, r in spx[spx.index >= x[0]].iterrows():
        thr, rej = (r.High >= L + 10, r.Low <= L - 10) if sg == 1 else (r.Low <= L - 10, r.High >= L + 10)
        if thr:
            return False
        if rej:
            return True
    return None


def main():
    st = json.load(open(os.path.join(DATA, "mgt_lab", "state.json"), encoding="utf-8"))
    T = sorted((e for e in next(v for v in st["strat"] if v["vid"] == "s0")["closed"] if START <= e["tdate"] <= LAST), key=lambda e: e["t"])
    X = spx_minutes()
    R, P, H = {}, [], {}
    for day in sorted({e["tdate"] for e in T}):
        g, d = [e for e in T if e["tdate"] == day], date.fromisoformat(day)
        spx = X[X.index.date == d]

        def lv(e):
            t, ex, sg = datetime.fromisoformat(e["t"]).astimezone(NY), at(day, e["exit_t"]), 1 if e["side"] == "CALL" else -1
            p = spx[(spx.index >= t) & (spx.index + MIN1 <= ex)]
            far = (float(p.High.max()) if sg == 1 else float(p.Low.min())) if len(p) else e["S"]
            return e["S"], (max if sg == 1 else min)(far, e["S"]), ex, sg
        for e in g:
            if e["usd"] < 0:
                A, Bv, ex, sg = lv(e)
                for n, L in (("A", A), ("B", Bv)):
                    for o in (0, -25, -15, 15, 25):
                        H.setdefault((n, o), []).append((day, e["side"], holds(L + o, sg, spx, ex)))
        p = g[0]
        rest = sum(e["usd"] for e in g[1:] if e["t"][11:16] >= p["exit_t"])
        rec = {"day": day, "side": p["side"], "probe": p["usd"], "s0": sum(e["usd"] for e in g), "rest": rest}
        if p["usd"] < 0:
            a, z = int(spx.Low.min() // 5 * 5) - 130, int(spx.High.max() // 5 * 5) + 135
            B = fetch({occ(d, "PUT" if p["side"] == "CALL" else "CALL", k) for k in range(a, z, 5)}, d)
            A, Bv, ex, sg = lv(p)
            rec.update(A=round(A), B=round(Bv), exit=p["exit_t"])
            for n, L in (("A", A), ("B", Bv)):
                for m in ("fast", "v9be"):
                    x = level_trades(L, p["side"], spx, B, d, ex, m)
                    R.setdefault((n, m), []).extend(x)
                    rec[f"{n}_{m}"] = sum(r["usd"] for r in x)
        P.append(rec)
    P = pd.DataFrame(P).set_index("day")
    print(P.round(0).to_string())
    line("s0", P.s0)
    base = P.s0 - P.rest.where(P.probe < 0, 0)
    line("s0 وتوقف بعد خسارة الأولى (بلا مستوى)", base)
    for (n, m), x in R.items():
        r = pd.DataFrame(x)
        print(f"== {n} {m}: {len(r)} صفقة {r.usd.sum() if len(r) else 0:+.0f} رابحة {(r.usd > 0).sum() if len(r) else 0}")
        if len(r):
            print(r.to_string(index=False))
        line("   المجموع", base + P[f"{n}_{m}"].fillna(0))
    for n in ("A", "B"):
        def s(v):
            v = [y for _, _, y in v if y is not None]
            return sum(v), len(v)
        k, m = s(H[(n, 0)])
        c = [s(H[(n, o)]) for o in (-25, -15, 15, 25)]
        print(f"قوة {n}: صمد {k}/{m} = {k / max(m, 1):.0%} | وهمية {sum(a for a, _ in c)}/{sum(b for _, b in c)} = {sum(a for a, _ in c) / max(1, sum(b for _, b in c)):.0%} | كل إزاحة {c}")


if __name__ == "__main__":
    main()
