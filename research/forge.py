#!/usr/bin/env python3
"""H-FORGE (مسجّل مسبقاً في CLAUDE.md 1/12/2026): بحث شامل عن استراتيجية SPX لها أفضلية على سنوات. قراءة فقط.

شموع SPY 5د 2019→2026 محوّلة إلى نقاط SPX بمستوى 7,000. خمس عائلات (اتجاه v9، كسر نطاق 30د، عكس فخ الافتتاح،
الارتداد في الاتجاه، ودمج بالوقت). تدريب 2019–2023، تحقق 2024، اختبار 2025→ مرة واحدة على المختار.
تشغيل (الخادم): SPXBOT_DATA=/opt/spxbot/data python research/forge.py
"""
import itertools
import os
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import levels_study as ls  # noqa: E402

OUT = os.path.join(HERE, os.getenv("FORGE_OUT", "forge_results.md"))
LEVEL = 7000.0
COST, THETA = float(os.getenv("FORGE_COST", 1.0)), float(os.getenv("FORGE_THETA", 2.0))                 # نقطة لكل صفقة، ونقطتان لكل ساعة احتفاظ
TRAIN_END, VAL_END = "2023-12-31", "2024-12-31"
MIN_TRADES = 150
M = lambda h, m: h * 60 + m  # noqa: E731


# ---------------------------------------------------------------- الميزات
def ema(x, n=20):
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def tf_votes(d, rule):
    """صوت EMA20 على إطار rule، متاح عند نهاية الشمعة فقط، مُسقَط على نهايات شموع 5د."""
    s = d.set_index("t")["c"].resample(rule, label="left", closed="left").last().dropna()
    e = s.ewm(span=20, adjust=False).mean()
    up = (s > e) & (e > e.shift(3))
    dn = (s < e) & (e < e.shift(3))
    v = pd.DataFrame({"end": s.index + pd.Timedelta(rule), "v": up.astype(int) - dn.astype(int)})
    left = pd.DataFrame({"end": d["t"] + pd.Timedelta("5min")})
    return pd.merge_asof(left, v, on="end", direction="backward")["v"].fillna(0).to_numpy()


def adx(h, l, c, n=14):
    up, dn = np.diff(h, prepend=h[0]), -np.diff(l, prepend=l[0])
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    ndm = np.where((dn > up) & (dn > 0), dn, 0.0)
    pc = np.roll(c, 1); pc[0] = c[0]
    tr = np.maximum.reduce([h - l, np.abs(h - pc), np.abs(l - pc)])
    w = lambda x: pd.Series(x).ewm(alpha=1 / n, adjust=False).mean().to_numpy()  # noqa: E731
    atr = w(tr)
    pdi, ndi = 100 * w(pdm) / atr, 100 * w(ndm) / atr
    dx = 100 * np.abs(pdi - ndi) / np.where(pdi + ndi == 0, np.nan, pdi + ndi)
    return pd.Series(dx).ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def build_days():
    d = ls.load(ls.DATA)
    keep = []
    for day, g in d.groupby(d["t"].dt.date):
        g, half = ls.trim_half_day(g)
        if not half and len(g) >= 75:
            keep.append(g)
    d = pd.concat(keep).reset_index(drop=True)
    d["e5"] = ema(d["c"].to_numpy())
    e = d["e5"].to_numpy()
    c = d["c"].to_numpy()
    m5 = np.where((c > e) & (e > np.roll(e, 3)), 1, np.where((c < e) & (e < np.roll(e, 3)), -1, 0))
    d["m5"], d["m15"], d["m30"] = m5, tf_votes(d, "15min"), tf_votes(d, "30min")
    d["adx"] = adx(d["h"].to_numpy(), d["l"].to_numpy(), c)
    days = []
    for day, g in d.groupby(d["t"].dt.date):
        o, h, l, c, v = (g[k].to_numpy(float) for k in ("o", "h", "l", "c", "v"))
        tp = (h + l + c) / 3
        vw = np.cumsum(tp * v) / np.maximum(np.cumsum(v), 1)
        O = o[0]
        sess = np.sign(np.sign(c - O) + np.sign(c - vw))
        f = LEVEL / O
        days.append({"day": str(day), "end": (g["t"].dt.hour * 60 + g["t"].dt.minute).to_numpy() + 5,
                     "o": o * f, "h": h * f, "l": l * f, "c": c * f, "vw": vw * f, "e5": g["e5"].to_numpy() * f,
                     "score": g["m5"].to_numpy() + g["m15"].to_numpy() + g["m30"].to_numpy() + sess,
                     "m30": g["m30"].to_numpy(), "adx": g["adx"].to_numpy(), "O": O * f, "f": f, "v": v})
    return days


# ---------------------------------------------------------------- المحرك
class Pos:
    __slots__ = ("d", "px", "i", "stop", "tgt", "trail", "best", "texit", "fam")

    def __init__(self, d, px, i, stop, tgt, trail=None, texit=M(15, 55), fam=""):
        self.d, self.px, self.i, self.stop, self.tgt, self.trail, self.best, self.texit, self.fam = \
            d, px, i, stop, tgt, trail, px, texit, fam


def step_exit(p, D, j):
    """يرجع سعر الخروج أو None. الوقف أولاً."""
    h, l, c = D["h"][j], D["l"][j], D["c"][j]
    if p.d > 0:
        if l <= p.stop:
            return min(p.stop, D["o"][j])
        if p.tgt is not None and h >= p.tgt:
            return max(p.tgt, D["o"][j])
        if p.trail:
            p.best = max(p.best, h)
            p.stop = max(p.stop, p.best - p.trail)
    else:
        if h >= p.stop:
            return max(p.stop, D["o"][j])
        if p.tgt is not None and l <= p.tgt:
            return min(p.tgt, D["o"][j])
        if p.trail:
            p.best = min(p.best, l)
            p.stop = min(p.stop, p.best + p.trail)
    if D["end"][j] >= p.texit or j == len(D["c"]) - 1:
        return c
    return None


def run_day(D, rules):
    """rules: قائمة دوال entry(D, i, ctx) ترجع Pos أو None، بالترتيب (الأولوية للأول). يرجع [(نقاط صافية، عائلة)]."""
    out, pos, ctx = [], None, {"n": {}, "dirs": set(), "last_exit": -1}
    for i in range(len(D["c"])):
        if pos is not None and i > pos.i:
            x = step_exit(pos, D, i)
            if x is not None:
                pts = pos.d * (x - pos.px)
                hrs = (D["end"][i] - D["end"][pos.i]) / 60
                out.append((pts - COST - THETA * hrs, pos.fam))
                pos, ctx["last_exit"] = None, i
        if pos is None and D["end"][i] < M(15, 50):
            for r in rules:
                p = r(D, i, ctx)
                if p is not None:
                    pos = p
                    ctx["n"][p.fam] = ctx["n"].get(p.fam, 0) + 1
                    break
    return out


# ---------------------------------------------------------------- العائلات
def mk_exit(d, px, ex, i, fam, risk=None, texit=M(15, 55)):
    sl, tp, tr = ex
    stop = px - d * sl
    tgt = None if tp is None else px + d * tp
    return Pos(d, px, i, stop, tgt, tr, texit, fam)


def f1(k, amin, win, maxd, ex, fam="F1"):
    def r(D, i, ctx):
        if not (win[0] <= D["end"][i] <= win[1]) or ctx["n"].get(fam, 0) >= maxd or D["adx"][i] < amin:
            return None
        s = D["score"][i]
        d = 1 if s >= k else (-1 if s <= -k else 0)
        return mk_exit(d, D["c"][i], ex, i, fam) if d else None
    return r


def f2(agree, last, stopk, tgtk, fam="F2"):
    def r(D, i, ctx):
        if D["end"][i] <= M(10, 0) or D["end"][i] > last:
            return None
        hi, lo = D["h"][:6].max(), D["l"][:6].min()
        c, pc = D["c"][i], D["c"][i - 1]
        d = 1 if (c > hi and pc <= hi) else (-1 if (c < lo and pc >= lo) else 0)
        if not d or d in ctx["dirs"] or (agree and d * D["score"][i] < 2):
            return None
        ctx["dirs"].add(d)
        stop = {"mid": (hi + lo) / 2, "edge": lo if d > 0 else hi, "fix": c - d * 14}[stopk]
        R = abs(c - stop)
        if R < 2:
            return None
        tgt = {"1R": c + d * R, "2R": c + d * 2 * R, "34": c + d * 34, "eod": None}[tgtk]
        return Pos(d, c, i, stop, tgt, None, M(15, 55), fam)
    return r


def f3(th, confirm, tgtk, buf, texit, fam="F3"):
    def r(D, i, ctx):
        e = D["end"][i]
        if e < M(10, 15) or e > M(11, 0) or ctx["n"].get(fam, 0) >= 1:
            return None
        j = 8                                    # الشمعة المنتهية 10:15
        mv = (D["c"][j] - D["O"]) / LEVEL * 100  # % من الافتتاح
        if abs(mv) < th:
            return None
        d = -1 if mv > 0 else 1
        if confirm:
            if d * (D["c"][i] - D["o"][i]) <= 0:
                return None
        elif e != M(10, 15):
            return None
        c = D["c"][i]
        ext = D["h"][:i + 1].max() if d < 0 else D["l"][:i + 1].min()
        stop = ext - d * buf
        move = D["c"][j] - D["O"]
        tgt = {"half": D["c"][j] - 0.5 * move, "open": D["O"], "vwap": D["vw"][i]}[tgtk]
        if d * (tgt - c) < 3 or d * (c - stop) <= 0:
            return None
        return Pos(d, c, i, stop, tgt, None, texit, fam)
    return r


def f4(touch, maxd, stopk, tgtk, amin, win=(M(10, 0), M(14, 30)), fam="F4"):
    def r(D, i, ctx):
        if not (win[0] <= D["end"][i] <= win[1]) or ctx["n"].get(fam, 0) >= maxd or D["adx"][i] < amin:
            return None
        d = int(D["m30"][i])
        c = D["c"][i]
        if not d or d * (c - D["vw"][i]) <= 0:
            return None
        lvl = D["e5"][i] if touch == "ema" else D["vw"][i]
        if d > 0 and not (D["l"][i] <= lvl < c and c > D["o"][i]):
            return None
        if d < 0 and not (D["h"][i] >= lvl > c and c < D["o"][i]):
            return None
        stop = {"10": c - d * 10, "15": c - d * 15, "bar": (D["l"][i] - 2) if d > 0 else (D["h"][i] + 2)}[stopk]
        R = abs(c - stop)
        if R < 2:
            return None
        tgt, tr = {"2R": (c + d * 2 * R, None), "34": (c + d * 34, None), "trail": (None, max(R, 10))}[tgtk]
        return Pos(d, c, i, stop, tgt, tr, M(15, 55), fam)
    return r


EX1 = [(14, 34, None), (15, 25, None), (20, 40, None), (20, 20, None), (20, None, 20)]
GRIDS = {
    "F1": [(f"F1 k{k} adx{a} {w[0]//60}:{w[0]%60:02d} max{m} sl{e[0]}/tp{e[1]}/tr{e[2]}", (k, a, w, m, e))
           for k, a, w, m, e in itertools.product((3, 4), (0, 15, 20, 25), ((M(9, 45), M(15, 0)), (M(10, 30), M(15, 0))),
                                                  (2, 4), EX1)],
    "F2": [(f"F2 agree{a} last{l//60} stop-{s} tgt-{t}", (a, l, s, t))
           for a, l, s, t in itertools.product((0, 1), (M(12, 0), M(15, 0)), ("mid", "edge", "fix"), ("1R", "2R", "34", "eod"))],
    "F3": [(f"F3 th{th} conf{cf} tgt-{t} buf{b} out{x//60}:{x%60:02d}", (th, cf, t, b, x))
           for th, cf, t, b, x in itertools.product((0.3, 0.4, 0.5, 0.7), (0, 1), ("half", "open", "vwap"), (3, 7),
                                                    (M(11, 30), M(13, 0)))],
    "F4": [(f"F4 {t} max{m} stop-{s} tgt-{g} adx{a}", (t, m, s, g, a))
           for t, m, s, g, a in itertools.product(("ema", "vwap"), (1, 2, 3), ("10", "15", "bar"), ("2R", "34", "trail"), (0, 20))],
}
MAKERS = {"F1": f1, "F2": f2, "F3": f3, "F4": f4}


def rules_for(name, args):
    fam = name.split()[0]
    if fam == "F5":
        (n3, a3), (nx, ax) = args
        fx = nx.split()[0]
        r3 = MAKERS["F3"](*a3, fam="F5a")
        if fx == "F1":
            k, a, w, m, e = ax
            rx = f1(k, a, (max(w[0], M(10, 30)), w[1]), m, e, fam="F5b")
        elif fx == "F2":
            a, l, s, t = ax
            rx = f2(a, l, s, t, fam="F5b")
            base = rx
            rx = lambda D, i, ctx, b=base: b(D, i, ctx) if D["end"][i] >= M(10, 30) else None  # noqa: E731
        else:
            t, m, s, g, a = ax
            rx = f4(t, m, s, g, a, win=(M(10, 30), M(14, 30)), fam="F5b")
        return [r3, rx]
    return [MAKERS[fam](*args)]


DAYS = None


def evaluate(job):
    name, args = job
    rules = rules_for(name, args)
    rows = []
    for D in DAYS:
        for pts, fam in run_day(D, rules):
            rows.append((D["day"], pts))
    return name, rows


def stats(rows):
    if not rows:
        return {"n": 0, "net": 0.0, "avg": 0.0, "pf": 0.0, "win": 0.0, "dd": 0.0, "worst": 0.0}
    p = np.array([r[1] for r in rows])
    eq = np.cumsum(p)
    g, b = p[p > 0].sum(), -p[p < 0].sum()
    byday = pd.Series(p).groupby([r[0] for r in rows]).sum()
    return {"n": len(p), "net": p.sum(), "avg": p.mean(), "pf": g / b if b else 9.99, "win": (p > 0).mean(),
            "dd": (np.maximum.accumulate(eq) - eq).max(), "worst": byday.min()}


def split(rows):
    tr = [r for r in rows if r[0] <= TRAIN_END]
    va = [r for r in rows if TRAIN_END < r[0] <= VAL_END]
    te = [r for r in rows if r[0] > VAL_END]
    return tr, va, te


def init(days):
    global DAYS
    DAYS = days


def main():
    days = build_days()
    jobs = [j for fam in GRIDS for j in GRIDS[fam]]
    with Pool(2, initializer=init, initargs=(days,)) as pool:
        res = dict(pool.map(evaluate, jobs, chunksize=4))
    # المرحلة 1: التدريب ← أفضل 5 لكل عائلة
    S = {n: [stats(x) for x in split(rows)] for n, rows in res.items()}
    finalists, top_train = {}, {}
    for fam in GRIDS:
        ok = [n for n, _ in GRIDS[fam] if S[n][0]["n"] >= MIN_TRADES]
        ok.sort(key=lambda n: S[n][0]["avg"], reverse=True)
        top_train[fam] = ok[:5]
        finalists[fam] = ok[:5]
    # F5: أفضل 3 من F3 × أفضل 3 من كل عائلة أخرى (بالتدريب)
    args_of = {n: a for fam in GRIDS for n, a in GRIDS[fam]}
    f5 = [(f"F5 [{a}] + [{b}]", ((a, args_of[a]), (b, args_of[b])))
          for a in top_train["F3"][:3] for fx in ("F1", "F2", "F4") for b in top_train[fx][:3]]
    with Pool(2, initializer=init, initargs=(days,)) as pool:
        res5 = dict(pool.map(evaluate, f5, chunksize=2))
    for n, rows in res5.items():
        res[n] = rows
        S[n] = [stats(x) for x in split(rows)]
    ok5 = sorted([n for n, _ in f5 if S[n][0]["n"] >= MIN_TRADES], key=lambda n: S[n][0]["avg"], reverse=True)
    finalists["F5"] = ok5[:5]
    # المرحلة 2: التحقق 2024
    cands = [n for fam in finalists for n in finalists[fam] if S[n][0]["net"] > 0 and S[n][1]["net"] > 0]
    pick = max(cands, key=lambda n: S[n][1]["net"]) if cands else None

    def line(n, k):
        s = S[n][k]
        return f"{s['n']} | {s['net']:+,.0f} | {s['avg']:+.2f} | {s['pf']:.2f} | {s['win']:.0%} | {s['dd']:,.0f} | {s['worst']:+,.0f}"
    L = ["# H-FORGE: بحث الاستراتيجيات الشامل — نتائج آلية", "",
         f"- {len(days)} يوماً كاملاً ({days[0]['day']}…{days[-1]['day']}). نقاط SPX بمستوى 7,000 بعد خصم {COST:g} نقطة لكل صفقة "
         f"و{THETA:g} نقطة لكل ساعة احتفاظ. {len(jobs)} تركيبة + {len(f5)} دمجاً.", "",
         "## المتأهلون (أفضل 5 لكل عائلة في التدريب، الترتيب بمتوسط الصفقة)", "",
         "| التركيبة | المرحلة | صفقات | الصافي (نقطة) | متوسط | عامل الربح | رابحة | أقصى تراجع | أسوأ يوم |",
         "|---|---|---|---|---|---|---|---|---|"]
    for fam in finalists:
        for n in finalists[fam]:
            L.append(f"| {n} | تدريب | {line(n, 0)} |")
            L.append(f"| ↳ | تحقق 2024 | {line(n, 1)} |")
    L += ["", "## أفضل تركيبة في التدريب لكل عائلة (وصفي)", ""]
    for fam in GRIDS:
        allf = sorted([n for n, _ in GRIDS[fam] if S[n][0]["n"] >= MIN_TRADES], key=lambda n: S[n][0]["avg"], reverse=True)
        pos = sum(S[n][0]["avg"] > 0 for n in allf)
        L.append(f"- {fam}: {pos} من {len(allf)} تركيبة (≥{MIN_TRADES} صفقة) موجبة المتوسط في التدريب.")
    L += ["", "## الحكم المسجّل مسبقاً", ""]
    if not pick:
        L.append("لا متأهل موجب في التدريب والتحقق معاً → **لا نسخة قوية** ❌")
    else:
        te = split(res[pick])[2]
        s = stats(te)
        y25 = sum(r[1] for r in te if r[0] < "2026")
        y26 = sum(r[1] for r in te if r[0] >= "2026")
        ok = s["net"] > 0 and s["pf"] >= 1.2 and y25 > 0 and y26 > 0
        L += [f"المختار بالتحقق: **{pick}**", "",
              "| المرحلة | صفقات | الصافي | متوسط | عامل الربح | رابحة | أقصى تراجع | أسوأ يوم |", "|---|---|---|---|---|---|---|---|",
              f"| تدريب | {line(pick, 0)} |", f"| تحقق | {line(pick, 1)} |",
              f"| **اختبار** | {s['n']} | {s['net']:+,.0f} | {s['avg']:+.2f} | {s['pf']:.2f} | {s['win']:.0%} | {s['dd']:,.0f} | {s['worst']:+,.0f} |",
              "", f"الاختبار: 2025 {y25:+,.0f}، 2026 {y26:+,.0f} نقطة → " + ("**قوي** ✅" if ok else "**ليس قوياً** ❌")]
        nov = [r for r in res[pick] if r[0] >= "2026-11-13"]
        L += ["", f"وصفي: 13–27/11/2026: {len(nov)} صفقة، {sum(r[1] for r in nov):+,.0f} نقطة."]
        L += ["", "### بقية المتأهلين في الاختبار (وصفي فقط، لا يغيّر الحكم)", "", "| التركيبة | صفقات | الصافي | عامل الربح |", "|---|---|---|---|"]
        for n in cands:
            s2 = stats(split(res[n])[2])
            L.append(f"| {n} | {s2['n']} | {s2['net']:+,.0f} | {s2['pf']:.2f} |")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
