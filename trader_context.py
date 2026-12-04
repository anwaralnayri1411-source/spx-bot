#!/usr/bin/env python3
"""سياق «عقل المتداول» للمتداول الذكي B (3/12/2026، بطلب المستخدم: وكيل يقرأ الوضع كاملاً كالمتداول لا قواعد ثابتة).

يضيف إلى مدخلات B ما ينقصه مقارنة بالمتداول البشري:
  1) الفريمات المتعددة: يومي (20 يوماً)، ساعة (آخر 3 أيام)، ومستويات أمس والأسبوع.
  2) بروفايل الحجم (POC وVAH وVAL) لليوم ولأمس من شموع SPY 5د.
  3) تضخم العقود: أكثر العقود زيادة في الحجم منذ آخر دورة، مع تغير سعرها.
  4) دفتر اللعب: ما أثبته البحث ومتى يصلح كل أسلوب (نص ثابت PLAYBOOK) + سياق اليوم (نوافذ التقويم، نوع الافتتاح).
كل الدوال الحسابية صافية للاختبار؛ الجلب في fetch_* فقط، وأي فشل يعطي سطراً «تعذر» ولا يوقف القرار.
"""
import json
import os
import urllib.parse
from datetime import timedelta, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(ROOT, "ai_trader_b_flow.json")

PLAYBOOK = """
## دفتر اللعب (خلاصة بحثنا على بيانات حقيقية 1993–2026؛ أدوات للحكم لا أوامر)
أنت تقرأ الوضع كاملاً مثل المتداول: الفريم الأكبر أولاً (اليومي ثم الساعة)، ثم 5د للتوقيت، ثم السيولة والعقود. لا تدخل لأن قاعدة تحققت، بل لأن الصورة كلها تتفق.
ما ثبت أو مال إليه البحث:
- **الاتجاه وحده خلال اليوم شبه عشوائي:** كل قاعدة دخول ثابتة (كسر، SMC، لون الساعة الأولى، زخم) خسرت بعد كلفة العقود. الميزة تأتي من **اجتماع** عوامل مستقلة + توقيت دخول جيد + إدارة، لا من إشارة واحدة.
- **المطاردة تقتل:** الدخول بعد اندفاع 30–60 نقطة SPX ثم الارتداد هو أكثر خسائر V9 وخسائرك. الأفضل الدخول عند **إعادة الاختبار** (الكسر ثم الرجوع للمستوى وصموده) أو قرب طرف النطاق في اتجاه الارتداد.
- **نوع الافتتاح:** الافتتاح **الهادئ** (نطاق أول 30د أصغر من المعتاد) يميل لأيام منضبطة يصلح فيها بيع القسط البعيد والدخول من الأطراف؛ الافتتاح **المتذبذب** أسوأ الأيام لكل الأساليب تقريباً ← قلّل الحجم أو انتظر.
- **VIX:** 15–20 كان أسوأ نظام لبيع القسط؛ 20–25 الأفضل؛ ≥ 25 حركات عنيفة ← عقود أصغر وأهداف أوسع.
- **آخر نصف ساعة (منذ 2024):** الحركات المعتدلة (0.3–1.5% عن إغلاق أمس) تميل **للارتداد** بعد 15:30، لا للاستمرار ← خذ ربح الصفقة الرابحة في اتجاه اليوم قبل 15:30 أو شدّ الوقف.
- **التقويم الصاعد (أثبت ميزة وجدناها، 33 سنة):** آخر يوم في الشهر وأول 3 أيام منه، واليوم قبل العطلة، واليوم بعد 3 إغلاقات هابطة متتالية، ويوم الفيدرالي: السوق يميل للصعود (ليلاً وعبر الأيام أكثر من داخل الجلسة). في هذه الأيام الميل الصاعد أقوى والشراء عند الهبوط أفضل من البيع على المكشوف.
- **ما بعد 3 إغلاقات هابطة مع فجوة هبوط:** الشراء بعد 10:00 حتى الإغلاق كان إيجابياً؛ لا تلاحق الفجوة الصاعدة بعد الإشارة.
- **لا جذب للسترايك:** لا تفترض أن السعر سينجذب لسترايك كبير قبل الإغلاق.
- **الجدران والغاما:** مرجع لأين يتوقف السعر غالباً، لا ضمان؛ اجمعها مع بروفايل الحجم (POC وأطراف منطقة القيمة) ومستويات أمس.
- **تضخم العقود:** زيادة مفاجئة في حجم عقد مع ارتفاع سعره = طلب حقيقي في تلك الجهة؛ زيادة حجم مع هبوط سعره = بيع. لا تعتمد عليها وحدها.
طريقة التفكير المطلوبة: (1) ما نوع اليوم؟ (2) أين السعر من مستويات الفريم الأكبر والبروفايل؟ (3) ما السيناريو الأرجح والبديل؟ (4) أين الدخول الذكي (إعادة اختبار/طرف) لا المطاردة؟ (5) ما الذي يلغي الفكرة؟ (6) هل تستمر أم تخرج الآن بناءً على ما تغيّر؟
"""


# ====================== دوال صافية ======================
def volume_profile(b, step=0.25, va=0.70):
    """(POC، VAL، VAH) من شموع بأعمدة High/Low/Volume؛ حجم كل شمعة يوزَّع بالتساوي على نطاقها."""
    if b is None or len(b) == 0 or "Volume" not in b or float(b["Volume"].sum()) <= 0:
        return None
    lo, hi = float(b["Low"].min()), float(b["High"].max())
    edges = np.arange(np.floor(lo / step) * step, hi + step, step)
    if len(edges) < 2:
        return None
    vol = np.zeros(len(edges) - 1)
    for h, lw, v in zip(b["High"].astype(float), b["Low"].astype(float), b["Volume"].astype(float)):
        i0 = max(int((lw - edges[0]) // step), 0)
        i1 = min(int((h - edges[0]) // step), len(vol) - 1)
        vol[i0:i1 + 1] += v / (i1 - i0 + 1)
    poc = int(vol.argmax())
    a, z, tot = poc, poc, vol[poc]
    while tot < va * vol.sum() and (a > 0 or z < len(vol) - 1):
        left = vol[a - 1] if a > 0 else -1
        right = vol[z + 1] if z < len(vol) - 1 else -1
        if right >= left:
            z += 1
            tot += vol[z]
        else:
            a -= 1
            tot += vol[a]
    mid = lambda i: float(edges[i] + step / 2)  # noqa: E731
    return mid(poc), float(edges[a]), float(edges[z + 1])


def hourly(b):
    """شموع ساعة من شموع 5د (تبدأ 9:30)."""
    if b is None or len(b) == 0:
        return b
    return b.resample("60min", offset="30min").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()


def swings(b, n=2):
    """قمم وقيعان محلية (قمة أعلى من n شمعة قبلها وبعدها)."""
    H, L = b["High"].values, b["Low"].values
    hs = [float(H[i]) for i in range(n, len(H) - n) if H[i] == max(H[i - n:i + n + 1])]
    ls = [float(L[i]) for i in range(n, len(L) - n) if L[i] == min(L[i - n:i + n + 1])]
    return hs[-4:], ls[-4:]


def open_type(b5_days, today):
    """نوع الافتتاح: نطاق أول 30د اليوم ÷ وسيط الأيام السابقة المتاحة."""
    r = {}
    for d, g in b5_days.groupby(b5_days.index.date):
        g = g[g.index.time < pd.Timestamp("10:00").time()]
        if len(g) >= 6:
            r[d] = (g["High"].max() - g["Low"].min()) / g["Open"].iloc[0]
    if today not in r or len([d for d in r if d < today]) < 3:
        return None, None
    x = r[today] / np.median([v for d, v in r.items() if d < today])
    return ("هادئ" if x < 0.8 else "عادي" if x <= 1.25 else "متذبذب"), float(x)


def surge(prev, menu, top=6):
    """أكثر العقود زيادة في الحجم منذ اللقطة السابقة {رمز: [حجم، سعر وسط]}."""
    out = []
    for m in menu:
        s = m["symbol"]
        v = float(m.get("volume") or 0)
        mid = (float(m.get("bid") or 0) + float(m.get("ask") or 0)) / 2
        if s in prev and v > prev[s][0]:
            out.append((v - prev[s][0], s, m, mid - prev[s][1]))
    out.sort(key=lambda x: -x[0])
    return out[:top]


def snapshot(menu):
    return {m["symbol"]: [float(m.get("volume") or 0), (float(m.get("bid") or 0) + float(m.get("ask") or 0)) / 2] for m in menu}


def mtf_text(b5, daily, now, ratio=1.0):
    """نص الفريمات: يومي، ساعة، مستويات أمس والأسبوع، البروفايل، نوع الافتتاح. الأسعار بمستوى SPY × ratio."""
    L = ["## الفريمات المتعددة والمستويات (بمستوى " + ("SPX" if ratio != 1.0 else "SPY") + ")"]
    f = lambda x: f"{x * ratio:,.1f}"  # noqa: E731
    today = now.date()
    if daily is not None and len(daily) >= 5:
        d = daily[daily.index.date < today]
        c = d["Close"]
        sma20 = c.tail(20).mean()
        L.append(f"اليومي: آخر إغلاق {f(c.iloc[-1])}، متوسط 20 يوماً {f(sma20)} ({'فوقه' if c.iloc[-1] > sma20 else 'تحته'})، "
                 f"أعلى/أدنى 5 أيام {f(d['High'].tail(5).max())}/{f(d['Low'].tail(5).min())}، أعلى/أدنى 20 يوماً {f(d['High'].tail(20).max())}/{f(d['Low'].tail(20).min())}، "
                 f"آخر 5 إغلاقات: {' ← '.join(f(x) for x in c.tail(5))}")
    if b5 is not None and len(b5):
        days = sorted(set(b5.index.date))
        prev = [x for x in days if x < today]
        if prev:
            p = b5[b5.index.date == prev[-1]]
            L.append(f"أمس: أعلى {f(p['High'].max())}، أدنى {f(p['Low'].min())}، إغلاق {f(p['Close'].iloc[-1])}")
            vp = volume_profile(p)
            if vp:
                L.append(f"بروفايل أمس: POC {f(vp[0])}، منطقة القيمة {f(vp[1])}–{f(vp[2])}")
        t = b5[b5.index.date == today]
        if len(t):
            vp = volume_profile(t)
            if vp:
                last = float(t["Close"].iloc[-1])
                where = "فوق منطقة القيمة" if last > vp[2] else "تحت منطقة القيمة" if last < vp[1] else "داخل منطقة القيمة"
                L.append(f"بروفايل اليوم: POC {f(vp[0])}، منطقة القيمة {f(vp[1])}–{f(vp[2])}؛ السعر الآن {where}")
        ot, x = open_type(b5, today)
        if ot:
            L.append(f"نوع الافتتاح اليوم: {ot} (نطاق أول 30د = {x:.2f}× المعتاد)")
        h = hourly(b5[b5.index.date >= (prev[-2] if len(prev) >= 2 else today)])
        if h is not None and len(h):
            hs, ls = swings(h, 1)
            L.append("قمم الساعة الأخيرة: " + ("، ".join(f(v) for v in hs) or "لا") + " | قيعانها: " + ("، ".join(f(v) for v in ls) or "لا"))
            L.append("شموع الساعة (آخر 3 أيام): " + " ".join(f"{i:%d/%m %H}h:{f(r.Open)}/{f(r.High)}/{f(r.Low)}/{f(r.Close)}" for i, r in h.tail(20).iterrows()))
    return "\n".join(L)


def calendar_text(now, daily):
    """هل اليوم/الغد ضمن نوافذ التقويم الصاعد."""
    try:
        import calendar_watch as cw
        today = now.date()
        c = list(daily[daily.index.date < today]["Close"].tail(4)) if daily is not None else None
        w = cw.window(today, c if c and len(c) == 4 else None)
        on = [cw.NAMES[k] for k, v in w.items() if v]
        return "## التقويم الصاعد اليوم: " + ("نافذة صاعدة (" + "، ".join(on) + ") ← الميل الصاعد أقوى، فضّل الشراء عند الهبوط" if on else "لا نافذة اليوم")
    except Exception as e:  # noqa: BLE001
        return f"## التقويم الصاعد: تعذر ({type(e).__name__})"


def surge_text(rows):
    if not rows:
        return "## تضخم العقود منذ آخر دورة: لا تغيّر ملحوظ (أو أول دورة اليوم)"
    return "## تضخم العقود منذ آخر دورة (زيادة الحجم، العقد، تغيّر السعر الوسط)\n" + "\n".join(
        f"- +{dv:,.0f} {m.get('under', '')} {m['side']} {m['strike']:g} ({m['expiry']}) سعره {'+' if dp >= 0 else ''}{dp:.2f}" for dv, _, m, dp in rows)


# ====================== الخبرة: الأيام المشابهة من التاريخ ======================
FEATS = ("gap", "mv", "rng", "pos", "m30")


def day_feats(a, pc, k):
    """ميزات اليوم حتى الشمعة k: a مصفوفة (n,5) o,h,l,c,v؛ pc إغلاق أمس."""
    o0, c = a[0, 0], a[k, 3]
    hi, lo = a[:k + 1, 1].max(), a[:k + 1, 2].min()
    return {"gap": o0 / pc - 1, "mv": c / o0 - 1, "rng": (hi - lo) / o0,
            "pos": (c - lo) / (hi - lo) if hi > lo else 0.5, "m30": c / a[max(k - 6, 0), 3] - 1}


def analogs(hist, today_a, pc, k, n=30):
    """hist: [(يوم، مصفوفة 78×5، إغلاق أمس)]. يعيد DataFrame لأقرب n يوماً مع ما حدث بعد الشمعة k."""
    rows = []
    for d, a, p in hist:
        f = day_feats(a, p, k)
        c = a[k, 3]
        f.update(day=d, rest=a[77, 3] / c - 1, up=a[k + 1:, 1].max() / c - 1 if k < 77 else 0.0,
                 dn=a[k + 1:, 2].min() / c - 1 if k < 77 else 0.0)
        rows.append(f)
    H = pd.DataFrame(rows)
    t = day_feats(today_a, pc, k)
    sd = H[list(FEATS)].std().replace(0, 1)
    dist = sum(((H[f] - t[f]) / sd[f]) ** 2 for f in FEATS) ** 0.5
    return H.assign(dist=dist).nsmallest(n, "dist"), t


def analog_text(A, t, k, spx):
    if A is None or not len(A):
        return "## أيام مشابهة: لا بيانات"
    pts = lambda x: x * spx  # noqa: E731
    rev = ((A.rest * t["mv"]) < 0).mean()
    tm = f"{(9 * 60 + 35 + 5 * k) // 60}:{(9 * 60 + 35 + 5 * k) % 60:02d}"
    return (f"## خبرة: أقرب {len(A)} يوماً لليوم حتى {tm} (فجوة {t['gap']:+.2%}، من الافتتاح {t['mv']:+.2%}، مدى {t['rng']:.2%}، موقع {t['pos']:.0%}) منذ 2019\n"
            f"بعدها حتى الإغلاق: صعد {(A.rest > 0).mean():.0%}، الوسيط {pts(A.rest.median()):+.1f} نقطة SPX، متوسط الحركة المطلقة {pts(A.rest.abs().mean()):.1f}؛ "
            f"وسيط أقصى صعود لاحق +{pts(A.up.median()):.1f} وأقصى هبوط لاحق {pts(A.dn.median()):.1f}؛ انعكس عن اتجاه الافتتاح {rev:.0%}.\n"
            f"أمثلة: " + "، ".join(f"{r.day} ({pts(r.rest):+.0f})" for r in A.head(6).itertuples())
            + "\n(خبرة إحصائية لأيام بشكل مشابه، ليست توقعاً؛ اجمعها مع بقية الصورة)")


HIST_CACHE = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "analog_days.pkl")


def load_hist():
    """[(يوم، مصفوفة، إغلاق أمس)] من spy_5m.csv.gz عبر catalog، مخزنة مؤقتاً."""
    import pickle
    src = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "spy_5m.csv.gz")
    if os.path.exists(HIST_CACHE) and os.path.getmtime(HIST_CACHE) >= os.path.getmtime(src):
        return pickle.load(open(HIST_CACHE, "rb"))
    import sys
    sys.path.insert(0, os.path.join(ROOT, "research"))
    import catalog as cat
    D = cat.load_days()
    days = sorted(D)
    hist = [(days[i], np.asarray(D[days[i]], float), float(D[days[i - 1]][77, 3])) for i in range(1, len(days))]
    pickle.dump(hist, open(HIST_CACHE, "wb"))
    return hist


def flow_balance(menu):
    """حجم CALL مقابل PUT لأقرب انتهاء في القائمة."""
    if not menu:
        return ""
    e = min(m["expiry"] for m in menu)
    out = []
    for u in sorted({m.get("under", "SPY") for m in menu}):
        cv = sum(float(m.get("volume") or 0) for m in menu if m["expiry"] == e and m.get("under", "SPY") == u and m["side"] == "CALL")
        pv = sum(float(m.get("volume") or 0) for m in menu if m["expiry"] == e and m.get("under", "SPY") == u and m["side"] == "PUT")
        if cv + pv:
            out.append(f"{u}: CALL {cv:,.0f} مقابل PUT {pv:,.0f} (نسبة PUT/CALL {pv / cv if cv else float('inf'):.2f})")
    return ("## توازن العقود (حجم اليوم لأقرب انتهاء ضمن ±3%): " + " | ".join(out)) if out else ""


def events_text(now):
    try:
        import macro_events as me
        today = now.date()
        ev = me.between(today, today + timedelta(days=2))
        if not ev:
            return "## أحداث اقتصادية خلال يومين: لا"
        L = ["## أحداث اقتصادية خلال يومين: " + "، ".join(f"{n} {d.isoformat()} {me.time_of(n)}" for d, n in ev)]
        for _, n in ev:
            x = me.impact_line(n, "SPY", "السوق")
            if x:
                L.append(x)
        return "\n".join(L)
    except Exception as e:  # noqa: BLE001
        return f"## الأحداث: تعذر ({type(e).__name__})"


# ====================== الجلب ======================
def fetch_bars(now, timeframe="5Min", days=7):
    import live_quotes as lq
    start = (now - timedelta(days=days)).astimezone(timezone.utc)
    q = urllib.parse.urlencode({"timeframe": timeframe, "start": start.isoformat().replace("+00:00", "Z"), "feed": "iex",
                                "limit": 10000, "adjustment": "raw"})
    rows = lq._get(f"{lq.DATA}/v2/stocks/SPY/bars?{q}").get("bars") or []
    if not rows:
        return None
    idx = pd.DatetimeIndex([pd.Timestamp(b["t"]) for b in rows]).tz_convert(now.tzinfo)
    b = pd.DataFrame({"Open": [b["o"] for b in rows], "High": [b["h"] for b in rows], "Low": [b["l"] for b in rows],
                      "Close": [b["c"] for b in rows], "Volume": [b.get("v", 0) for b in rows]}, index=idx).astype(float)
    if timeframe == "5Min":
        b = b[(b.index.time >= pd.Timestamp("09:30").time()) & (b.index.time < pd.Timestamp("16:00").time())]
    return b


def level_map(b5, price, ratio=1.0, n=6, tol=4.0, k=4):
    """H-TRUETRADER: خريطة المستويات بمستوى SPX من شموع 5د لعدة جلسات: قمم/قيعان متأرجحة (n شمعة كل جانب)
    مجمّعة ضمن tol نقطة مع عدد اللمسات، وإغلاق آخر جلسة سابقة وأعلاها وأدناها. يرجع أقرب k فوق وk تحت السعر."""
    if b5 is None or len(b5) < 2 * n + 1 or not price:
        return []
    b = b5[["High", "Low", "Close"]].astype(float) * ratio
    H, L = b["High"].values, b["Low"].values
    pts = []
    for i in range(n, len(b) - n):
        if H[i] == max(H[i - n:i + n + 1]):
            pts.append((float(H[i]), "قمة"))
        if L[i] == min(L[i - n:i + n + 1]):
            pts.append((float(L[i]), "قاع"))
    days = sorted(set(b.index.date))
    named = []
    if len(days) >= 2:
        last = [d for d in days if d < b.index[-1].date()] or days[:-1]
        y = b[b.index.date == last[-1]]
        named = [(float(y["Close"].iloc[-1]), "إغلاق أمس"), (float(y["High"].max()), "أعلى أمس"), (float(y["Low"].min()), "أدنى أمس")]
    clusters = []
    for v, kind in sorted(pts):
        if clusters and v - clusters[-1]["hi"] <= tol:
            c = clusters[-1]
            c["hi"], c["n"] = v, c["n"] + 1
            c["sum"] += v
        else:
            clusters.append({"lo": v, "hi": v, "n": 1, "sum": v, "name": ""})
    for v, name in named:
        near = [c for c in clusters if c["lo"] - tol <= v <= c["hi"] + tol]
        if near:
            near[0]["name"] = name
        else:
            clusters.append({"lo": v, "hi": v, "n": 0, "sum": v, "name": name})
    out = [{"level": round(c["sum"] / max(c["n"], 1) if c["n"] else c["lo"], 1), "lo": round(c["lo"], 1), "hi": round(c["hi"], 1),
            "touches": c["n"], "name": c["name"]} for c in clusters]
    above = sorted((x for x in out if x["level"] > price), key=lambda x: x["level"])[:k]
    below = sorted((x for x in out if x["level"] <= price), key=lambda x: -x["level"])[:k]
    return above[::-1] + below


def level_map_text(levels, price):
    if not levels:
        return "## خريطة المستويات: لا بيانات"
    L = [f"## خريطة المستويات (SPX، آخر 10 جلسات من 5د؛ اللمسات = قمم/قيعان متأرجحة عندها). السعر الآن {price:,.1f}"]
    for x in levels:
        zone = f"{x['lo']:,.1f}–{x['hi']:,.1f}" if x["hi"] - x["lo"] >= 1 else f"{x['level']:,.1f}"
        tag = "مقاومة" if x["level"] > price else "دعم"
        L.append(f"- {tag} {zone} | لمسات {x['touches']}{' | ' + x['name'] if x['name'] else ''} | يبعد {x['level'] - price:+,.1f}")
    return "\n".join(L)


def build(now, menu, spot):
    """النص الكامل لسياق المتداول. لا يرمي استثناء."""
    parts = []
    ratio = 1.0
    if isinstance(spot, dict) and spot.get("SPX") and spot.get("SPY"):
        ratio = float(spot["SPX"]) / float(spot["SPY"])
    b5 = daily = None
    try:
        b5 = fetch_bars(now, "5Min", 7)
        daily = fetch_bars(now, "1Day", 45)
        parts.append(mtf_text(b5, daily, now, ratio))
    except Exception as e:  # noqa: BLE001
        parts.append(f"## الفريمات المتعددة: تعذرت ({type(e).__name__})")
    try:  # H-TRUETRADER: خريطة المستويات لعشر جلسات
        b10 = fetch_bars(now, "5Min", 15)
        px = float(spot.get("SPX") or 0) if isinstance(spot, dict) else 0.0
        if b10 is not None and len(b10):
            px = px or float(b10["Close"].iloc[-1]) * ratio
            b10 = b10[b10.index.date >= sorted(set(b10.index.date))[-10]]
        parts.append(level_map_text(level_map(b10, px, ratio), px))
    except Exception as e:  # noqa: BLE001
        parts.append(f"## خريطة المستويات: تعذرت ({type(e).__name__})")
    parts.append(calendar_text(now, daily))
    parts.append(events_text(now))
    fb = flow_balance(menu)
    if fb:
        parts.append(fb)
    try:
        t = b5[b5.index.date == now.date()] if b5 is not None else None
        prev = [x for x in sorted(set(b5.index.date)) if x < now.date()] if b5 is not None else []
        if t is not None and len(t) >= 2 and prev:
            pc = float(b5[b5.index.date == prev[-1]]["Close"].iloc[-1])
            a = t[["Open", "High", "Low", "Close", "Volume"]].to_numpy(float)
            k = min(len(a) - 1, 76)
            A, ft = analogs([h for h in load_hist() if h[0] < now.date().isoformat()], a, pc, k)
            parts.append(analog_text(A, ft, k, float(spot.get("SPX") or 0) or float(a[k, 3]) * ratio if isinstance(spot, dict) else float(a[k, 3])))
    except Exception as e:  # noqa: BLE001
        parts.append(f"## أيام مشابهة: تعذر ({type(e).__name__})")
    try:  # ذاكرة صفقاتنا الحية (H-TRADEMEM)
        import trade_memory as tm
        parts.append(tm.live_text(now, b5))
    except Exception as e:  # noqa: BLE001
        parts.append(f"## ذاكرة الصفقات: تعذرت ({type(e).__name__})")
    try:
        st = json.load(open(SNAP, encoding="utf-8")) if os.path.exists(SNAP) else {}
        prev = st.get("snap", {}) if st.get("day") == now.date().isoformat() else {}
        parts.append(surge_text(surge(prev, menu)))
        json.dump({"day": now.date().isoformat(), "snap": snapshot(menu)}, open(SNAP, "w", encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        parts.append(f"## تضخم العقود: تعذر ({type(e).__name__})")
    return "\n\n".join(parts)
