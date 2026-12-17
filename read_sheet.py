#!/usr/bin/env python3
"""ورقة القراءة لـB2 (H-B2، 16/12/2026، CLAUDE.md؛ قرار المستخدم «نعم، ابنِ B2 بعد الإغلاق»).

حقائق بالأرقام من شموع SPX 5د المكتملة، كما يقرأ المستخدم الشارت: مستويات تكوّنت من رفض متكرر وعدد لمساتها،
من يسيطر على آخر الشموع، الصندوق الحالي، آخر كسر أو استعادة، واتساع الشركات. لا توصية ولا أمر: B يستنتج بنفسه.
وتصحيح الفرضيات بعد الإغلاق (grade): هل تحقق الشرط، ثم أيهما أولاً: الهدف أم الإلغاء.
"""
import json
import os

import pandas as pd

TOL, MIN_TOUCH = 2.0, 2          # تجميع القمم/القيعان ضمن ±2 نقطة؛ المستوى يحتاج لمستين على الأقل
BOX_N, BOX_W = 6, 16.0           # الصندوق: آخر 6 شموع ضمن ≤16 نقطة
READS = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "user_reads", "reads.jsonl")


def _f(x):
    return f"{x:,.1f}"


def closed(bars, now):
    """الشموع المكتملة فقط (بداية الشمعة + 5د ≤ الآن)."""
    if bars is None or not len(bars):
        return bars
    return bars[bars.index + pd.Timedelta(minutes=5) <= pd.Timestamp(now)]


def levels(bars, tol=TOL, min_touch=MIN_TOUCH):
    """مستويات من الرفض المتكرر: قمم متقاربة أُغلقت شموعها تحتها (مقاومة)، وقيعان متقاربة أُغلقت فوقها (دعم).
    يرجع [{level, kind, touches, last}] مرتبة باللمسات ثم الحداثة."""
    out = []
    for col, kind, side in (("High", "مقاومة", -1), ("Low", "دعم", 1)):
        pts = sorted((float(v), t, float(c)) for t, v, c in zip(bars.index, bars[col], bars["Close"]))
        groups, cur = [], []
        for p in pts:                                   # تجميع متتالٍ: فجوة ≤ 1.5 ومدى المجموعة ≤ 2×tol
            if cur and (p[0] - cur[-1][0] > 1.5 or p[0] - cur[0][0] > 2 * tol):
                groups.append(cur)
                cur = []
            cur.append(p)
        if cur:
            groups.append(cur)
        for g in groups:
            lv = sum(p[0] for p in g) / len(g)
            rej = [p for p in g if (p[2] - lv) * side >= -0.5]    # لم تُغلق عبر المستوى: لمسته ورُدّت
            if len(rej) >= min_touch:
                out.append({"level": round(lv, 1), "kind": kind, "touches": len(rej), "last": max(p[1] for p in rej)})
    out.sort(key=lambda x: (x["touches"], x["last"]), reverse=True)
    keep = []
    for x in out:                                       # لا مستويين من النوع نفسه ضمن 3 نقاط
        if not any(k["kind"] == x["kind"] and abs(k["level"] - x["level"]) < 3 for k in keep):
            keep.append(x)
    return keep


def control(o, h, l, c):
    """من يسيطر على الشمعة: موقع الإغلاق من مداها والذيلان."""
    rng = h - l
    if rng <= 0:
        return "شمعة بلا مدى"
    pos = (c - l) / rng
    up, lo = h - max(o, c), min(o, c) - l
    who = "المشترون" if pos >= 0.67 else "البائعون" if pos <= 0.33 else "متوازنة"
    tail = ("، ذيل سفلي طويل (رفض للهبوط)" if lo >= 0.5 * rng else "، ذيل علوي طويل (رفض للصعود)" if up >= 0.5 * rng else "")
    return f"{who} (إغلاق عند {pos * 100:.0f}% من المدى){tail}"


def box(bars, n=BOX_N, width=BOX_W):
    """صندوق آخر n شموع إن كان مداه ≤ width: (أدنى، أعلى، لمسات القمة، لمسات القاع) أو None."""
    if len(bars) < n:
        return None
    b = bars.tail(n)
    hi, lo = float(b["High"].max()), float(b["Low"].min())
    if hi - lo > width:
        return None
    return lo, hi, int((b["High"] >= hi - TOL).sum()), int((b["Low"] <= lo + TOL).sum())


def last_break(bars, levs):
    """هل أغلقت آخر شمعة عبر مستوى كانت السابقة على جانبه الآخر؟ نص أو ""."""
    if len(bars) < 2 or not levs:
        return ""
    p, c = float(bars["Close"].iloc[-2]), float(bars["Close"].iloc[-1])
    for x in levs:
        lv = x["level"]
        if p <= lv < c:
            return f"آخر شمعة أغلقت فوق {_f(lv)} ({x['kind']}، {x['touches']} لمسات) بعد أن كانت تحته"
        if p >= lv > c:
            return f"آخر شمعة أغلقت تحت {_f(lv)} ({x['kind']}، {x['touches']} لمسات) بعد أن كانت فوقه"
    return ""


def breadth():
    """تغير اليوم % لـSPY وRSP (الوزن المتساوي) وQQQ وIWM. {} عند التعذر."""
    try:
        import b_eyes as be
        s = be.snapshots(["SPY", "RSP", "QQQ", "IWM"])
        return {k: round((v["px"] / v["prev"] - 1) * 100, 2) for k, v in s.items() if v.get("px") and v.get("prev")}
    except Exception as e:  # noqa: BLE001
        print("الاتساع:", type(e).__name__, e)
        return {}


def sheet(bars, now, prev=None, br=None):
    """نص ورقة القراءة. bars: شموع SPX 5د لليوم (مضروبة بالنسبة). prev: (إغلاق، قمة، قاع) أمس أو None."""
    b = closed(bars, now)
    L = [f"## ورقة القراءة {now:%H:%M} نيويورك (حقائق من شموع SPX 5د المكتملة، لا توصية)"]
    if b is None or not len(b):
        L.append("لا شموع مكتملة بعد.")
    else:
        b = b.astype(float)
        o, hi, lo, c = float(b["Open"].iloc[0]), float(b["High"].max()), float(b["Low"].min()), float(b["Close"].iloc[-1])
        L.append(f"- اليوم: افتتاح {_f(o)}، قمة {_f(hi)}، قاع {_f(lo)}، آخر إغلاق {_f(c)}"
                 + (f"؛ أمس: إغلاق {_f(prev[0])}، قمة {_f(prev[1])}، قاع {_f(prev[2])}، فجوة الافتتاح {o - prev[0]:+.1f}" if prev else ""))
        if len(b) >= 4:
            L.append(f"- الحركة: آخر 20 دقيقة {c - float(b['Close'].iloc[-5]) if len(b) >= 5 else c - o:+.1f} نقطة")
        levs = levels(b)
        if levs:
            L.append("- مستويات من الرفض المتكرر (لمسات أُغلقت بعيداً عنها):")
            for x in levs[:8]:
                L.append(f"  • {_f(x['level'])} {x['kind']}: {x['touches']} لمسات، آخرها {x['last']:%H:%M}"
                         f" ({'فوق' if x['level'] > c else 'تحت'} السعر بـ{abs(x['level'] - c):.1f})")
        else:
            L.append("- لا مستوى تكرر رفضه بعد.")
        bx = box(b)
        L.append(f"- صندوق آخر {BOX_N} شموع: {_f(bx[0])}–{_f(bx[1])} (عرضه {bx[1] - bx[0]:.1f}؛ لمسات القمة {bx[2]}، القاع {bx[3]})"
                 if bx else f"- لا صندوق: مدى آخر {BOX_N} شموع أوسع من {BOX_W:g} نقطة")
        lb = last_break(b, levs)
        if lb:
            L.append("- " + lb)
        L.append("- آخر 3 شموع:")
        for t, r in b.tail(3).iterrows():
            L.append(f"  • {t:%H:%M} فتح {_f(r.Open)} أعلى {_f(r.High)} أدنى {_f(r.Low)} إغلاق {_f(r.Close)}: "
                     + control(r.Open, r.High, r.Low, r.Close))
    if br:
        g = br.get("SPY", 0) - br.get("RSP", 0) if "SPY" in br and "RSP" in br else None
        L.append("- الاتساع (تغير اليوم %): " + "، ".join(f"{k} {v:+.2f}" for k, v in br.items())
                 + (f" — SPY يسبق الوزن المتساوي بـ{g:+.2f}: الصعود تحمله شركات قليلة" if g is not None and g >= 0.25
                    else f" — SPY يتأخر عن الوزن المتساوي بـ{g:+.2f}: الثقيلة أضعف من بقية الشركات" if g is not None and g <= -0.25 else ""))
    return "\n".join(L)


# ---------------------------------------------------------------- الفرضيات (H-READ)
def log_reads(items, now, who="B", path=READS):
    """يسجّل فرضيات B في سجل القراءات الحية قبل نتيجتها. items: [{side, kind, level, target, invalid, note}]."""
    rows = [dict(x, who=who, t=now.isoformat(timespec="minutes"), result=None) for x in items or []
            if isinstance(x, dict) and x.get("side") in ("CALL", "PUT") and x.get("level")]
    if not rows:
        return 0
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001
        print("سجل القراءات:", type(e).__name__, e)
        return 0
    return len(rows)


# أنواع الشرط (17/12/2026 بطلب المستخدم: الكسر وحده يفوّت الارتداد والرفض بين المستويين)
TOUCH = 2.0                 # لمس المستوى: الذيل يصل إلى المستوى أو ضمن نقطتين منه
KIND_AR = {"close_above": "إغلاق فوق", "close_below": "إغلاق تحت",
           "bounce_up": "ارتداد من دعم (لمس ثم إغلاق فوق)", "reject_down": "رفض عند مقاومة (لمس ثم إغلاق تحت)"}


def met(kind, lv, r):
    """هل حققت الشمعة r شرط النوع عند المستوى lv؟"""
    if kind == "close_above":
        return r.Close > lv
    if kind == "close_below":
        return r.Close < lv
    if kind == "bounce_up":
        return r.Low <= lv + TOUCH and r.Close > lv
    if kind == "reject_down":
        return r.High >= lv - TOUCH and r.Close < lv
    return False


def grade(h, bars):
    """يصحّح فرضية على شموع SPX 5د لليوم: (الحالة، النص). الشرط إغلاق شمعة بعد وقت الفرضية فوق/تحت level،
    ثم أيهما يُلمس أولاً: target أم invalid. الحالات: لم يتحقق، هدف، إلغاء، مفتوحة."""
    t0 = pd.Timestamp(h["t"])
    if bars.index.tz is not None:
        t0 = t0.tz_localize(bars.index.tz) if t0.tzinfo is None else t0.tz_convert(bars.index.tz)
    b = bars[bars.index + pd.Timedelta(minutes=5) > t0]         # الشموع التي أُغلقت بعد الفرضية
    lv, tg, inv = float(h["level"]), float(h.get("target") or 0), float(h.get("invalid") or 0)
    kind = h.get("kind", "close_above" if h["side"] == "CALL" else "close_below")
    hit = b[[met(kind, lv, r) for r in b.itertuples()]] if len(b) else b
    if not len(hit):
        return "لم يتحقق", f"الشرط ({KIND_AR.get(kind, kind)} {_f(lv)}) لم يتحقق"
    after = b[b.index > hit.index[0]]
    bull = h["side"] == "CALL"
    for t, r in after.iterrows():
        tgt = tg and (r.High >= tg if bull else r.Low <= tg)
        bad = inv and (r.Low <= inv if bull else r.High >= inv)
        if tgt and not bad:
            return "هدف", f"تحقق الشرط {hit.index[0]:%H:%M} ثم بلغ الهدف {_f(tg)} {t:%H:%M}"
        if bad:
            return "إلغاء", f"تحقق الشرط {hit.index[0]:%H:%M} ثم لمس الإلغاء {_f(inv)} {t:%H:%M}" + (" (والهدف في الشمعة نفسها)" if tgt else "")
    return "مفتوحة", f"تحقق الشرط {hit.index[0]:%H:%M} ولم يبلغ الهدف ولا الإلغاء حتى الإغلاق"


def grade_day(day, bars, who="B", path=READS):
    """يصحّح فرضيات اليوم لجهة واحدة ويكتب النتيجة في السجل. يرجع نص الملخص."""
    try:
        rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    except Exception:  # noqa: BLE001
        return ""
    mine = [r for r in rows if r.get("who") == who and str(r.get("t", ""))[:10] == day and r.get("level")]
    if not mine or bars is None or not len(bars):
        return ""
    cnt = {}
    for r in mine:
        st, txt = grade(r, bars.astype(float))
        r["result"], r["grade"] = txt, st
        cnt[st] = cnt.get(st, 0) + 1
    try:
        with open(path, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    except Exception as e:  # noqa: BLE001
        print("سجل القراءات:", type(e).__name__, e)
    return f"فرضياتك اليوم {len(mine)}: " + "، ".join(f"{k} {v}" for k, v in cnt.items())


def record_text(who="B", path=READS, days=10):
    """سجلّه المقيس من الأيام السابقة: ذاكرته بدل الدروس."""
    try:
        rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    except Exception:  # noqa: BLE001
        return "## سجلك المقيس: لا فرضيات مصحّحة بعد"
    g = [r for r in rows if r.get("who") == who and r.get("grade")]
    if not g:
        return "## سجلك المقيس: لا فرضيات مصحّحة بعد"
    g = g[-60:]
    cnt = {}
    for r in g:
        cnt[r["grade"]] = cnt.get(r["grade"], 0) + 1
    hit = [r for r in g if r["grade"] in ("هدف", "إلغاء")]
    L = [f"## سجلك المقيس (آخر {len(g)} فرضية مصحّحة بالشموع، لا دروس)",
         "- " + "، ".join(f"{k} {v}" for k, v in cnt.items())
         + (f"؛ من التي تحقق شرطها وحُسمت: الهدف أولاً {sum(r['grade'] == 'هدف' for r in hit)} من {len(hit)}" if hit else "")]
    for r in g[-6:]:
        L.append(f"- {r['t'][5:16]} {r['side']} {r.get('kind', '')} {r['level']}: {r['grade']} — {r.get('note', '')[:60]}")
    return "\n".join(L)


# ============ H-B2 (17/12/2026 بطلب المستخدم): الفرضية التزام لا رأي يُعاد كتابته ============
# تحقق شرط CALL فوق 7101 ثم 7113 ثم 7122 ولم يدخل B2، ورفع المستوى كل مرة. الآن: فرضياته المفتوحة محفوظة،
# تُفحص كل دقيقة بلا تكلفة، ويوقَظ لحظة تحققها ليدخل أو يذكر سبباً بالأرقام، ولا تُستبدل فرضية قائمة بالجهة نفسها.
LIVE_OPEN = ("تنتظر", "تحققت")


def live_status(h, bars):
    """حالة فرضية لحظياً على الشموع المكتملة: (الحالة، وقت التحقق، إغلاق التحقق).
    الحالات: تنتظر، ألغيت قبل الشرط، تحققت، هدف، إلغاء."""
    t0 = pd.Timestamp(h["t"])
    if bars.index.tz is not None:
        t0 = t0.tz_localize(bars.index.tz) if t0.tzinfo is None else t0.tz_convert(bars.index.tz)
    b = bars[bars.index + pd.Timedelta(minutes=5) > t0].astype(float)
    lv, tg, inv = float(h["level"]), float(h.get("target") or 0), float(h.get("invalid") or 0)
    kind = h.get("kind")
    bull = h["side"] == "CALL"
    hit_t = hit_c = None
    for t, r in b.iterrows():
        if hit_t is None:
            if met(kind, lv, r):
                hit_t, hit_c = t, float(r.Close)
            elif inv and (r.Low <= inv if bull else r.High >= inv):
                return "ألغيت قبل الشرط", None, None
            continue
        if inv and (r.Low <= inv if bull else r.High >= inv):
            return "إلغاء", hit_t, hit_c
        if tg and (r.High >= tg if bull else r.Low <= tg):
            return "هدف", hit_t, hit_c
    return ("تحققت", hit_t, hit_c) if hit_t is not None else ("تنتظر", None, None)


def hyp_merge(hyps, new, now):
    """يضيف فرضيات القرار الجديد إلى المفتوحة. فرضية قائمة (تنتظر/تحققت) بالجهة نفسها لا تُستبدل. يرجع (القائمة، ملاحظة)."""
    day = now.date().isoformat()
    hyps = [h for h in hyps or [] if str(h.get("t", ""))[:10] == day]
    held = {(h["side"], h.get("kind")) for h in hyps if h.get("status", "تنتظر") in LIVE_OPEN}
    added, kept = 0, []
    for x in new or []:
        if not (isinstance(x, dict) and x.get("side") in ("CALL", "PUT") and x.get("level")):
            continue
        if (x["side"], x.get("kind")) in held:
            kept.append(f"{x['side']} {KIND_AR.get(x.get('kind'), x.get('kind'))}")
            continue
        hyps.append(dict(x, t=now.isoformat(timespec="minutes"), status="تنتظر"))
        held.add((x["side"], x.get("kind")))
        added += 1
    note = f"فرضيات جديدة: {added}" if added else ""
    if kept:
        note = (note + " | " if note else "") + "بقيت القائمة ولم تُستبدل: " + "، ".join(sorted(set(kept)))
    return hyps, note


def hyp_update(hyps, bars):
    """يحدّث حالات الفرضيات المفتوحة. يرجع نص الإيقاظ إن تحققت فرضية الآن، وإلا ""."""
    if bars is None or not len(bars):
        return ""
    wake = []
    for h in hyps or []:
        if h.get("status") not in LIVE_OPEN:
            continue
        st, ht, hc = live_status(h, bars)
        if st == h.get("status"):
            continue
        h["status"] = st
        if ht is not None:
            h["hit_t"], h["hit_close"] = f"{ht:%H:%M}", round(hc, 1)
        if st == "تحققت":
            wake.append(f"فرضيتك {h['side']} ({KIND_AR.get(h['kind'], h['kind'])} {_f(h['level'])}) تحققت "
                        f"بإغلاق شمعة {ht:%H:%M} عند {_f(hc)}، والإلغاء {_f(float(h.get('invalid') or 0))} لم يُمس. ادخل أو اذكر سبباً محدداً بالأرقام")
    return "؛ ".join(wake)


def hyp_text(hyps):
    """قسم «فرضياتك المفتوحة» في نص B2."""
    if not hyps:
        return ""
    lines = []
    for h in hyps:
        s = h.get("status", "تنتظر")
        extra = f" عند {h['hit_t']} بإغلاق {_f(h['hit_close'])}" if h.get("hit_t") else ""
        if s == "هدف" and not h.get("entered"):
            extra += " — بلغت هدفها وأنت خارجها"
        lines.append(f"- {h['t'][11:16]} {h['side']} {KIND_AR.get(h['kind'], h['kind'])} {_f(h['level'])} "
                     f"هدف {_f(float(h.get('target') or 0))} إلغاء {_f(float(h.get('invalid') or 0))}: {s}{extra}" + (" (دخلتها)" if h.get("entered") else ""))
    return ("## فرضياتك اليوم (التزامك؛ القائمة لا تُستبدل بالجهة والنوع نفسيهما حتى تُلغى أو تبلغ هدفها)\n" + "\n".join(lines))


def hyp_seed(day, who="B", path=READS):
    """أول تشغيل بعد الإصلاح: آخر فرضيات كتبها اليوم من سجل القراءات."""
    try:
        rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    except Exception:  # noqa: BLE001
        return []
    mine = [r for r in rows if r.get("who") == who and str(r.get("t", ""))[:10] == day and r.get("level")]
    if not mine:
        return []
    last = max(r["t"] for r in mine)
    return [{k: r[k] for k in ("side", "kind", "level", "target", "invalid", "note", "t")} | {"status": "تنتظر"}
            for r in mine if r["t"] == last]
