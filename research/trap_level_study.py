"""H-TRAP «مستوى الفخ»: سعر توصية v9 الفاشلة مستوى. الأساس والأفكار المشتقة في CLAUDE.md. SPY 5د 2019–2026، قراءة فقط.
التشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python trap_level_study.py <مجلد الإخراج>"""
import os
import sys
from datetime import time as dtime

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from openrev_study import ADX_MIN, CAP, CLOSE, LADDER, LAST_ENTRY, SCORE, SL, TP, day_frame, features, load, rth_days  # noqa: E402

R, OFFS, T15 = 0.0014, (-0.0035, -0.0021, 0.0021, 0.0035), 66       # 66 = شمعة 15:00


def entries(g):
    """دخولات v9 التقريبية: i، d، px، النتيجة (win/stop/close)، شمعة الخروج j، وأبعد سعر لصالحها قبل شمعة الخروج."""
    C, H, L, sc, ax, tm = g["c"].values, g["h"].values, g["l"].values, g["score"].values, g["adx"].values, g.index.time
    open_, done, last, cnt = [], [], {}, {1: 0, -1: 0}
    for i in range(len(g)):
        still = []
        for e in open_:
            d, p = e["d"], e["px"]
            fav, adv = (H[i], L[i]) if d > 0 else (L[i], H[i])
            if d * (adv / p - 1) <= -SL:
                e.update(res="stop", j=i)
            elif d * (fav / p - 1) >= TP:
                e.update(res="win", j=i)
            elif tm[i] >= CLOSE:
                e.update(res="close", j=i)
            else:
                e["best"] = max(e["best"], fav) if d > 0 else min(e["best"], fav)
                still.append(e)
        open_ = still
        if tm[i] >= CLOSE:
            break
        if tm[i] > LAST_ENTRY or not ax[i] >= ADX_MIN or abs(sc[i]) < SCORE:
            continue
        d = 1 if sc[i] > 0 else -1
        if (open_ and open_[0]["d"] != d) or cnt[d] >= CAP or (cnt[d] and d * (C[i] / last[d] - 1) < LADDER):
            continue
        e = {"i": i, "d": d, "px": C[i], "best": C[i], "res": None, "j": None, "n": len(done)}
        last[d], cnt[d] = C[i], cnt[d] + 1
        open_.append(e)
        done.append(e)
    return done


def touch(g, Lv, d, j):
    """أول لمسة بعد شمعة الوقف j قبل 15:00: (الشمعة، ردة؟). d جهة التوصية الفاشلة. None بلا لمسة، والردة None بلا حسم."""
    H, L, C = g["h"].values, g["l"].values, g["c"].values
    up, dn = (H, L) if d > 0 else (-L, -H)
    c, lv, m = d * C, d * Lv, R * Lv
    away = False
    for k in range(j, len(H)):
        if away and k > j and up[k] >= lv:
            if k >= T15:
                return None
            if up[k] >= lv + m:
                return k, False
            if c[k] <= lv - m:
                return k, True
            for q in range(k + 1, len(H)):
                if up[q] >= lv + m:
                    return k, False
                if dn[q] <= lv - m:
                    return k, True
            return k, None
        if c[k] <= lv - m:
            away = True
    return None


def main(out):
    rows, ctl, ent = [], [], []
    for day, g in rth_days(features(load())):
        g = day_frame(g)
        E, hi, lo, sc = entries(g), g["hi"].values, g["lo"].values, g["score"].values
        H, L = g["h"].values, g["l"].values
        fails = [e for e in E if e["res"] == "stop"]
        for e in fails:
            for n, Lv in (("A", e["px"]), ("B", e["best"])):
                for o in OFFS:
                    x = touch(g, Lv * (1 + o), e["d"], e["j"])
                    if x and x[1] is not None:
                        ctl.append((day, n, x[1]))
                x = touch(g, Lv, e["d"], e["j"])
                if not x or x[1] is None:
                    continue
                k, d = x[0], e["d"]
                far = (1 - L[e["j"]:k].min() / Lv) if d > 0 else (H[e["j"]:k].max() / Lv - 1)
                rows.append({"day": day, "lv": n, "d": d, "ok": x[1], "D1": e["n"] == 0, "D2": abs(e["best"] / e["px"] - 1) <= 0.0005,
                             "D3": k - e["j"] <= 12, "D4": far >= 0.004,
                             "D5": sum(f["d"] == d and f["j"] < k and abs((f["px"] if n == "A" else f["best"]) / Lv - 1) <= 0.001 for f in fails) >= 2,
                             "D6": d * sc[k - 1] <= 0, "D7": k >= 30, "D8": abs((hi if d > 0 else lo)[e["j"]] / Lv - 1) <= 0.0005})
        for e in E:
            if e["n"] == 0:
                continue
            near = False
            for f in fails:
                if f["d"] == e["d"] and f["j"] < e["i"]:
                    gap = e["d"] * (f["best"] / e["px"] - 1)
                    broke = (H[f["j"]:e["i"] + 1].max() >= f["best"] * (1 + R)) if e["d"] > 0 else (L[f["j"]:e["i"] + 1].min() <= f["best"] * (1 - R))
                    near |= 0 <= gap < 0.0015 and not broke
            ent.append({"day": day, "near": near, "win": e["res"] == "win"})
    D, K, N = pd.DataFrame(rows), pd.DataFrame(ctl, columns=["day", "lv", "ok"]), pd.DataFrame(ent)
    D.to_csv(os.path.join(out, "trap_rows.csv"), index=False)
    cut = pd.Timestamp("2023-01-01").date()
    per = (("اكتشاف", lambda x: x[x.day < cut]), ("تأكيد", lambda x: x[x.day >= cut]))
    rng = np.random.default_rng(1)
    for n in ("A", "B"):
        for p, f in per:
            a, c = f(D[D.lv == n]), f(K[K.lv == n])
            ga, gc = a.groupby("day").ok.agg(["sum", "size"]), c.groupby("day").ok.agg(["sum", "size"])
            z = ga.join(gc, how="outer", lsuffix="a", rsuffix="c").fillna(0).values.astype(float)
            b = [(lambda s: s[0] / s[1] - s[2] / s[3])(z[rng.integers(0, len(z), len(z))].sum(0)) for _ in range(2000)]
            print(f"الأساس {n} {p}: {len(a)} لمسة في {len(ga)} يوماً، صمد {a.ok.mean():.1%} | ضابط {c.ok.mean():.1%} (n={len(c)}) | فرق {a.ok.mean() - c.ok.mean():+.1%} [{np.quantile(b, .025):+.1%}، {np.quantile(b, .975):+.1%}]")
    for n in ("A", "B"):
        for q in [f"D{i}" for i in range(1, 9)]:
            s = []
            for p, f in per:
                a = f(D[D.lv == n])
                y, x = a[a[q]], a[~a[q]]
                s.append(f"{p}: {y.ok.mean():.1%} (n={len(y)}) مقابل {x.ok.mean():.1%} = {y.ok.mean() - x.ok.mean():+.1%}")
            print(n, q, " | ".join(s))
    for p, f in per:
        a = f(N)
        print(f"D9 {p}: قرب الفخ {a[a.near].win.mean():.1%} (n={a.near.sum()}) | البقية {a[~a.near].win.mean():.1%} (n={(~a.near).sum()})")


if __name__ == "__main__":
    main(sys.argv[1])
