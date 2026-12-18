"""اختبار ظلي: مستويات القاما للأسهم + الكسر + الدلتا (H-SLEVELS، طلب المستخدم 18/12/2026
«لنجرب اليوم كسر المستوى والقاما والدلتا إذا أعطتنا مستويات ممتازة للعقود نعتمدها»).

لا يغيّر بوت الشركات. يسجل ويقيس فقط:
  snap  — لقطة لكل سهم في قائمة البوت: مستويات القاما (أكبر سترايكات جاما مطلقة ضمن ±6%)، سترايكات عادية
          للمقارنة (placebo)، وصافي دلتا حجم اليوم (كول×دلتا − بوت×|دلتا|) بملايين الدولارات.
  eval  — بعد الإغلاق: لكل مستوى أول لمسة في شموع 5 دقائق: ثبت (ارتداد 0.5%) أم كُسر (إغلاق خلفه 0.1%)،
          وبعد الكسر: هل وصل +0.8% قبل أن يرجع خلف المستوى 0.3%؟ وهل وافقت الدلتا (فرق آخر لقطتين قبل الكسر)
          اتجاه الكسر؟ المقارنة مع السترايكات العادية بالقواعد نفسها.
البيانات: SPXBOT_DATA/stock_levels/<يوم>.jsonl و<يوم>_eval.csv
"""
import json
import math
import os
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
DIR = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "stock_levels")
BAND = 0.06          # المستويات ضمن ±6% من السعر
TOP = 6              # عدد مستويات القاما لكل سهم
MAX_EXP_DAYS = 30    # تواريخ الانتهاء حتى 30 يوماً (حتى 4 تواريخ)
TOUCH = 0.001        # لمسة: ضمن 0.1% من المستوى
BREAK = 0.001        # كسر: إغلاق 5 دقائق خلف المستوى بـ0.1%
HOLD_AWAY = 0.005    # ثبات: ارتداد 0.5% قبل الكسر
WINDOW = 6           # نافذة الحكم بعد اللمسة: 6 شموع (30 دقيقة)
FOLLOW = 0.008       # متابعة الكسر: +0.8%
FAIL = 0.003         # فشل الكسر: إغلاق رجوع خلف المستوى بـ0.3%


def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _d1(S, K, T, iv):
    sd = iv * math.sqrt(T)
    return (math.log(S / K) + 0.5 * sd * sd) / sd


def strike_rows(chains, S):
    """[(K، C/P، oi، vol، iv، T)] ضمن النطاق. chains = [(exp، dte، calls، puts)]."""
    out = []
    for _e, dte, calls, puts in chains or []:
        T = max(float(dte), 0.5) / 365
        for side, df in (("C", calls), ("P", puts)):
            if df is None or not len(df):
                continue
            for K, oi, vol, iv in zip(df["strike"], df["openInterest"], df["volume"], df["impliedVolatility"]):
                try:
                    K, oi, vol, iv = float(K), float(oi or 0), float(vol or 0), float(iv or 0)
                except (TypeError, ValueError):
                    continue
                oi = 0.0 if oi != oi else oi
                vol = 0.0 if vol != vol else vol
                if iv != iv or iv <= 0.01 or abs(K / S - 1) > BAND:
                    continue
                out.append((K, side, oi, vol, iv, T))
    return out


def levels(rows, S, top=TOP):
    """مستويات القاما (أكبر جاما مطلقة لكل سترايك) والسترايكات العادية للمقارنة."""
    g = {}
    for K, _side, oi, _vol, iv, T in rows:
        d1 = _d1(S, K, T, iv)
        gam = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (S * iv * math.sqrt(T))
        g[K] = g.get(K, 0.0) + gam * oi * 100 * S * S * 0.01 / 1e6
    if not g:
        return [], []
    ks = sorted(g)
    # قمم الجاما: سترايك أكبر من جاريه (لا مجرد الأقرب للسعر حيث الجاما أعلى دائماً)
    peaks = [k for i, k in enumerate(ks) if g[k] > (g[ks[i - 1]] if i else 0) and g[k] > (g[ks[i + 1]] if i + 1 < len(ks) else 0)]
    chosen = sorted(sorted(peaks, key=lambda k: -g[k])[:top])
    step = min((b - a for a, b in zip(ks, ks[1:])), default=0) or 1
    plac = [k for k in ks if all(abs(k - c) > step * 1.01 for c in chosen)]
    return [(k, round(g[k], 3)) for k in chosen], plac


def net_delta_vol(rows, S):
    """صافي دلتا حجم اليوم بملايين $: كول×دلتا − بوت×|دلتا| (موجب = ميل شرائي)."""
    t = 0.0
    for K, side, _oi, vol, iv, T in rows:
        if vol <= 0:
            continue
        nd = _ncdf(_d1(S, K, T, iv))
        t += vol * (nd if side == "C" else (1 - nd)) * (1 if side == "C" else -1)
    return round(t * 100 * S / 1e6, 3)


def judge(bars, L, start_px, plac_next=None):
    """bars = [(t، open، high، low، close)] بعد اللقطة. يرجع dict أو None إن لم يُلمس.
    مقاومة إذا كان المستوى فوق سعر البداية، دعم إذا تحته."""
    up = L > start_px
    for i, (t, _o, h, lo, _c) in enumerate(bars):
        if (up and h >= L * (1 - TOUCH)) or (not up and lo <= L * (1 + TOUCH)):
            break
    else:
        return None
    res = {"touch_t": t, "kind": "R" if up else "S", "out": "undecided", "follow": None, "break_t": None}
    seg = bars[i:i + WINDOW]
    for j, (t2, _o, h, lo, c) in enumerate(seg):
        if (up and c > L * (1 + BREAK)) or (not up and c < L * (1 - BREAK)):
            res["out"], res["break_t"] = "break", t2
            res["follow"] = _follow(bars[i + j + 1:], L, up)
            return res
        if (up and lo <= L * (1 - HOLD_AWAY)) or (not up and h >= L * (1 + HOLD_AWAY)):
            res["out"] = "held"
            return res
    return res


def _follow(after, L, up):
    tgt = L * (1 + FOLLOW) if up else L * (1 - FOLLOW)
    for _t, _o, h, lo, c in after:
        if (up and h >= tgt) or (not up and lo <= tgt):
            return "target"
        if (up and c < L * (1 - FAIL)) or (not up and c > L * (1 + FAIL)):
            return "failed"
    return "open"


# ---------------------------------------------------------------- شبكة
def _chains(t, today):
    out = []
    for e in (t.options or []):
        try:
            dte = (date.fromisoformat(e) - today).days
        except ValueError:
            continue
        if 0 < dte <= MAX_EXP_DAYS:
            try:
                ch = t.option_chain(e)
                out.append((e, dte, ch.calls, ch.puts))
            except Exception:  # noqa: BLE001
                continue
        if len(out) >= 4:
            break
    return out


def snap(tickers):
    import yfinance as yf
    now = datetime.now(NY)
    os.makedirs(DIR, exist_ok=True)
    path = os.path.join(DIR, f"{now.date()}.jsonl")
    n = 0
    with open(path, "a", encoding="utf-8") as f:
        for tk in tickers:
            try:
                t = yf.Ticker(tk)
                S = float(t.fast_info["last_price"])
                rows = strike_rows(_chains(t, now.date()), S)
                lv, plac = levels(rows, S)
                if not lv:
                    continue
                cv = sum(r[3] for r in rows if r[1] == "C")
                pv = sum(r[3] for r in rows if r[1] == "P")
                f.write(json.dumps({"t": now.isoformat(timespec="minutes"), "tk": tk, "S": round(S, 2), "levels": lv,
                                    "plac": plac, "nd": net_delta_vol(rows, S), "cv": int(cv), "pv": int(pv)}) + "\n")
                n += 1
            except Exception as e:  # noqa: BLE001
                print(tk, type(e).__name__, e)
    print("لقطات:", n, path)


def _load(day):
    snaps = {}
    with open(os.path.join(DIR, f"{day}.jsonl"), encoding="utf-8") as f:
        for ln in f:
            r = json.loads(ln)
            snaps.setdefault(r["tk"], []).append(r)
    return snaps


def _delta_before(sn, t_iso):
    """فرق صافي دلتا الحجم بين آخر لقطتين قبل الوقت (أو None)."""
    prev = [s for s in sn if s["t"] <= t_iso]
    if len(prev) < 2:
        return None
    return prev[-1]["nd"] - prev[-2]["nd"]


def evaluate(day, bars_by_tk, snaps):
    """صفوف التقييم لكل مستوى (قاما ومقارنة). منطق صافٍ."""
    out = []
    for tk, sn in snaps.items():
        first = sn[0]
        bars = [b for b in bars_by_tk.get(tk, []) if b[0] > first["t"]]
        if not bars:
            continue
        for grp, ks in (("gamma", [k for k, _g in first["levels"]]), ("plain", first["plac"])):
            for L in ks:
                r = judge(bars, L, first["S"])
                if not r:
                    continue
                dl = _delta_before(sn, r["break_t"]) if r["break_t"] else None
                agree = None if dl is None else ((dl > 0) == (r["kind"] == "R"))
                out.append({"day": day, "tk": tk, "grp": grp, "L": L, "dist": round(L / first["S"] - 1, 4), **r,
                            "d_delta": None if dl is None else round(dl, 3), "delta_agree": agree})
    return out


def summary(rows):
    def stat(rs):
        n = len(rs)
        held = sum(r["out"] == "held" for r in rs)
        br = [r for r in rs if r["out"] == "break"]
        tg = sum(r["follow"] == "target" for r in br)
        fl = sum(r["follow"] == "failed" for r in br)
        return n, held, len(br), tg, fl
    lines = []
    for near, band in ((False, "كل المسافات"), (True, "ضمن 2% من سعر الافتتاح")):
        for grp, name in (("gamma", "مستويات القاما"), ("plain", "سترايكات عادية")):
            n, held, nb, tg, fl = stat([r for r in rows if r["grp"] == grp and (not near or abs(r["dist"]) <= 0.02)])
            if n:
                lines.append(f"{name} ({band}): لُمست {n} · ثبتت {held} ({held / n:.0%}) · كُسرت {nb}"
                             + (f" → وصلت +0.8% {tg} وفشلت {fl}" if nb else ""))
    br = [r for r in rows if r["grp"] == "gamma" and r["out"] == "break" and r["delta_agree"] is not None]
    for a, name in ((True, "الدلتا مع الكسر"), (False, "الدلتا ضد الكسر")):
        g = [r for r in br if r["delta_agree"] is a]
        if g:
            tg = sum(r["follow"] == "target" for r in g)
            lines.append(f"{name}: {len(g)} كسر → وصل الهدف {tg} ({tg / len(g):.0%})")
    return "\n".join(lines)


def run_eval(day):
    import csv

    import yfinance as yf
    snaps = _load(day)
    bars_by_tk = {}
    for tk in snaps:
        h = yf.Ticker(tk).history(period="5d", interval="5m")
        if h is None or not len(h):
            continue
        h = h[h.index.tz_convert(NY).date == date.fromisoformat(day)]
        bars_by_tk[tk] = [(ix.tz_convert(NY).isoformat(timespec="minutes"), float(r.Open), float(r.High),
                           float(r.Low), float(r.Close)) for ix, r in h.iterrows()]
    rows = evaluate(day, bars_by_tk, snaps)
    if rows:
        with open(os.path.join(DIR, f"{day}_eval.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    print(summary(rows) or "لا لمسات")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "snap"
    if cmd == "snap":
        from stocks_bot import WATCHLIST
        snap(sys.argv[2:] or list(WATCHLIST))
    elif cmd == "eval":
        run_eval(sys.argv[2] if len(sys.argv) > 2 else str(datetime.now(NY).date()))
