"""الأيام المشابهة ونوع اليوم (H-BREQ1312ب، طلبا B 13/12/2026؛ المستخدم: «اعملها له واسأله يختبرها هو»).

محرك واحد: شكل اليوم حتى الآن (مسار SPY 5د من الافتتاح مقسوماً على تذبذب 20 يوماً، والفجوة) يُقارن بكل يوم تاريخي
عند الشمعة نفسها. الجيران من أيام سابقة فقط. الدقة التاريخية تُقاس بالطريقة نفسها على آخر 500 يوم (كل يوم جيرانه
من قبله فقط) وتُعرض بجانب المعدل العام، كما اشترط B: «توزيع لا قصة» و«أرني الدقة».
"""
import numpy as np

EVAL_DAYS, MIN_PRIOR, TREND_BODY = 500, 250, 0.5
_CACHE = {}


def _arrays(hist):
    key = (len(hist), str(hist[-1][0]))
    if _CACHE.get("key") != key:
        A = np.stack([h[1] for h in hist]).astype(float)
        pc = np.array([h[2] for h in hist], float)
        lr = np.diff(np.log(pc), prepend=np.nan)
        vol = np.array([np.nanstd(lr[max(1, i - 20):i]) if i > 5 else np.nan for i in range(len(pc))])   # يعرف قبل اليوم
        vol = np.where(np.isnan(vol), np.nanmedian(vol), np.maximum(vol, 0.003)) * 100
        O, H, L, C = A[:, 0, 0], A[:, :, 1], A[:, :, 2], A[:, :, 3]
        body = np.abs(C[:, -1] - O) / np.maximum(H.max(1) - L.min(1), 1e-9)
        _CACHE.clear()
        _CACHE.update(key=key, O=O, H=H, L=L, C=C, pc=pc, vol=vol, trend=body >= TREND_BODY, ev={})
    return _CACHE


def _vec(path_pct, gap_pct, vol):
    return np.concatenate([path_pct / vol, [gap_pct / vol]])


def _hist_vecs(a, k):
    path = (a["C"][:, :k] / a["O"][:, None] - 1) * 100
    gap = (a["O"] / a["pc"] - 1) * 100
    return np.concatenate([path / a["vol"][:, None], (gap / a["vol"])[:, None]], 1)


def _outcomes(a, k):
    ref = a["C"][:, k - 1]
    rest = (a["C"][:, -1] / ref - 1) * 100
    up = (a["H"][:, k:].max(1) / ref - 1) * 100 if k < 78 else np.zeros(len(ref))
    dn = (a["L"][:, k:].min(1) / ref - 1) * 100 if k < 78 else np.zeros(len(ref))
    return rest, up, dn


def neighbors(V, q, upto, n):
    d = ((V[:upto] - q) ** 2).mean(1)
    return np.argsort(d)[:n]


def evaluate(a, k, n_dir=10, n_type=30):
    """الدقة التاريخية عند الشمعة k: الاتجاه (إشارة وسيط الجيران) ونوع اليوم (نسبة جيران الاتجاه ≥60%)."""
    if k in a["ev"]:
        return a["ev"][k]
    V = _hist_vecs(a, k)
    rest, _, _ = _outcomes(a, k)
    D = len(V)
    hit = tot = 0
    tp = pp = 0
    for i in range(max(MIN_PRIOR, D - EVAL_DAYS), D):
        nb = neighbors(V, V[i], i, n_type)
        med = np.median(rest[nb[:n_dir]])
        if med != 0 and rest[i] != 0:
            tot += 1
            hit += (med > 0) == (rest[i] > 0)
        if a["trend"][nb].mean() >= 0.6:
            pp += 1
            tp += a["trend"][i]
    span = rest[max(MIN_PRIOR, D - EVAL_DAYS):]
    base_dir = max((span > 0).mean(), (span < 0).mean())
    out = {"n": tot, "dir_acc": hit / tot if tot else float("nan"), "base_dir": base_dir,
           "trend_calls": pp, "trend_prec": tp / pp if pp else float("nan"),
           "trend_base": a["trend"][max(MIN_PRIOR, D - EVAL_DAYS):].mean()}
    a["ev"][k] = out
    return out


def today_bars(now, bars):
    """شموع اليوم المكتملة (DataFrame Open/High/Low/Close) من 09:30."""
    t = bars[bars.index.date == now.date()]
    t = t[(t.index.hour * 60 + t.index.minute >= 570)]
    import pandas as pd
    return t[t.index + pd.Timedelta(minutes=5) <= pd.Timestamp(now)]


def _today(hist, now, bars):
    a = _arrays(hist)
    t = today_bars(now, bars)
    k = min(len(t), 77)
    if k < 3:
        return a, None, "قبل 09:45: أقل من 3 شموع مكتملة اليوم."
    if str(hist[-1][0])[:10] >= str(now.date()):
        return a, None, "التاريخ يحتوي اليوم نفسه؛ الأداة للجلسة الحية."
    pc = float(a["C"][-1, -1])
    o = float(t["Open"].iloc[0])
    path = (t["Close"].to_numpy(float)[:k] / o - 1) * 100
    i = len(a["pc"])
    lr = np.diff(np.log(np.append(a["pc"], pc)))[-20:]
    vol = max(float(np.std(lr)) * 100, 0.3)
    return a, (k, _vec(path, (o / pc - 1) * 100, vol), path, t, i), None


def similar_text(hist, now, bars, n=10):
    a, q, err = _today(hist, now, bars)
    if err:
        return err
    k, v, path, t, _ = q
    V = _hist_vecs(a, k)
    rest, up, dn = _outcomes(a, k)
    nb = neighbors(V, v, len(V), n)
    days = [str(x[0])[:10] for x in hist]
    ev = evaluate(a, k)
    L = [f"أقرب {n} أيام لشكل اليوم حتى {t.index[k - 1]:%H:%M} (SPY منذ 2019؛ اليوم حتى الآن {path[-1]:+.2f}% من الافتتاح):",
         "اليوم | حتى هذه الشمعة | بقية اليوم | أقصى صعود بعدها | أقصى هبوط بعدها | نوع اليوم"]
    for j in nb:
        sofar = (a["C"][j, k - 1] / a["O"][j] - 1) * 100
        L.append(f"{days[j]} | {sofar:+.2f}% | {rest[j]:+.2f}% | {up[j]:+.2f}% | {dn[j]:+.2f}% | {'اتجاه' if a['trend'][j] else 'تذبذب'}")
    r = rest[nb]
    L += ["", f"الجيران: وسيط بقية اليوم {np.median(r):+.2f}%، صاعد {np.mean(r > 0) * 100:.0f}%، "
              f"متوسط أقصى صعود {up[nb].mean():+.2f}% وأقصى هبوط {dn[nb].mean():+.2f}%.",
          f"كل الأيام عند هذه الشمعة: وسيط بقية اليوم {np.median(rest):+.2f}%، صاعد {np.mean(rest > 0) * 100:.0f}%، "
          f"متوسط أقصى صعود {up.mean():+.2f}% وأقصى هبوط {dn.mean():+.2f}%.",
          f"الدقة التاريخية لهذه الطريقة عند هذه الشمعة (آخر {ev['n']} يوماً، جيران من أيام سابقة فقط): إشارة وسيط الجيران "
          f"أصابت اتجاه بقية اليوم {ev['dir_acc'] * 100:.0f}% مقابل {ev['base_dir'] * 100:.0f}% لتخمين الاتجاه الأغلب دائماً.",
          "معلومة لا أمر؛ إن لم تتفوق الدقة على المعدل بفارق واضح فلا تبنِ عليها."]
    return "\n".join(L)


def daytype_text(hist, now, bars, n=30):
    a, q, err = _today(hist, now, bars)
    if err:
        return err
    k, v, path, t, _ = q
    V = _hist_vecs(a, k)
    nb = neighbors(V, v, len(V), n)
    share = a["trend"][nb].mean()
    ev = evaluate(a, k)
    hi, lo = t["High"].iloc[:k].max(), t["Low"].iloc[:k].min()
    body = abs(t["Close"].iloc[k - 1] - t["Open"].iloc[0]) / max(hi - lo, 1e-9)
    return "\n".join([
        f"نوع اليوم حتى {t.index[k - 1]:%H:%M} (يوم «اتجاه» = جسم اليوم ≥ {TREND_BODY:.0%} من مداه عند الإغلاق):",
        f"- اليوم حتى الآن: الجسم {body:.0%} من المدى.",
        f"- من أقرب {n} يوماً تاريخياً بالشكل نفسه: {share * 100:.0f}% انتهت اتجاهاً (المعدل العام {ev['trend_base'] * 100:.0f}%).",
        f"- الدقة التاريخية عند هذه الشمعة (آخر {EVAL_DAYS} يوم، جيران سابقة فقط): حين قالت الطريقة «اتجاه» (≥60% من الجيران، "
        f"{ev['trend_calls']} مرة) كان اليوم اتجاهاً فعلاً {ev['trend_prec'] * 100:.0f}% مقابل معدل {ev['trend_base'] * 100:.0f}%.",
        "معلومة لا أمر؛ قارن الدقة بالمعدل قبل أن تبني عليها."])


def replay(fn, hist, day, hhmm):
    """تشغيل الأداة على يوم ماضٍ كما لو كان حياً: التاريخ قبله فقط، ثم ما حدث فعلاً بقية اليوم."""
    import pandas as pd
    from datetime import datetime
    from zoneinfo import ZoneInfo
    days = [str(h[0])[:10] for h in hist]
    if day not in days:
        return f"لا بيانات ليوم {day} (أيام تداول 2019 حتى {days[-1]})."
    i = days.index(day)
    if i < MIN_PRIOR:
        return "يوم مبكر جداً (يلزم 250 يوماً قبله)."
    A = np.asarray(hist[i][1], float)
    NY = ZoneInfo("America/New_York")
    idx = pd.date_range(day + " 09:30", periods=78, freq="5min", tz=NY)
    bars = pd.DataFrame(A[:, :5], columns=["Open", "High", "Low", "Close", "Volume"], index=idx)
    now = datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=NY)
    _CACHE.clear()
    out = fn(hist[:i], now, bars)
    _CACHE.clear()
    k = len(today_bars(now, bars))
    if 3 <= k < 78:
        ref, o = A[k - 1, 3], A[0, 0]
        body = abs(A[-1, 3] - o) / max(A[:, 1].max() - A[:, 2].min(), 1e-9)
        out += (f"\n\nما حدث فعلاً في {day} بعد {hhmm}: بقية اليوم {(A[-1, 3] / ref - 1) * 100:+.2f}%، "
                f"أقصى صعود {(A[k:, 1].max() / ref - 1) * 100:+.2f}% وأقصى هبوط {(A[k:, 2].min() / ref - 1) * 100:+.2f}%، "
                f"اليوم انتهى {'اتجاهاً' if body >= TREND_BODY else 'تذبذباً'} (الجسم {body:.0%} من المدى).")
    return out
