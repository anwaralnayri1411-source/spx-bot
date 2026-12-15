#!/usr/bin/env python3
"""أدوات «المتداول الحقيقي» B (H-BTOOLS، مسجّل في CLAUDE.md 5/12/2026 بطلب المستخدم).

B لا يُعطى صورة جاهزة فقط؛ يستدعي ما يحتاجه في كل قرار (Claude tool use):
  chart       شموع SPY لأي فريم (×النسبة = SPX)
  indicator   مؤشر يختاره بمعاملاته (RSI، EMA، SMA، VWAP، MACD، ATR، ADX، بولنجر، بروفايل الحجم، FVG، نطاق أول 30د، قمة/قاع اليوم وأمس)
  levels      خريطة المستويات لعشر جلسات + الجدران والغاما
  news        أخبار اليوم والأحداث القادمة وأثرها التاريخي
  contracts   العقود المتاحة (سعر الطلب ≤ 5$ فقط)
  backtest    يختبر فكرته فوراً على تاريخ SPY 5د منذ 2019 (قلب التعلّم)
  playbook    دفتر استراتيجياته: لا يُكتب فيه إلا ما اختُبر، ومعه نتيجته الحية
الحساب صافٍ وقابل للاختبار؛ الجلب في _bars وحدها. أي فشل يرجع نصاً «تعذر» ولا يوقف القرار.
"""
import json
import math
import os
from datetime import datetime, timedelta
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
PLAYBOOK = os.path.join(ROOT, "ai_trader_b_playbook.json")
BT_LOG = os.path.join(ROOT, "ai_trader_b_backtests.jsonl")
TF = {"1m": ("1Min", 2), "5m": ("5Min", 7), "15m": ("15Min", 15), "1h": ("1Hour", 30), "1d": ("1Day", 300)}
FEATURES = {
    "move_pct": "تغير السعر من افتتاح اليوم %",
    "day_pct": "تغير السعر عن إغلاق أمس %",
    "gap_pct": "فجوة الافتتاح عن إغلاق أمس %",
    "m30_pct": "تغير آخر 30 دقيقة %",
    "bar_pct": "تغير آخر شمعة 5د %",
    "rsi": "RSI 14 على 5د",
    "vwap_dist_pct": "بُعد السعر عن VWAP اليوم %",
    "ema_trend": "1 إن EMA9 فوق EMA21 على 5د، وإلا -1",
    "orb": "1 فوق قمة أول 30د، -1 تحت قاعها، 0 داخلها (بعد 10:00)",
    "range_pct": "مدى اليوم حتى الآن (قمة−قاع)/الافتتاح %",
    "dist_high_pct": "بُعد السعر تحت قمة اليوم % (≤0)",
    "dist_low_pct": "بُعد السعر فوق قاع اليوم % (≥0)",
    "prev_day_pct": "تغير يوم أمس %",
    "down_days": "عدد الإغلاقات الهابطة المتتالية قبل اليوم",
    "weekday": "يوم الأسبوع 0=الاثنين … 4=الجمعة",
    "dist_pdh_pct": "بُعد السعر عن قمة أمس % (موجب = فوقها، سالب = تحتها)",
    "dist_pdl_pct": "بُعد السعر عن قاع أمس % (موجب = فوقه، سالب = تحته)",
}

_S = lambda d: {"type": "string", "description": d}          # noqa: E731
_N = lambda d: {"type": "number", "description": d}          # noqa: E731
TOOLS = [
    {"name": "library", "description": "مكتبتك: الدروس والدراسات التي أعطتك إياها الإدارة واختباراتنا ونتائجها. بلا name: القائمة. "
     "بـname: نص الملف (6000 حرف من offset).",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string", "description": "اسم الملف كما في القائمة"},
                                                      "offset": {"type": "integer"}}}},
    {"name": "world", "description": "الوضع العالمي الآن: أوروبا، آسيا، الدولار وغيرها منذ إغلاقها السابق (ياهو، متأخر ~15د)، "
     "وبطاقة شاشات 09:00 ودقة كل شاشة الحية.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "screens", "description": "لوحة الشاشات الحية (H-SCREENS): رأي كل شاشة الآن (صعود/هبوط/محايد) ودقتها المقيسة بعد 30 دقيقة "
     "في أيام الاتجاه وأيام التذبذب، مع علامات الحكم. الشرح في المكتبة: screens_guide_ar.md. اختيارية.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "calc", "description": "حاسبة العقد (طلبك): لعقد من قائمتك، كم يصبح سعره لو تحرك SPX عدد نقاط خلال دقائق، وعند حركة وقفك، "
                                    "وبلا حركة (التآكل)، وكم نقطة SPX يحتاج ليغطي الفرق بين العرض والطلب والتآكل. تقدير نظري بتذبذب ضمني من الوسط.",
     "input_schema": {"type": "object", "required": ["symbol"], "properties": {
         "symbol": _S("رمز العقد كما في contracts"), "move": _N("حركة SPX المتوقعة بالنقاط في صالحك"),
         "stop_move": _N("حركة SPX ضدك عند وقفك بالنقاط"), "minutes": _N("المدة بالدقائق (افتراضي 30)")}}},
    {"name": "autopsy", "description": "تشريح صفقاتك المغلقة (طلبك): لكل صفقة أقصى صعود وهبوط مرّ به العقد بعد دخولك ووقته، وخروجك، "
                                       "ونتيجة شبكة أوقاف 20/30/40% وأهداف 40/100/150% على المسارات نفسها بالدولار مقارنة بنتيجتك.",
     "input_schema": {"type": "object", "properties": {"last": {"type": "integer", "description": "آخر كم صفقة (افتراضي 40)"}}}},
    {"name": "similar", "description": "الأيام المشابهة (طلبك): أقرب 10 أيام تاريخية (SPY منذ 2019) لشكل اليوم حتى الآن، وماذا فعلت بقية اليوم، "
                                       "مقابل كل الأيام عند الشمعة نفسها، مع دقة الطريقة التاريخية مقابل المعدل. "
                                       "لاختبارها على يوم ماضٍ: date وtime (تُستعمل الأيام قبله فقط).",
     "input_schema": {"type": "object", "properties": {"date": _S("يوم ماضٍ YYYY-MM-DD (اختياري)"), "time": _S("HH:MM نيويورك (مع date)")}}},
    {"name": "daytype", "description": "نوع اليوم (طلبك): نسبة الأيام المشابهة التي انتهت «اتجاهاً» مقابل المعدل، مع دقة هذا التقدير تاريخياً. "
                                       "لاختباره على يوم ماضٍ: date وtime، ويُعرض ما حدث فعلاً.",
     "input_schema": {"type": "object", "properties": {"date": _S("يوم ماضٍ YYYY-MM-DD (اختياري)"), "time": _S("HH:MM نيويورك (مع date)")}}},
    {"name": "orderflow", "description": "الأوردر فلو على ES من شريط الصفقات (جهة المنفّذ): اتجاه الساعة، آخر قاعين وقمتين حقيقيين على 15د "
                                         "بالدلتا التراكمية (CVD) عندهما، هل هناك تباعد وقرب مستويات 10 أيام، وهل اكتملت الإشارة المختبرة "
                                         "(H-CVDMATAR: نجحت تاريخياً على 15د، 39 صفقة +0.49R). الشرح في المكتبة: orderflow_guide_ar.md.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "quote", "description": "أسعار أي رموز أمريكية الآن (أسهم وصناديق، وSPX): السعر وتغير اليوم ومن الافتتاح وأعلى/أدنى اليوم "
     "وآخر عناوينها المهمة. بلا رموز: أوزان أكبر شركات S&P 500 لتبحث منها عن القياديات المؤثرة. لاختيار ما تضعه في عيونك (watch).",
     "input_schema": {"type": "object", "properties": {"symbols": {"type": "array", "items": {"type": "string"}}}}},
    {"name": "chart", "description": "شموع SPY (O,H,L,C,V) لفريم تختاره. اضرب في نسبة SPX/SPY للتحويل.",
     "input_schema": {"type": "object", "required": ["tf"], "properties": {
         "tf": {"type": "string", "enum": list(TF)}, "n": {"type": "integer", "description": "عدد الشموع الأخيرة (≤80)"}}}},
    {"name": "indicator", "description": "يحسب مؤشراً على شموع SPY ويرجع آخر القيم مع قراءة. "
                                         "الأسماء: rsi, ema, sma, vwap, macd, atr, adx, bbands, profile, fvg, orb, day_levels.",
     "input_schema": {"type": "object", "required": ["name", "tf"], "properties": {
         "name": {"type": "string", "enum": ["rsi", "ema", "sma", "vwap", "macd", "atr", "adx", "bbands", "profile", "fvg", "orb", "day_levels"]},
         "tf": {"type": "string", "enum": list(TF)}, "period": {"type": "integer", "description": "الفترة (افتراضي حسب المؤشر)"}}}},
    {"name": "levels", "description": "خريطة مستويات SPX لعشر جلسات (دعوم ومقاومات بعدد مرات الاختبار) + الجدران والغاما ونقطة الانقلاب.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "news", "description": "today: أخبار الليل والصباح وأوزان السوق الثقيلة. week: الأحداث الاقتصادية 7 أيام بأثرها التاريخي على السوق.",
     "input_schema": {"type": "object", "required": ["scope"], "properties": {"scope": {"type": "string", "enum": ["today", "week"]}}}},
    {"name": "contracts", "description": "العقود المتاحة لك (سعر الطلب ≤ 5$ فقط) مرتبة بالقرب من السعر: الرمز، السترايك، الانتهاء، العرض، الطلب، الدلتا، IV، الحجم، OI.",
     "input_schema": {"type": "object", "required": ["under", "side"], "properties": {
         "under": {"type": "string", "enum": ["SPY", "SPX"]}, "side": {"type": "string", "enum": ["CALL", "PUT"]},
         "expiry": {"type": "string", "enum": ["nearest", "next", "any"]}, "n": {"type": "integer", "description": "العدد (≤20)"}}}},
    {"name": "backtest", "description": "يختبر فكرة دخول على تاريخ SPY 5د منذ 2019: أول شمعة في النافذة تحقق كل الشروط = دخول بإغلاقها، "
                                        "ثم الخروج بالهدف أو الوقف أو وقت الخروج، مع خروج جزئي اختياري وإعادة دخول بعد الوقف بإشارة جديدة. "
                                        "القياس بحركة SPY أو بسعر العقد نفسه (measure=contract: دلتا وانتهاء وفرق عرض/طلب، تسعير نظري). يقارنها بالدخول الساذج أول النافذة كل يوم. "
                                        "الشروط على هذه الخصائص: " + "؛ ".join(f"{k}: {v}" for k, v in FEATURES.items()),
     "input_schema": {"type": "object", "required": ["direction", "conditions", "from", "to", "exit"], "properties": {
         "direction": {"type": "string", "enum": ["up", "down"], "description": "up = CALL، down = PUT"},
         "conditions": {"type": "array", "items": {"type": "object", "required": ["feature", "op", "value"], "properties": {
             "feature": {"type": "string", "enum": list(FEATURES)}, "op": {"type": "string", "enum": [">", "<", ">=", "<="]},
             "value": {"type": "number"}}}},
         "from": _S("بداية نافذة الدخول HH:MM نيويورك"), "to": _S("نهاية نافذة الدخول HH:MM"),
         "target_pct": _N("الهدف % من سعر الدخول — سعر العقد إن measure=contract (0 = بلا هدف)"),
         "stop_pct": _N("الوقف % من سعر الدخول — سعر العقد إن measure=contract (0 = بلا وقف)"),
         "exit": _S("وقت الخروج HH:MM إن لم يُضرب هدف أو وقف"), "years": {"type": "integer", "description": "عدد السنوات الأخيرة 1–8 (افتراضي 3)"},
         "measure": {"type": "string", "enum": ["underlying", "contract"], "description": "underlying (افتراضي): % من حركة SPY. contract: % من سعر العقد نفسه (نظري)"},
         "contract": {"type": "object", "description": "مع measure=contract: العقد", "properties": {
             "delta": _N("دلتا العقد عند الدخول 0.05–0.95 (افتراضي 0.5)"), "dte": {"type": "integer", "description": "0 أو 1"},
             "spread_pct": _N("الفرق بين العرض والطلب % من الوسط (افتراضي 3 للدلتا ≥0.4 و6 لما دونها)"),
             "iv_mult": _N("مضاعف التذبذب (افتراضي 1.0)")}},
         "trail_pct": _N("وقف متحرك: الخروج إذا تراجع المقياس هذا العدد من النقاط المئوية عن أعلى قمة بعد الدخول (0 = بلا)"),
         "trail_start_pct": _N("لا يبدأ الوقف المتحرك قبل ربح بهذه النسبة (افتراضي 0)"),
         "partial_pct": _N("نسبة تُباع عند الهدف الأول 0–99 (0 = بلا جزئي)"), "partial_at_pct": _N("الهدف الأول بالمقياس نفسه"),
         "breakeven_after_partial": {"type": "boolean", "description": "بعد الجزئي يصبح وقف الباقي عند الدخول"},
         "reentry": {"type": "string", "enum": ["none", "after_stop"], "description": "after_stop: بعد الوقف يُسمح بدخول جديد عند إشارة جديدة (الشروط تسقط ثم تعود، مثل ارتداد السوق)"},
         "max_entries": {"type": "integer", "description": "أقصى دخول في اليوم 1–3"}}}},
    {"name": "playbook", "description": "دفتر استراتيجياتك. read: كل استراتيجية بنتيجتها التاريخية والحية. "
                                        "write: تسجيل استراتيجية (لا تُقبل بلا backtest_id من اختبار أجريته). retire: إيقاف استراتيجية مع السبب.",
     "input_schema": {"type": "object", "required": ["action"], "properties": {
         "action": {"type": "string", "enum": ["read", "write", "retire"]}, "name": _S("اسم قصير فريد"),
         "idea": _S("الفكرة: شرط الدخول والخروج بكلامك"), "when": _S("متى تصلح (نوع اليوم، الوقت، الظرف)"),
         "backtest_id": _S("رقم الاختبار مثل BT-1207-1015-1"), "reason": _S("سبب الإيقاف")}}},
]


# ====================== الشموع والمؤشرات ======================
def _bars(ctx, tf):
    """شموع SPY من Alpaca، مخزنة في ctx للدورة نفسها."""
    key = f"bars_{tf}"
    if key not in ctx:
        import trader_context as tc
        name, days = TF[tf]
        b = tc.fetch_bars(ctx["now"], name, days)
        if b is not None and tf in ("1m", "15m"):
            b = b[(b.index.time >= pd.Timestamp("09:30").time()) & (b.index.time < pd.Timestamp("16:00").time())]
        ctx[key] = b
    return ctx[key]


def rsi(c, n=14):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)          # بلا هبوط = 100


def atr(b, n=14):
    pc = b["Close"].shift()
    tr = pd.concat([b["High"] - b["Low"], (b["High"] - pc).abs(), (b["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def adx(b, n=14):
    up, dn = b["High"].diff(), -b["Low"].diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=b.index)
    mdm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=b.index)
    a = atr(b, n)
    pdi = 100 * pdm.ewm(alpha=1 / n, adjust=False).mean() / a
    mdi = 100 * mdm.ewm(alpha=1 / n, adjust=False).mean() / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False).mean(), pdi, mdi


def day_vwap(b):
    tp = (b["High"] + b["Low"] + b["Close"]) / 3
    g = b.index.date
    return (tp * b["Volume"]).groupby(g).cumsum() / b["Volume"].groupby(g).cumsum().replace(0, np.nan)


def fvgs(b, k=5):
    """آخر k فجوات قيمة عادلة (ثلاث شموع) لم تُملأ."""
    out = []
    H, L = b["High"].to_numpy(), b["Low"].to_numpy()
    for i in range(2, len(b)):
        if L[i] > H[i - 2]:
            lo, hi, kind = H[i - 2], L[i], "صاعدة"
        elif H[i] < L[i - 2]:
            lo, hi, kind = H[i], L[i - 2], "هابطة"
        else:
            continue
        later = b.iloc[i + 1:]
        filled = bool(len(later)) and ((later["Low"] <= lo).any() if kind == "صاعدة" else (later["High"] >= hi).any())
        if not filled:
            out.append(f"{kind} {lo:.2f}–{hi:.2f} ({b.index[i]:%m-%d %H:%M})")
    return out[-k:]


def indicator_text(b, name, period=None, now=None):
    if b is None or not len(b):
        return "لا شموع."
    c = b["Close"]
    last = float(c.iloc[-1])
    if name == "rsi":
        n = period or 14
        r = rsi(c, n)
        return f"RSI{n}: آخر 6 = {', '.join(f'{x:.0f}' for x in r.tail(6))} (السعر {last:.2f})"
    if name in ("ema", "sma"):
        n = period or 20
        m = c.ewm(span=n, adjust=False).mean() if name == "ema" else c.rolling(n).mean()
        return f"{name.upper()}{n} = {m.iloc[-1]:.2f}؛ السعر {last:.2f} ({'فوقه' if last > m.iloc[-1] else 'تحته'})؛ ميله آخر 5 شموع {m.iloc[-1] - m.iloc[-6]:+.2f}"
    if name == "vwap":
        v = day_vwap(b)
        return f"VWAP اليوم = {v.iloc[-1]:.2f}؛ السعر {last:.2f} ({(last / v.iloc[-1] - 1) * 100:+.2f}%)"
    if name == "macd":
        m = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
        s = m.ewm(span=9, adjust=False).mean()
        h = m - s
        return f"MACD {m.iloc[-1]:.3f} الإشارة {s.iloc[-1]:.3f} الهيستوغرام آخر 5: {', '.join(f'{x:+.3f}' for x in h.tail(5))}"
    if name == "atr":
        n = period or 14
        a = atr(b, n)
        return f"ATR{n} = {a.iloc[-1]:.3f} ({a.iloc[-1] / last * 100:.2f}% من السعر)"
    if name == "adx":
        n = period or 14
        a, p, m = adx(b, n)
        return f"ADX{n} = {a.iloc[-1]:.0f} (+DI {p.iloc[-1]:.0f} / -DI {m.iloc[-1]:.0f})؛ ≥25 اتجاه، <20 تذبذب"
    if name == "bbands":
        n = period or 20
        m, s = c.rolling(n).mean(), c.rolling(n).std()
        up, lo = m.iloc[-1] + 2 * s.iloc[-1], m.iloc[-1] - 2 * s.iloc[-1]
        return f"بولنجر {n}: علوي {up:.2f} أوسط {m.iloc[-1]:.2f} سفلي {lo:.2f}؛ موضع السعر {(last - lo) / (up - lo) * 100 if up > lo else 50:.0f}% من العرض"
    if name == "profile":
        import trader_context as tc
        days = sorted(set(b.index.date))
        L = []
        for d in days[-2:]:
            p = tc.volume_profile(b[b.index.date == d])
            if p:
                L.append(f"{d}: POC {p[0]:.2f} VAL {p[1]:.2f} VAH {p[2]:.2f}")
        return "بروفايل الحجم: " + (" | ".join(L) or "تعذر")
    if name == "fvg":
        f = fvgs(b.tail(150))
        return "فجوات FVG غير المملوءة: " + ("؛ ".join(f) or "لا")
    days = sorted(set(b.index.date))
    t = b[b.index.date == days[-1]]
    if name == "orb":
        o = t.iloc[:6] if len(t) >= 6 else t
        return f"نطاق أول 30د: {o['Low'].min():.2f}–{o['High'].max():.2f}؛ السعر {last:.2f}"
    if name == "day_levels":
        y = b[b.index.date == days[-2]] if len(days) > 1 else None
        s = f"اليوم: قمة {t['High'].max():.2f} قاع {t['Low'].min():.2f} افتتاح {t['Open'].iloc[0]:.2f}"
        if y is not None and len(y):
            s += f" | أمس: قمة {y['High'].max():.2f} قاع {y['Low'].min():.2f} إغلاق {y['Close'].iloc[-1]:.2f}"
        return s
    return "مؤشر غير معروف."


# ====================== المختبر ======================
_FEAT = {}


def features(hist):
    """مصفوفات (أيام×78) لكل خاصية من [(يوم، مصفوفة 78×5، إغلاق أمس)]. محسوبة مرة واحدة."""
    key = (len(hist), hist[-1][0] if hist else "")
    if _FEAT.get("key") == key:
        return _FEAT["f"]
    A = np.stack([h[1] for h in hist]).astype(float)            # D×78×5
    pc = np.array([h[2] for h in hist], float)
    D = len(hist)
    O, H, L, C, V = (A[:, :, i] for i in range(5))
    cs = pd.Series(C.reshape(-1))
    f = {"C": C, "H": H, "L": L, "days": [h[0] for h in hist]}
    f["move_pct"] = (C / O[:, :1] - 1) * 100
    f["day_pct"] = (C / pc[:, None] - 1) * 100
    f["gap_pct"] = np.repeat(((O[:, 0] / pc - 1) * 100)[:, None], 78, 1)
    prev = np.concatenate([[np.nan], C.reshape(-1)[:-1]]).reshape(D, 78)
    f["bar_pct"] = (C / prev - 1) * 100
    p6 = np.concatenate([[np.nan] * 6, C.reshape(-1)[:-6]]).reshape(D, 78)
    f["m30_pct"] = (C / p6 - 1) * 100
    f["rsi"] = rsi(cs).to_numpy().reshape(D, 78)
    f["ema_trend"] = np.where((cs.ewm(span=9, adjust=False).mean() > cs.ewm(span=21, adjust=False).mean()).to_numpy(), 1.0, -1.0).reshape(D, 78)
    tp = (H + L + C) / 3
    vw = np.cumsum(tp * V, 1) / np.where(np.cumsum(V, 1) > 0, np.cumsum(V, 1), np.nan)
    f["vwap_dist_pct"] = (C / vw - 1) * 100
    hh, ll = np.maximum.accumulate(H, 1), np.minimum.accumulate(L, 1)
    f["range_pct"] = (hh - ll) / O[:, :1] * 100
    f["dist_high_pct"] = (C / hh - 1) * 100
    f["dist_low_pct"] = (C / ll - 1) * 100
    oh, ol = H[:, :6].max(1, keepdims=True), L[:, :6].min(1, keepdims=True)
    orb = np.where(C > oh, 1.0, np.where(C < ol, -1.0, 0.0))
    orb[:, :6] = 0.0
    f["orb"] = orb
    pdp = np.concatenate([[np.nan], (pc[1:] / pc[:-1] - 1) * 100])
    f["prev_day_pct"] = np.repeat(pdp[:, None], 78, 1)
    dd = np.zeros(D)
    for i in range(1, D):
        dd[i] = dd[i - 1] + 1 if pc[i] < pc[i - 1] else 0      # أمس أغلق تحت ما قبله
    f["down_days"] = np.repeat(dd[:, None], 78, 1)
    wd = np.array([datetime.fromisoformat(str(d)[:10]).weekday() for d in f["days"]], float)
    f["weekday"] = np.repeat(wd[:, None], 78, 1)
    pdh = np.concatenate([[np.nan], H.max(1)[:-1]])
    pdl = np.concatenate([[np.nan], L.min(1)[:-1]])
    f["dist_pdh_pct"] = (C / pdh[:, None] - 1) * 100
    f["dist_pdl_pct"] = (C / pdl[:, None] - 1) * 100
    lr = np.log(pc[1:] / pc[:-1])                                  # إغلاقات معروفة قبل اليوم: pc[i] = إغلاق أمس
    vol = np.full(D, np.nan)
    for i in range(21, D):
        vol[i] = np.std(lr[i - 20:i], ddof=1) * np.sqrt(252)   # 20 عائداً يومياً حتى إغلاق أمس
    f["vol"] = np.maximum(np.nan_to_num(vol, nan=0.16), 0.08)
    _FEAT.update(key=key, f=f)
    return f


def _slot(hm):
    h, m = (int(x) for x in hm.split(":"))
    return max(0, min(77, ((h * 60 + m) - 570) // 5))      # الشمعة التي تبدأ عند الوقت (09:30 = 0)


_TMIN = 252 * 390                     # زمن التداول بالدقائق في السنة (كما في research/option_buyer_cost.py)


def _ncdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _bs(S, K, T, sig, call):
    T = max(T, 1e-7)
    d1 = (math.log(S / K) + 0.5 * sig * sig * T) / (sig * math.sqrt(T))
    c = S * _ncdf(d1) - K * _ncdf(d1 - sig * math.sqrt(T))
    return max(c if call else c - S + K, 0.0)


def _mins_left(j, dte):
    return 390 - 5 * (j + 1) + 390 * dte            # من إغلاق الشمعة j حتى إغلاق يوم الانتهاء


class _Leg:
    """مقياس الصفقة: حركة السعر % (underlying) أو سعر العقد % (contract، بلاك-شولز نظري)."""

    def __init__(self, f, d, s, up, opt):
        self.f, self.d, self.up, self.opt = f, d, up, opt
        e = float(f["C"][d, s])
        self.e = e
        if opt:
            self.sig, self.dte = float(f["vol"][d]) * opt["iv_mult"], opt["dte"]
            T = _mins_left(s, self.dte) / _TMIN
            z = NormalDist().inv_cdf(min(max(opt["delta"], 0.05), 0.95))
            z = z if up else -z                          # دلتا البوت سالبة: نفس البعد على الجهة الأخرى
            self.K = e * math.exp(-(z * self.sig * math.sqrt(T) - 0.5 * self.sig ** 2 * T))
            self.h = opt["half_spread"]
            self.m0 = _bs(e, self.K, T, self.sig, up)
            self.ask = self.m0 * (1 + self.h)

    def mid_pct(self, S, j):
        if not self.opt:
            return (S / self.e - 1) * 100 * (1 if self.up else -1)
        m = _bs(S, self.K, _mins_left(j, self.dte) / _TMIN, self.sig, self.up)
        return (m / max(self.m0, 1e-9) - 1) * 100

    def fill(self, pct):
        """العائد المنفَّذ: في العقد البيع بسعر العرض (الوسط − نصف الفرق) مقابل الشراء بالطلب."""
        if not self.opt:
            return pct
        m = self.m0 * (1 + pct / 100)
        return (m * (1 - self.h) / max(self.ask, 1e-9) - 1) * 100

    def extremes(self, j):
        H, L = float(self.f["H"][self.d, j]), float(self.f["L"][self.d, j])
        a, b = self.mid_pct(H, j), self.mid_pct(L, j)
        return max(a, b), min(a, b)                    # (أفضل، أسوأ) داخل الشمعة


def _run_trade(f, d, s, up, rules, ex, opt):
    """صفقة واحدة من إغلاق الشمعة s. يرجع (عائد منفذ %، شمعة الخروج، هل ضُرب الوقف، سعر الطلب أو None)."""
    leg = _Leg(f, d, s, up, opt)
    tgt, stp, p_pct, p_at, be = rules[:5]
    trail, t_on = (rules[5], rules[6]) if len(rules) > 5 else (0.0, 0.0)
    left, got, part, peak = 1.0, 0.0, False, 0.0
    for j in range(s + 1, ex + 1):
        fav, adv = leg.extremes(j)
        cur_stop = (0.0 if (part and be) else (-stp if stp else None))
        trailed = False
        if trail and peak >= t_on and peak > 0:                 # الوقف المتحرك من قمة الشموع السابقة (بطلب B 13/12)
            ts = peak - trail
            if cur_stop is None or ts > cur_stop:
                cur_stop, trailed = ts, True
        if cur_stop is not None and adv <= cur_stop:           # الوقف أولاً إن ضُرب مع الهدف في الشمعة نفسها (تحفظاً)
            got += left * leg.fill(cur_stop)
            return got, j, (cur_stop < 0) if trailed else (not part or not be), getattr(leg, "ask", None)
        peak = max(peak, fav)
        if p_pct and not part and fav >= p_at:
            got += p_pct * leg.fill(p_at)
            left -= p_pct
            part = True
            fav = -1e9                                          # الهدف الثاني يُقاس من الشمعة التالية
        if tgt and fav >= tgt:
            got += left * leg.fill(tgt)
            return got, j, False, getattr(leg, "ask", None)
    got += left * leg.fill(leg.mid_pct(float(f["C"][d, ex]), ex))
    return got, ex, False, getattr(leg, "ask", None)


def _sim(f, rows, mask, up, rules, ex, opt, reentry, max_entries):
    """لكل يوم: أول إشارة = دخول. reentry=after_stop: بعد الوقف يُسمح بدخول جديد فقط عند إشارة جديدة
    (الشروط تسقط ثم تعود) — لا يمنع الشراء بعد ارتداد السوق، ولا يكرر الدخول في الإشارة نفسها."""
    out = []
    for d in rows:
        m, s, n = mask[d], int(np.argmax(mask[d])), 0
        while s is not None and n < max_entries:
            r, j, stopped, ask = _run_trade(f, d, s, up, rules, ex, opt)
            out.append((f["days"][d], float(r), ask, n > 0))
            n += 1
            if not (reentry == "after_stop" and stopped):
                break
            s = None
            armed = not m[j]                                     # إشارة جديدة: لا بد أن تسقط الشروط بعد الوقف ثم تعود
            for k in range(j + 1, len(m)):
                if not m[k]:
                    armed = True
                elif armed:
                    s = k
                    break
            if s is not None and s >= ex:
                s = None
    return out


def _stats(tr):
    if not tr:
        return {"n": 0}
    r = np.array([x[1] for x in tr])
    return {"n": len(r), "win": round(float((r > 0).mean() * 100), 1), "avg": round(float(r.mean()), 3),
            "med": round(float(np.median(r)), 3), "worst": round(float(r.min()), 2), "best": round(float(r.max()), 2)}


def _opt_spec(spec):
    c = spec.get("contract")
    if not isinstance(c, dict) or spec.get("measure") != "contract":
        return None
    dl = abs(float(c.get("delta") or 0.5))
    hs = c.get("spread_pct")
    hs = (float(hs) / 2 / 100) if hs not in (None, "") else (0.015 if dl >= 0.4 else 0.03)
    return {"delta": dl, "dte": 1 if int(c.get("dte") or 0) >= 1 else 0, "half_spread": hs,
            "iv_mult": float(c.get("iv_mult") or 1.0)}


def backtest(spec, hist, spx_ratio=10.0):
    """(نص، ملخص). لا تطلع على المستقبل: الشروط حتى إغلاق شمعة الدخول، والدخول بإغلاقها."""
    years = max(1, min(8, int(spec.get("years") or 3)))
    hist = hist[-252 * years:]
    f = features(hist)
    D = len(hist)
    a, b, ex = _slot(spec.get("from") or "09:45"), _slot(spec.get("to") or "15:00"), _slot(spec.get("exit") or "15:50")
    ex = max(ex, b + 1) if ex <= b else ex
    ex = min(ex, 77)
    mask = np.zeros((D, 78), bool)
    mask[:, a:b + 1] = True
    ops = {">": np.greater, "<": np.less, ">=": np.greater_equal, "<=": np.less_equal}
    for c in spec.get("conditions") or []:
        if c.get("feature") not in FEATURES or c.get("op") not in ops:
            return f"شرط غير مفهوم: {c}", None
        x = f[c["feature"]]
        mask &= ~np.isnan(x) & ops[c["op"]](np.where(np.isnan(x), 0, x), float(c["value"]))
    rows = np.where(mask.any(1))[0]
    up = spec.get("direction") != "down"
    opt = _opt_spec(spec)
    tgt, stp = float(spec.get("target_pct") or 0), float(spec.get("stop_pct") or 0)
    p_pct = min(max(float(spec.get("partial_pct") or 0), 0), 100) / 100
    p_at = float(spec.get("partial_at_pct") or 0)
    if not (p_pct and p_at > 0) or p_pct >= 1:
        p_pct = 0.0
    rules = (tgt, stp, p_pct, p_at, bool(spec.get("breakeven_after_partial")),
             max(float(spec.get("trail_pct") or 0), 0.0), max(float(spec.get("trail_start_pct") or 0), 0.0))
    reentry = spec.get("reentry") if spec.get("reentry") in ("none", "after_stop") else "none"
    max_e = max(1, min(3, int(spec.get("max_entries") or (2 if reentry == "after_stop" else 1))))
    tr = _sim(f, rows, mask, up, rules, ex, opt, reentry, max_e)
    n_tr = len(tr)
    naive = np.zeros((D, 78), bool)
    naive[:, a] = True
    base = _sim(f, np.arange(D), naive, up, rules, ex, opt, "none", 1)
    s, sb = _stats(tr), _stats(base)
    unit = "% من سعر العقد" if opt else "%"
    by_year = {}
    for d, r, *_ in tr:
        by_year.setdefault(str(d)[:4], []).append(r)
    L = [f"الفترة {hist[0][0]} → {hist[-1][0]} ({D} يوماً). الإشارة ظهرت في {len(rows)} يوماً ({len(rows) / max(D, 1) * 100:.0f}%)."]
    if opt:
        L.append(f"المقياس: سعر العقد {'CALL' if up else 'PUT'} دلتا {opt['delta']:.2f} {opt['dte']}DTE، شراء بالطلب وبيع بالعرض "
                 f"(نصف الفرق {opt['half_spread'] * 100:.1f}%)، الهدف/الوقف/الجزئي بنسبة من سعر العقد.")
    if s["n"]:
        pts = "" if opt else f" (≈{s['avg'] * spx_ratio * float(f['C'][-1, -1]) / 100:+.1f} نقطة SPX)"
        L.append(f"فكرتك: {s['n']} صفقة، رابحة {s['win']}%، المتوسط {s['avg']:+.3f}{unit}{pts}، "
                 f"الوسيط {s['med']:+.3f}، الأسوأ {s['worst']:+.2f}، الأفضل {s['best']:+.2f}")
        L.append("حسب السنة: " + " | ".join(f"{y}: {len(v)} صفقة، {np.mean(np.array(v) > 0) * 100:.0f}% رابحة، {np.mean(v):+.3f}"
                                         for y, v in sorted(by_year.items())))
        re_ = [x[1] for x in tr if x[3]]
        if reentry == "after_stop":
            L.append(f"إعادة الدخول بعد الوقف بإشارة جديدة: {len(re_)} صفقة"
                     + (f"، رابحة {np.mean(np.array(re_) > 0) * 100:.0f}%، المتوسط {np.mean(re_):+.3f}{unit}" if re_ else ""))
        if p_pct:
            L.append(f"خروج جزئي: {p_pct * 100:.0f}% عند +{p_at:g}{unit}"
                     + ("، والباقي وقفه عند الدخول" if rules[4] else "") + ".")
        if rules[5]:
            L.append(f"وقف متحرك: {rules[5]:g} نقطة تحت أعلى قمة" + (f"، يبدأ بعد +{rules[6]:g}{unit}" if rules[6] else "") + ".")
        if opt:
            asks = np.array([x[2] for x in tr if x[2] is not None])
            if len(asks):
                L.append(f"سعر الطلب النظري عند الدخول: الوسيط {np.median(asks):.2f}$، و{(asks > 5).mean() * 100:.0f}% منها فوق 5$.")
    else:
        L.append("لا صفقات: الشروط لم تجتمع أبداً.")
    L.append(f"المقارنة (دخول ساذج {spec.get('from') or '09:45'} كل يوم بالخروج نفسه): رابحة {sb.get('win', 0)}%، المتوسط {sb.get('avg', 0):+.3f}{unit}")
    if opt:
        L.append("تنبيه: سعر العقد هنا نظري (بلاك-شولز بتذبذب محقق 20 يوماً من تاريخ SPY)، لا أسعار عقود تاريخية حقيقية؛ "
                 "يصلح لمقارنة الأفكار ببعضها لا للدولار الدقيق." + (" العينة < 30 صفقة ضعيفة." if n_tr < 30 else ""))
    else:
        L.append("تنبيه: النتيجة بحركة السعر لا بسعر العقد؛ للعقد استعمل measure=contract. " +
                 ("العينة < 30 صفقة ضعيفة، و" if n_tr < 30 else "") + "تفوّق أقل من 0.05% على الساذج قد يكون صدفة.")
    return "\n".join(L), {"idea": s, "naive": sb}


def bt_save(spec, summary, now, path=None):
    path = path or BT_LOG
    n = 1
    if os.path.exists(path):
        n = sum(1 for _ in open(path, encoding="utf-8")) + 1
    bid = f"BT-{now:%m%d-%H%M}-{n}"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"id": bid, "time": now.isoformat(timespec="minutes"), "spec": spec, **summary}, ensure_ascii=False) + "\n")
    return bid


def bt_get(bid, path=None):
    path = path or BT_LOG
    if not os.path.exists(path):
        return None
    for line in open(path, encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("id") == bid:
            return r
    return None


# ====================== الدفتر ======================
def pb_load(path=None):
    try:
        return json.load(open(path or PLAYBOOK, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"strategies": []}


def pb_save(pb, path=None):
    json.dump(pb, open(path or PLAYBOOK, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def live_stats(name, closed):
    r = [c["pnl"] for c in closed or [] if c.get("playbook") == name]
    if not r:
        return "لم تُستعمل حياً بعد"
    w = sum(1 for x in r if x > 0)
    return f"حياً: {len(r)} صفقة، رابحة {w / len(r) * 100:.0f}%، صافي {sum(r):+.0f}$"


def playbook(args, now, closed, path=None, bt_path=None):
    pb = pb_load(path)
    act = args.get("action")
    if act == "read":
        act_s = [s for s in pb["strategies"] if s.get("status") == "active"]
        if not act_s:
            return "دفترك فارغ. اختبر فكرة بـbacktest ثم سجّلها."
        return "\n".join(f"- {s['name']} ({s['added']}): {s['idea']} | متى: {s['when']} | تاريخياً: {s['bt']} | {live_stats(s['name'], closed)}"
                         for s in act_s)
    name = (args.get("name") or "").strip()
    if not name:
        return "الاسم مطلوب."
    if act == "write":
        bt = bt_get(args.get("backtest_id") or "", bt_path)
        if not bt:
            return "مرفوض: لا اختبار بهذا الرقم. اختبر فكرتك بـbacktest أولاً واستعمل الرقم الذي يرجع."
        i = bt.get("idea") or {}
        if not i.get("n"):
            return "مرفوض: الاختبار بلا صفقات."
        summ = f"{i['n']} صفقة، {i['win']}% رابحة، متوسط {i['avg']:+.3f}% (الساذج {(bt.get('naive') or {}).get('avg', 0):+.3f}%) [{bt['id']}]"
        pb["strategies"] = [s for s in pb["strategies"] if s["name"] != name]
        pb["strategies"].append({"name": name, "idea": args.get("idea", ""), "when": args.get("when", ""), "bt": summ,
                                 "bt_id": bt["id"], "added": now.date().isoformat(), "status": "active"})
        pb_save(pb, path)
        return f"سُجّلت «{name}»: {summ}"
    if act == "retire":
        for s in pb["strategies"]:
            if s["name"] == name:
                s.update(status="retired", retired=now.date().isoformat(), reason=args.get("reason", ""))
                pb_save(pb, path)
                return f"أُوقفت «{name}»."
        return "لا استراتيجية بهذا الاسم."
    return "إجراء غير معروف."


# ====================== التشغيل ======================
def contracts_text(menu, spot, args):
    under, side = args.get("under", "SPY"), args.get("side", "CALL")
    rows = [m for m in menu if m.get("under", "SPY") == under and m["side"] == side]
    exps = sorted({m["expiry"] for m in rows})
    want = args.get("expiry") or "nearest"
    if want == "nearest" and exps:
        rows = [m for m in rows if m["expiry"] == exps[0]]
    elif want == "next" and len(exps) > 1:
        rows = [m for m in rows if m["expiry"] == exps[1]]
    S = float((spot or {}).get(under) or 0) if isinstance(spot, dict) else 0.0
    rows.sort(key=lambda m: abs(m["strike"] - S) if S else m["strike"])
    rows = rows[:max(1, min(20, int(args.get("n") or 12)))]
    if not rows:
        return f"لا عقود {under} {side} بسعر طلب ≤ 5$."
    return (f"{under} الآن {S:g}. (symbol|strike|expiry|bid|ask|delta|iv|volume|oi)\n"
            + "\n".join(f"{m['symbol']}|{m['strike']:g}|{m['expiry']}|{m['bid']}|{m['ask']}|{m['delta']}|{m['iv']}|{m['volume']:.0f}|{m['oi']:.0f}"
                        for m in sorted(rows, key=lambda m: (m["expiry"], m["strike"]))))


def levels_text(ctx):
    import trader_context as tc
    L = []
    spot = ctx.get("spot") or {}
    ratio = float(spot["SPX"]) / float(spot["SPY"]) if isinstance(spot, dict) and spot.get("SPX") and spot.get("SPY") else 1.0
    try:
        b10 = tc.fetch_bars(ctx["now"], "5Min", 15)
        days = sorted(set(b10.index.date))
        b10 = b10[b10.index.date >= days[-min(10, len(days))]]
        px = float(spot.get("SPX") or 0) or float(b10["Close"].iloc[-1]) * ratio
        L.append(tc.level_map_text(tc.level_map(b10, px, ratio), px))
    except Exception as e:  # noqa: BLE001
        L.append(f"خريطة المستويات: تعذرت ({type(e).__name__})")
    try:
        fl = pd.read_csv(os.path.join(ROOT, "spx_flow_log.csv"), dtype={"time": str})
        r = fl[fl["date"] == ctx["now"].date().isoformat()].tail(1)
        if len(r):
            r = r.iloc[0]
            L.append(f"السيولة {r['time']}: غاما {r['net_gex_m']}م، الانقلاب {r['flip']}، جدار الكول {r['call_wall']}، جدار البوت {r['put_wall']}")
    except Exception as e:  # noqa: BLE001
        L.append(f"السيولة: تعذرت ({type(e).__name__})")
    try:                                      # GEXMAP v1 (14/12/2026): خريطة الجاما، معلومة موسومة «غير مختبرة»
        import gamma_map as gm
        d = gm.read_latest(ctx["now"].date().isoformat())
        if d and d.get("line"):
            L.append(d["line"])
    except Exception as e:  # noqa: BLE001
        L.append(f"خريطة الجاما: تعذرت ({type(e).__name__})")
    try:                                      # H-3ZGAMMA (15/12/2026): مستويات خارجية صباحية، معلومة لا أمر
        import ext_levels as xl
        L += xl.lines(ctx["now"].date().isoformat())
    except Exception as e:  # noqa: BLE001
        L.append(f"المستويات الخارجية: تعذرت ({type(e).__name__})")
    return "\n".join(L)


def news_text(now, scope):
    L = []
    import macro_events as me
    if scope == "today":
        try:
            import news_watch as nw
            L += nw.night_context(now.date().isoformat(), None, "CALL", limit=6) or ["لا أخبار ليلية مسجلة."]
        except Exception as e:  # noqa: BLE001
            L.append(f"الأخبار: تعذرت ({type(e).__name__})")
        try:
            import heavyweights as hv
            L.append(hv.block_text(hv.current(now)) or "")
        except Exception:  # noqa: BLE001
            pass
        ev = me.between(now.date(), now.date())
    else:
        ev = me.between(now.date(), now.date() + timedelta(days=7))
    if ev:
        for d, n in ev:
            L.append(f"📅 {n} {d.isoformat()} {me.time_of(n)} نيويورك")
            x = me.impact_line(n, "SPY", "السوق")
            if x:
                L.append(x)
    else:
        L.append("لا أحداث اقتصادية كبرى في الفترة.")
    return "\n".join(x for x in L if x)


LIB_DIRS = ("knowledge", "research")


def library_files():
    """{اسم: مسار} لملفات المعرفة ونتائج الدراسات."""
    out = {}
    for d in LIB_DIRS:
        try:
            for f in sorted(os.listdir(os.path.join(ROOT, d))):
                if f.endswith(".md") and (d == "knowledge" or f.endswith("_results.md")):
                    out[f] = os.path.join(ROOT, d, f)
        except Exception:  # noqa: BLE001
            pass
    return out


def library_text(args):
    files = library_files()
    name = os.path.basename(str(args.get("name") or "").strip())
    if not name:
        L = ["مكتبتك (knowledge = دروس ومعرفة، والباقي نتائج دراساتنا):"]
        for f, path in files.items():
            try:
                first = open(path, encoding="utf-8").readline().strip("# \n")[:90]
            except Exception:  # noqa: BLE001
                first = ""
            L.append(f"- {f}: {first}")
        return "\n".join(L)
    if name not in files:
        return "لا ملف بهذا الاسم. اطلب القائمة بلا name."
    txt = open(files[name], encoding="utf-8").read()
    off = max(0, int(args.get("offset") or 0))
    part = txt[off:off + 6000]
    return part + (f"\n[{off + len(part)}/{len(txt)} حرفاً؛ للمتابعة offset={off + len(part)}]" if off + len(part) < len(txt) else "")


def world_text(now):
    import screens as sc
    L = ["## الوضع العالمي (تغير كل سوق منذ إغلاقه السابق، ياهو متأخر ~15د)"]
    try:
        ch = sc.market_changes()
        L += [f"- {k}: {v * 100:+.2f}%" for k, v in ch.items() if v is not None] or ["- لا بيانات"]
    except Exception as e:  # noqa: BLE001
        L.append(f"- تعذر ({type(e).__name__})")
    try:
        pre = sc.load_state(sc.NSTATE).get("preopen") or {}
        if pre.get("day") == now.date().isoformat():
            rd = pre.get("rd") or {}
            word = {1: "صعود", -1: "هبوط", 0: "محايد"}
            L.append(f"## بطاقة 09:00: الإجماع {word.get(pre.get('dir'), pre.get('dir'))} (صعود {pre.get('up')}، هبوط {pre.get('dn')})، "
                     f"العقود الآجلة {float(pre.get('es_ch') or 0) * 100:+.2f}%")
            acc = sc.live_acc()
            L += [f"- {k}: {word.get(v, v)}" + (f" (أصابت حياً {acc[k][0]}/{acc[k][1]})" if k in acc else "") for k, v in rd.items()]
    except Exception as e:  # noqa: BLE001
        L.append(f"بطاقة 09:00: تعذرت ({type(e).__name__})")
    L.append("من اختباراتنا (H-ASIAEU): اتجاه آسيا وأوروبا وحدهما أصاب اتجاه الجلسة نحو 50% على 7 سنوات؛ الفجوة نفسها أقوى.")
    return "\n".join(L)


# ---------------------------------------------------------------- حاسبة العقد وتشريح الصفقات (طلبا B، 13/12/2026)
def _trade_minutes(now, expiry):
    """دقائق التداول المتبقية حتى إغلاق يوم الانتهاء (16:00 نيويورك)."""
    from datetime import date as _d
    end_today = now.replace(hour=16, minute=0, second=0, microsecond=0)
    left = max((end_today - now).total_seconds() / 60, 1.0)
    days = 0
    d0, d1 = now.date(), _d.fromisoformat(str(expiry)[:10])
    x = d0
    while x < d1:
        x += timedelta(days=1)
        if x.weekday() < 5:
            days += 1
    return left + 390 * days


def _implied(price, S, K, T, call):
    lo, hi = 0.01, 5.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if _bs(S, K, T, mid, call) > price:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def calc_text(args, ctx):
    """حاسبة العقد: سعره المقدّر بعد حركة SPX ودقائق، والحركة اللازمة لتغطية الفرق والتآكل. نظرية (بلاك-شولز بتذبذب ضمني من الوسط)."""
    menu, spot, now = ctx.get("menu") or [], ctx.get("spot") or {}, ctx["now"]
    sym = str(args.get("symbol") or "").replace(" ", "")
    m = next((x for x in menu if str(x.get("symbol", "")).replace(" ", "") == sym), None)
    if not m:
        return "العقد غير موجود في قائمتك الحالية؛ انسخ الرمز من أداة contracts."
    under = m.get("under", "SPY")
    S = float(spot.get(under) or 0) if isinstance(spot, dict) else 0.0
    ratio = float(spot["SPX"]) / float(spot["SPY"]) if isinstance(spot, dict) and spot.get("SPX") and spot.get("SPY") else 10.0
    if not S or not m.get("bid") or not m.get("ask"):
        return "لا سعر حي للعقد أو للمؤشر."
    bid, ask = float(m["bid"]), float(m["ask"])
    mid, half = (bid + ask) / 2, (ask - bid) / 2
    call = m["side"] == "CALL"
    K = float(m["strike"])
    mins = float(args.get("minutes") or 30)
    T0 = _trade_minutes(now, m["expiry"]) / _TMIN
    T1 = max(T0 - mins / _TMIN, 1e-7)
    sig = _implied(mid, S, K, T0, call)
    k = 1.0 if under == "SPX" else 1 / ratio                  # حركة SPX بالنقاط ← حركة الأصل
    def after(spx_pts):
        new_mid = _bs(S + spx_pts * k, K, T1, sig, call)
        return new_mid, max(new_mid - half, 0.0)
    L = [f"{sym}: طلب {ask:.2f} / عرض {bid:.2f} (الفرق {ask - bid:.2f} = {(ask - bid) / ask * 100:.0f}% من سعر الشراء)، "
         f"{under} {S:g}، تذبذب ضمني من الوسط {sig * 100:.0f}%، دقائق التداول حتى الانتهاء {T0 * _TMIN:.0f}."]
    sgn = 1 if call else -1
    for name, pts in (("الحركة التي تتوقعها", args.get("move")), ("حركة الوقف (ضدك)", args.get("stop_move")), ("بلا حركة", 0)):
        if pts is None or pts == "":
            continue
        pts = float(pts)
        signed = sgn * pts if name != "حركة الوقف (ضدك)" else -sgn * abs(pts)
        nm, nb = after(signed)
        L.append(f"- {name} ({signed:+g} نقطة SPX خلال {mins:g}د): الوسط ≈{nm:.2f}، البيع بالعرض ≈{nb:.2f} → {(nb / ask - 1) * 100:+.0f}% من سعر الشراء")
    lo, hi = 0.0, 200.0
    if after(sgn * hi)[1] < ask:
        L.append("- التعادل: لا تكفي حتى 200 نقطة SPX خلال هذه المدة.")
    else:
        for _ in range(50):
            md = (lo + hi) / 2
            if after(sgn * md)[1] >= ask:
                hi = md
            else:
                lo = md
        L.append(f"- التعادل (البيع بالعرض = سعر الشراء) يحتاج ≈{hi:.1f} نقطة SPX في صالحك خلال {mins:g}د "
                 f"(يغطي الفرق والتآكل). ضعفها ≈{2 * hi:.1f} نقطة.")
    L.append("تقدير نظري: يفترض ثبات التذبذب الضمني؛ في 0DTE قد يتغير بسرعة بعد الأخبار أو قرب الإغلاق.")
    return "\n".join(L)


AUTOPSY_STOPS, AUTOPSY_TGTS = (20, 30, 40), (40, 100, 150)


def _autopsy_one(c, bars):
    """مسار العقد بعد الدخول (شموع 5د حقيقية) حتى 15:50 أو الانتهاء: أقصى صعود/هبوط ونتيجة شبكة الوقف/الهدف."""
    t = datetime.fromisoformat(c["time"])
    start = pd.Timestamp(t).ceil("5min")
    b = bars[(bars.index >= start) & (bars.index.date == t.date())]
    b = b[b.index.hour * 60 + b.index.minute < 15 * 60 + 50]
    if not len(b):
        return None
    e = float(c["entry"])
    hi, lo = b["h"].astype(float), b["l"].astype(float)
    out = {"mfe": round((hi.max() / e - 1) * 100, 1), "mfe_t": hi.idxmax().strftime("%H:%M"),
           "mae": round((lo.min() / e - 1) * 100, 1), "mae_t": lo.idxmin().strftime("%H:%M"),
           "close": round((float(b["c"].iloc[-1]) / e - 1) * 100, 1), "grid": {}}
    for sp in AUTOPSY_STOPS:
        for tg in AUTOPSY_TGTS:
            r = None
            for h, l in zip(hi, lo):
                if l <= e * (1 - sp / 100):
                    r = -sp
                    break
                if h >= e * (1 + tg / 100):
                    r = tg
                    break
            out["grid"][f"{sp}/{tg}"] = r if r is not None else out["close"]
    return out


def _autopsy_cache(closed, ctx):
    path = ctx.get("autopsy_path") or os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "b_autopsy.json")
    try:
        cache = json.load(open(path, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cache = {}
    todo = [c for c in closed if c["id"] not in cache and c.get("time") and c.get("entry")]
    if todo:
        fetch = ctx.get("option_bars")
        if fetch is None:
            import rule_c_shadow as rc
            fetch = rc.option_bars
        by_day = {}
        for c in todo:
            by_day.setdefault(c["time"][:10], []).append(c)
        for day, cs in by_day.items():
            try:
                got = fetch([c["symbol"].replace(" ", "") for c in cs], datetime.fromisoformat(day).date())
            except Exception as e:  # noqa: BLE001
                print("تشريح: تعذرت الشموع", day, type(e).__name__)
                continue
            for c in cs:
                b = got.get(c["symbol"].replace(" ", ""))
                if b is not None and len(b):
                    r = _autopsy_one(c, b)
                    if r:
                        cache[c["id"]] = r
        try:
            json.dump(cache, open(path, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass
    return cache


def autopsy_text(args, ctx):
    closed = ctx.get("closed") or []
    if not closed:
        return "لا صفقات مغلقة بعد."
    cache = _autopsy_cache(closed, ctx)
    rows = [c for c in closed if c["id"] in cache][-int(args.get("last") or 40):]
    if not rows:
        return "تعذر جلب مسارات العقود (شموع Alpaca)."
    usd = lambda c, pct: pct / 100 * float(c["entry"]) * 100 * int(c.get("qty") or 1)  # noqa: E731
    act = sum(float(c.get("pnl") or 0) for c in rows)
    L = [f"تشريح {len(rows)} صفقة (شموع 5د حقيقية للعقد بعد الدخول حتى 15:50؛ أسعار تداول لا عرض/طلب، فالتنفيذ الفعلي أسوأ قليلاً).",
         f"نتيجتك الفعلية: {act:+.0f}$.", "", "ماذا كانت ستعطي شبكة الوقف/الهدف (% من سعر الدخول) على المسارات نفسها، بالدولار وبكمياتك:",
         "| وقف \\ هدف | " + " | ".join(f"+{t}%" for t in AUTOPSY_TGTS) + " |", "|---|" + "---|" * len(AUTOPSY_TGTS)]
    for sp in AUTOPSY_STOPS:
        L.append(f"| −{sp}% | " + " | ".join(f"{sum(usd(c, cache[c['id']]['grid'][f'{sp}/{tg}']) for c in rows):+.0f}$"
                                               for tg in AUTOPSY_TGTS) + " |")
    mfe = np.array([cache[c["id"]]["mfe"] for c in rows])
    L += ["", f"وسيط أقصى صعود بعد الدخول {np.median(mfe):+.0f}%؛ صفقات بلغت +40% أو أكثر في وقت ما: {(mfe >= 40).sum()} من {len(rows)}.",
          "", "لكل صفقة: الدخول | خروجك | أقصى صعود (وقته) | أقصى هبوط (وقته) | لو بقيت حتى 15:50"]
    for c in rows:
        a = cache[c["id"]]
        mine = (float(c["exit"]) / float(c["entry"]) - 1) * 100 if c.get("exit") else float("nan")
        L.append(f"{c['time'][5:16]} {c['side']} {c['strike']:g} @{float(c['entry']):.2f} | {mine:+.0f}% | {a['mfe']:+.0f}% ({a['mfe_t']}) | "
                 f"{a['mae']:+.0f}% ({a['mae_t']}) | {a['close']:+.0f}%")
    return "\n".join(L)



EXIT_SHADOW_FROM, EXIT_SHADOW_RULE = "2026-12-14", "20/150"


def exit_shadow(closed, ctx=None, since=EXIT_SHADOW_FROM):
    """ظل الخروج (طلب B 13/12): على صفقاته الفعلية من since، ماذا كانت ستعطي «وقف 20% وهدف 150%» وبقية الشبكة مقابل خروجه.
    قياس فقط؛ لا يغيّر قراره. يرجع نص التقرير."""
    ctx = ctx or {}
    rows = [c for c in closed if str(c.get("time", ""))[:10] >= since and c.get("entry")]
    head = [f"# ظل الخروج لـB — وقف 20% وهدف 150% (H-BEXITSHADOW، من {since})", "",
            "قياس فقط: شموع العقد الحقيقية 5د بعد دخول B حتى 15:50، أسعار تداول لا عرض/طلب (التنفيذ الفعلي أسوأ قليلاً).",
            "الفرضية من تشريح 28 صفقة سابقة (رُئيت)، فهذا الظل هو اختبارها الأمامي. لا حكم قبل 30 صفقة.", ""]
    if not rows:
        return "\n".join(head + ["لا صفقات بعد."])
    cache = _autopsy_cache(rows, ctx)
    ok = [c for c in rows if c["id"] in cache]
    usd = lambda c, pct: pct / 100 * float(c["entry"]) * 100 * int(c.get("qty") or 1)  # noqa: E731
    act = sum(float(c.get("pnl") or 0) for c in ok)
    rule = sum(usd(c, cache[c["id"]]["grid"][EXIT_SHADOW_RULE]) for c in ok)
    L = head + [f"صفقات مقيسة: {len(ok)} من {len(rows)}. خروج B الفعلي: {act:+.0f}$. وقف 20% وهدف 150%: {rule:+.0f}$ "
                f"(الفرق {rule - act:+.0f}$).", "",
                "| وقف \\ هدف | " + " | ".join(f"+{t}%" for t in AUTOPSY_TGTS) + " |", "|---|" + "---|" * len(AUTOPSY_TGTS)]
    for sp in AUTOPSY_STOPS:
        L.append(f"| −{sp}% | " + " | ".join(f"{sum(usd(c, cache[c['id']]['grid'][f'{sp}/{tg}']) for c in ok):+.0f}$"
                                               for tg in AUTOPSY_TGTS) + " |")
    L += ["", "| الدخول | العقد | الكمية | خروج B | B $ | 20/150 | 20/150 $ |", "|---|---|---|---|---|---|---|"]
    for c in ok:
        g = cache[c["id"]]["grid"][EXIT_SHADOW_RULE]
        mine = (float(c["exit"]) / float(c["entry"]) - 1) * 100 if c.get("exit") else float("nan")
        L.append(f"| {c['time'][:16]} | {c['side']} {c['strike']:g} @{float(c['entry']):.2f} | {c.get('qty')} | {mine:+.0f}% | "
                 f"{float(c.get('pnl') or 0):+.0f}$ | {g:+.0f}% | {usd(c, g):+.0f}$ |")
    return "\n".join(L)

AUTO_TOOLS = (("daytype", "نوع اليوم"), ("levels", "خريطة المستويات"), ("screens", "لوحة الشاشات"), ("orderflow", "الأوردر فلو"),
              ("library", "فهرس مكتبتك"))
AUTO_MAX = 1800


def auto_text(ctx):
    """H-BAUTO (15/12/2026، قرار المستخدم «نتائج مجانية تلقائية»): نتائج الأدوات البرمجية المجانية تُحسب وتوضع في نص B
    عند كل استيقاظ، فلا يحتاج طلبها ولا يدفع جولة. فشل أداة = سطر «تعذرت» ولا يوقف الباقي."""
    L = ["## نتائج أدواتك المجانية (حُسبت لك تلقائياً الآن؛ لا حاجة لطلبها مرة أخرى. معلومة لا أمر)"]
    for name, title in AUTO_TOOLS:
        try:
            out = str(run(name, {}, ctx) or "لا نتيجة.")
        except Exception as e:  # noqa: BLE001
            out = f"تعذرت ({type(e).__name__})"
        if len(out) > AUTO_MAX:
            out = out[:AUTO_MAX] + "\n…(مقتطع؛ اطلب الأداة للنص الكامل)"
        L.append(f"### {title} ({name})\n{out}")
    return "\n\n".join(L)


def run(name, args, ctx):
    """ينفذ أداة ويرجع نصاً. ctx: now، menu (≤5$)، spot، closed، hist (اختياري)، paths."""
    args = args or {}
    try:
        if name == "chart":
            tf = args.get("tf", "5m")
            b = _bars(ctx, tf)
            if b is None or not len(b):
                return "لا شموع."
            n = max(1, min(80, int(args.get("n") or 30)))
            t = b.tail(n)
            fmt = "%m-%d" if tf == "1d" else "%m-%d %H:%M"
            return (f"SPY {tf} آخر {len(t)} (الوقت|O|H|L|C|V):\n"
                    + "\n".join(f"{i.strftime(fmt)}|{r.Open:.2f}|{r.High:.2f}|{r.Low:.2f}|{r.Close:.2f}|{r.Volume:.0f}" for i, r in t.iterrows()))
        if name == "indicator":
            return indicator_text(_bars(ctx, args.get("tf", "5m")), args.get("name"), args.get("period"), ctx["now"])
        if name == "levels":
            return levels_text(ctx)
        if name == "library":
            return library_text(args)
        if name == "world":
            return world_text(ctx["now"])
        if name in ("similar", "daytype"):
            import b_analogs as ba
            import trader_context as tc
            if "hist" not in ctx:
                ctx["hist"] = tc.load_hist()
            fn = ba.similar_text if name == "similar" else ba.daytype_text
            if args.get("date"):
                return ba.replay(fn, ctx["hist"], str(args["date"])[:10], str(args.get("time") or "11:00")[:5])
            bars = ctx.get("bars5") if ctx.get("bars5") is not None else tc.fetch_bars(ctx["now"], "5Min", 2)
            return fn(ctx["hist"], ctx["now"], bars)
        if name == "calc":
            return calc_text(args, ctx)
        if name == "autopsy":
            return autopsy_text(args, ctx)
        if name == "orderflow":
            import orderflow_live as ol
            return ol.state_text(ctx.get("now"))
        if name == "quote":
            import b_eyes as be
            return be.quote_text(args.get("symbols"), ctx["now"])
        if name == "screens":
            import screens as sc
            return sc.panel(ctx["now"]) or "لا قراءة شاشات حديثة (خارج الجلسة أو قبل 09:35)."
        if name == "news":
            return news_text(ctx["now"], args.get("scope", "today"))
        if name == "contracts":
            return contracts_text(ctx.get("menu") or [], ctx.get("spot"), args)
        if name == "backtest":
            if "hist" not in ctx:
                import trader_context as tc
                ctx["hist"] = tc.load_hist()
            spot = ctx.get("spot") or {}
            ratio = float(spot["SPX"]) / float(spot["SPY"]) if isinstance(spot, dict) and spot.get("SPX") and spot.get("SPY") else 10.0
            txt, summ = backtest(args, ctx["hist"], ratio)
            if summ is None:
                return txt
            bid = bt_save(args, summ, ctx["now"], ctx.get("bt_path"))
            return f"[{bid}]\n{txt}"
        if name == "playbook":
            return playbook(args, ctx["now"], ctx.get("closed"), ctx.get("pb_path"), ctx.get("bt_path"))
        return "أداة غير معروفة."
    except Exception as e:  # noqa: BLE001
        return f"تعذرت الأداة {name}: {type(e).__name__}: {e}"


def playbook_brief(closed, path=None):
    """سطر الدفتر في مدخلات كل قرار (مختصر)."""
    act_s = [s for s in pb_load(path)["strategies"] if s.get("status") == "active"]
    if not act_s:
        return "## دفترك: فارغ. ابنِ استراتيجياتك: اختبر بـbacktest ثم سجّل بـplaybook."
    return "## دفترك (استراتيجيات مختبرة)\n" + "\n".join(
        f"- {s['name']}: {s['idea'][:120]} | متى: {s['when'][:80]} | تاريخياً: {s['bt']} | {live_stats(s['name'], closed)}" for s in act_s)



if __name__ == "__main__" and "--exit-shadow" in __import__("sys").argv:      # مهمة b_exit_shadow بعد الإغلاق
    _st = json.load(open(os.path.join(ROOT, "ai_trader_b_state.json"), encoding="utf-8"))
    _txt = exit_shadow(_st["closed"])
    open(os.path.join(ROOT, "research", "b_exit_shadow_results.md"), "w", encoding="utf-8").write(_txt + "\n")
    print(_txt)
