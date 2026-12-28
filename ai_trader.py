#!/usr/bin/env python3
"""المتداول الذكي على الورق (H-AITRADER، مسجّل في CLAUDE.md 5/11/2026 بطلب المستخدم). استكشافي: ورق فقط، لا أوامر لأي وسيط.

كل 5 دقائق (09:45–16:10 نيويورك): متابعة المحفظة الورقية (وقف/هدف حدده المتداول، وإغلاق عقد اليوم 15:50).
كل 15 دقيقة (09:45–15:45): يجمع كل مدخلات البوت ويعطيها لـClaude ليقرر (شراء/بيع/انتظار) ويشرح كل شيء:
قراءة السوق، العوامل ووزنها، لماذا هذا العقد وكيف اختاره، والبدائل المرفوضة. كل قرار يُسجَّل (حتى الانتظار)،
والشراء والبيع يُرسلان لـTELEGRAM_CHAT_ID وحده، وتقرير نهاية الجلسة بعد 16:00.
قيود الكود: 2,000$، شراء بالطلب وبيع بالعرض، العقد ≤ 30% من المحفظة، ≤ 3 مراكز، لا مركزين متعاكسين على الأداة نفسها
(الشرط الشرعي؛ SPY وSPX أداتان مختلفتان)، لا شراء بعد 15:15. القائمة: عقود SPY وSPXW لأقرب انتهاءين ضمن ±3% (تعديل 5/11 بطلب المستخدم).
المتعلّم (H-AIMEMORY): محفظة ثانية بالمدخلات نفسها + ذاكرة دروس تُحدَّث بعد كل جلسة، ولا ترسل إلا تقرير نهاية الجلسة.
تشغيل: python ai_trader.py [--force] [--no-send] [--no-ai] [--seed-review]
"""
import copy
import csv
import json
import os
import sys
import urllib.parse
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

import day_plan as dp
import market_calendar as mc

ROOT = os.path.dirname(os.path.abspath(__file__))
NY = ZoneInfo("America/New_York")
STATE = os.path.join(ROOT, "ai_trader_state.json")
LOG = os.path.join(ROOT, "ai_trader_log.csv")
JOURNAL = os.path.join(ROOT, "research", "ai_trader_journal.md")
USAGE = os.path.join(ROOT, "ai_trader_usage.csv")
MODEL = os.getenv("AI_TRADER_MODEL", "claude-haiku-5-5")
REVIEW_MODEL = os.getenv("AI_REVIEW_MODEL", "claude-sonnet-5-5")
MEMORY = os.path.join(ROOT, "ai_trader_b_memory.json")
MAX_LESSONS, MAX_NEW, RULE_DAYS = 15, 3, 3
MISS_PCT, MISS_MIN = 0.5, 60   # H-BLEARN: حركة SPY ≥0.5% خلال 60د بعد انتظار بسبب درس = فرصة فائتة
DAILY_USD = 1.0
# H-BTOOLS (7/12/2026، قرار المستخدم: سقف 3$ يومياً): B وكيل بأدوات بنموذج أقوى، وعقوده بسعر طلب ≤ 5$
B_MODEL = os.getenv("AI_TRADER_B_MODEL", "claude-sonnet-5-5")
B_DAILY_USD, B_RESERVE = 3.0, 0.15        # الاحتياط لمراجعة نهاية الجلسة
B_PAUSE_TO = "2027-01-08"   # H-BPAUSE 28/12/2026 بقرار المستخدم: B موقوف حتى مراجعة 8/1 (48 صفقة، 31% فوز، −2,359$، 33.6$ API)
B_EVERY_MIN, B_MAX_ASK, B_TOOL_TURNS = 10, 5.0, 8          # H-BSELF: 8 جولات؛ B_EVERY_MIN لم يعد يُستعمل لـB
STEP_MAX, STEP_PTS = 3, 5                                   # H-STEP 22/12/2026 بطلب المستخدم: عقد أبعد حتى 3 سترايكات إن غلا المكتوب
A_AUTO_MAX_ASK = 5.0                                         # H-ACAP 22/12/2026 بطلب المستخدم: عقد A الآلي ≤ 500$
B_WAKE_DEFAULT, B_LAST_BUY = 60, dtime(15, 59)               # H-BSELF: يوقَظ بعد 60د إن لم يحدد؛ يشتري حتى إغلاق السوق
RATIO_FILE = os.path.join(ROOT, "spx_ratio.json")
START_CASH = 2000.0
MAX_POS_PCT, MAX_OPEN = 0.30, 3                  # الصقر (falcon) يستعمل هذه
FREE_POS_PCT, FREE_OPEN = 1.0, 99               # A وB بلا سقف حجم ولا عدد مراكز؛ النقد المتاح هو الحد (H-AIFREE 2/12/2026، قرار المستخدم)
FREE_EVERY_MIN = 5                               # قرار A وB كل 5 دقائق
OPEN_T, DECIDE_FROM, LAST_DECIDE, LAST_BUY = dtime(9, 30), dtime(9, 45), dtime(15, 45), dtime(15, 15)
# H-B2 (طلب المستخدم 17/12/2026): B2 مستيقظ مع الافتتاح ويراقب أول 5 دقائق؛ يوقَظ عند الافتتاح وبعد اكتمال أول شمعة 5د
# مهما كان موعده، وعيونه المجانية تراقب كل دقيقة بينهما.
OPEN_WAKES = ((dtime(9, 30), "افتتح السوق الآن: اقرأ الفجوة وموقع الافتتاح من الخريطة واكتب خطة أول 5 دقائق وعيونها"),
              (dtime(9, 35, 30), "اكتملت أول شمعة 5د بعد الافتتاح: احكم عليها مقابل خطتك"))


# H-B2 (17/12/2026 بطلب المستخدم): السوق نفسه يوقظ B2، لا موعده وحده — الجدران والجاما والدلتا والحركة القوية.
SHIFT_GEX, SHIFT_PTS, SHIFT_GAP = 0.15, 15.0, timedelta(minutes=5)
WALLS_AR = {"call_wall": "جدار الكول", "put_wall": "جدار البوت", "vol_call_wall": "جدار الكول بالحجم", "vol_put_wall": "جدار البوت بالحجم"}


def market_shift(st, now, path=None):
    """سبب إيقاظ من تغيّر السوق منذ آخر قرار (سجل تدفق SPX كل 5د)، وإلا "". يحفظ آخر صف رآه كي لا يكرر."""
    w = st.get("wake") or {}
    try:
        set_t = datetime.fromisoformat(w["set"])
    except Exception:  # noqa: BLE001
        return ""
    if now - set_t < SHIFT_GAP - timedelta(seconds=90):
        return ""
    try:
        fl = pd.read_csv(path or os.path.join(ROOT, "spx_flow_log.csv"), dtype={"time": str})
    except Exception:  # noqa: BLE001
        return ""
    fl = fl[fl["date"].astype(str) == now.date().isoformat()]
    if len(fl) < 2:
        return ""
    key = lambda r: str(r["time"])[:5]  # noqa: E731
    base = fl[fl["time"].str[:5] <= f"{set_t:%H:%M}"]
    if not len(base):
        return ""
    b, last = base.iloc[-1], fl.iloc[-1]
    if key(last) <= key(b) or key(last) <= str(st.get("shift_seen", "")):
        return ""
    why = []
    for c, ar in WALLS_AR.items():
        try:
            if float(last[c]) != float(b[c]):
                why.append(f"{ar} انتقل من {float(b[c]):,.0f} إلى {float(last[c]):,.0f}")
        except Exception:  # noqa: BLE001
            pass
    try:
        g0, g1 = float(b["net_gex_m"]), float(last["net_gex_m"])
        if (g0 > 0) != (g1 > 0) or abs(g1 - g0) >= SHIFT_GEX * abs(g0):
            why.append(f"صافي الجاما تغيّر من {g0 / 1000:+.1f} إلى {g1 / 1000:+.1f} مليار")
    except Exception:  # noqa: BLE001
        pass
    try:
        d0 = float(b["net_delta"])
        tail = [float(x) for x in fl["net_delta"].iloc[-2:]]
        if d0 and all((x > 0) != (d0 > 0) and x for x in tail) and fl.index[-2] > base.index[-1]:
            why.append(f"صافي الدلتا انقلب {'موجباً' if tail[-1] > 0 else 'سالباً'} قراءتين متتاليتين ({tail[-1] / 1000:+,.0f} ألف)")
    except Exception:  # noqa: BLE001
        pass
    try:
        p0 = float(w.get("spx") or b["spot"])
        mv = float(last["spot"]) - p0
        if abs(mv) >= SHIFT_PTS:
            why.append(f"SPX تحرك {mv:+.1f} نقطة منذ آخر قرار (الآن {float(last['spot']):,.1f})")
    except Exception:  # noqa: BLE001
        pass
    if not why:
        return ""
    st["shift_seen"] = key(last)
    return "تغيّر السوق منذ آخر قرار لك: " + "؛ ".join(why)


def bar_wake(st, now, day):
    """H-B2: إيقاظ إلزامي عند إغلاق كل شمعة 5د (≈78 في اليوم ≈ 2.6$ ضمن السقف)، وإلا ""."""
    if not is_b2(day) or not (OPEN_T <= now.time() < CLOSE_TODAY_AT):
        return ""
    bc = now.replace(minute=now.minute - now.minute % 5, second=0, microsecond=0)
    if now - bc > timedelta(minutes=2) or bc.time() <= OPEN_T:
        return ""
    set_ = str((st.get("wake") or {}).get("set", ""))[:16] if st.get("wake_day") == day else ""
    if set_ >= f"{day}T{bc:%H:%M}":
        return ""
    try:
        if spent_today(now) >= B_DAILY_USD - B_RESERVE:
            return ""
    except Exception:  # noqa: BLE001
        pass
    return f"أُغلقت شمعة {bc - timedelta(minutes=5):%H:%M}: راجع شروطك واكتبها بالأرقام"


def parse_occ(sym):
    """'SPY   261217C00715000' → (الأداة، الجهة، السترايك، الانتهاء)."""
    s = sym.replace(" ", "")
    i = next(k for k, c in enumerate(s) if c.isdigit())
    und, rest = s[:i], s[i:]
    return und, "CALL" if rest[6] == "C" else "PUT", int(rest[7:]) / 1000, f"20{rest[:2]}-{rest[2:4]}-{rest[4:6]}"


def hyp_autobuy(st, hyps, now, quote=None):
    """H-B2: يشتري آلياً عقد كل فرضية تحققت للتو ولم تُدخل. يرجع نص ما حدث."""
    out = []
    for h in hyps or []:
        if h.get("status") != "تحققت" or h.get("entered") or h.get("auto_done") or not h.get("symbol") or int(h.get("qty") or 0) <= 0:
            continue
        h["auto_done"] = True
        try:
            und, side, strike, exp = parse_occ(h["symbol"])
            if any(p.get("side") != side and p.get("under") == und for p in st["positions"]):
                out.append(f"لم أشترِ {h['symbol']}: مركز عكسي مفتوح على {und} (شرط شرعي)")
                continue
            q = (quote or (lambda x: (quotes([x]) or [{}])[0]))(h["symbol"])
            ask = float(q.get("ask") or 0)
            qty = int(h["qty"])
            if not 0 < ask <= 5.0:
                out.append(f"لم أشترِ {h['symbol']}: الطلب {ask:.2f} خارج 0–5$")
                continue
            qty = min(qty, int(st["cash"] // (ask * 100)))
            if qty <= 0:
                out.append(f"لم أشترِ {h['symbol']}: النقد لا يكفي")
                continue
            row = {"symbol": h["symbol"], "side": side, "strike": strike, "expiry": exp, "under": und, "ask": ask}
            p = open_position(st, row, qty, {"invalidation": f"SPX {h.get('invalid')}"}, now)
            p.update(spx_target=float(h.get("target") or 0), spx_invalid=float(h.get("invalid") or 0), hyp=h.get("t"))
            h["entered"] = True
            out.append(f"اشتريت آلياً {qty} × {h['symbol']} بـ{ask:.2f} لتحقق فرضيتك {side} عند {h.get('hit_t')}؛ "
                       f"الخروج عند SPX {h.get('target')} (هدف) أو {h.get('invalid')} (إلغاء)")
        except Exception as e:  # noqa: BLE001
            out.append(f"تعذر الشراء الآلي {h.get('symbol')}: {type(e).__name__}")
    return "؛ ".join(out)


def spx_exits(st, marks, spx, now):
    """H-B2: خروج آلي حين يلمس SPX هدف الفرضية أو إلغاءها. يرجع الصفقات المغلقة."""
    out = []
    if not spx:
        return out
    for p in list(st["positions"]):
        tg, inv = float(p.get("spx_target") or 0), float(p.get("spx_invalid") or 0)
        q = marks.get(p["symbol"])
        if not q or not (tg or inv):
            continue
        bull = p["side"] == "CALL"
        if tg and (spx >= tg if bull else spx <= tg):
            out.append(close_position(st, p, q.get("bid", 0), now, f"لمس SPX هدف الفرضية {tg:,.1f}"))
        elif inv and (spx <= inv if bull else spx >= inv):
            out.append(close_position(st, p, q.get("bid", 0), now, f"لمس SPX إلغاء الفرضية {inv:,.1f}"))
    return out


def hyps_init(st, day):
    """فرضيات B2 لليوم؛ أول مرة في اليوم تُبذَر من آخر ما كتبه في سجل القراءات."""
    if st.get("hyps_day") != day:
        import read_sheet as rs
        st["hyps"], st["hyps_day"] = rs.hyp_seed(day), day


def open_wake(st, now, day):
    """سبب إيقاظ الافتتاح إن حان ولم يُتخذ قرار بعده، وإلا ""."""
    if not is_b2(day):
        return ""
    set_ = str((st.get("wake") or {}).get("set", ""))[:16] if st.get("wake_day") == day else ""
    for t, why in reversed(OPEN_WAKES):
        if now.time() >= t:
            return why if set_ < f"{day}T{t:%H:%M}" else ""
    return ""
CLOSE_TODAY_AT, REPORT_AT, END_T = dtime(15, 50), dtime(16, 0), dtime(16, 10)
PREP_FROM, OPEN_REVIEW_AT = dtime(9, 0), dtime(9, 35)       # H-PREOPEN: تحضير قبل الافتتاح ومراجعة الافتتاح
BAND = 0.03
UNDERS = (("SPY", "SPY", "SPY"), ("SPX", "SPX", "SPXW"))   # (الأداة، سلسلة Tastytrade، الجذر المطلوب)
LOG_COLS = ["time", "spot", "action", "side", "expiry", "strike", "qty", "price", "confidence", "market_read", "factors",
            "why_contract", "how_chosen", "rejected", "stop", "target", "invalidation", "wait_reason", "executed", "note"]

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["market_read", "factors", "action", "sell_ids", "sell_reason", "buy", "confidence", "wait_reason"],
    "properties": {
        "market_read": {"type": "string"},
        "factors": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "reading", "direction", "weight", "used"],
            "properties": {"name": {"type": "string"}, "reading": {"type": "string"},
                           "direction": {"type": "string", "enum": ["صعود", "هبوط", "محايد"]},
                           "weight": {"type": "string", "enum": ["قوي", "متوسط", "ضعيف"]}, "used": {"type": "boolean"}}}},
        "action": {"type": "string", "enum": ["شراء", "بيع", "انتظار"]},
        "sell_ids": {"type": "array", "items": {"type": "string"}},
        "sell_reason": {"type": "string"},
        "buy": {"type": "object", "additionalProperties": False,
                "required": ["symbol", "qty", "short_reason", "why_contract", "how_chosen", "rejected", "stop_price", "target_price", "invalidation"],
                "properties": {"symbol": {"type": "string"}, "qty": {"type": "integer"}, "short_reason": {"type": "string"},
                               "why_contract": {"type": "string"}, "how_chosen": {"type": "string"},
                               "rejected": {"type": "array", "items": {
                                   "type": "object", "additionalProperties": False, "required": ["contract", "why_not"],
                                   "properties": {"contract": {"type": "string"}, "why_not": {"type": "string"}}}},
                               "stop_price": {"type": "number"}, "target_price": {"type": "number"},
                               "invalidation": {"type": "string"}}},
        "confidence": {"type": "number"},
        "wait_reason": {"type": "string"},
    },
}

RULES = """أنت متداول خيارات محترف تدير محفظة **ورقية** (لا مال حقيقي) على عقود SPY وSPX (SPXW)، والمستخدم يدرس طريقة تفكيرك.
القواعد الثابتة (الكود يرفض ما يخالفها):
- المحفظة 2,000$؛ تشتري بسعر الطلب (ask) وتبيع بسعر العرض (bid)؛ العقد الواحد ≤ 30% من قيمة المحفظة؛ ≤ 3 مراكز مفتوحة.
- لا تجمع CALL وPUT مفتوحين على الأداة نفسها في وقت واحد (شرط شرعي): لتغيير الاتجاه عليها بِع المركز أولاً. SPY صندوق وSPX مؤشر، فهما أداتان مختلفتان.
- لك حرية اختيار الأداة (SPY أو SPX) والسترايك، قريباً من السعر أو بعيداً خارج المال، ضمن الميزانية.
- لا شراء بعد 15:15 نيويورك؛ عقد اليوم يُغلق آلياً 15:50؛ الوقف والهدف اللذان تحددهما بسعر العقد يُنفَّذان آلياً.
- اختر العقد من القائمة المعطاة فقط (حقل symbol كما هو). الانتظار قرار مشروع إن لم تتضح الصورة.
المطلوب: اقرأ كل المدخلات، وقيّم كل عامل (اتجاهه ووزنه وهل اعتمدت عليه)، ثم قرر. عند الشراء اشرح بالتفصيل لماذا هذا العقد
(السترايك والانتهاء والدلتا والسعر والفرق والسيولة)، وكيف اخترته، وما البدائل التي رفضتها ولماذا، والوقف والهدف وشرط إلغاء الفكرة.
وفي short_reason اكتب سبب الشراء في جملة واحدة قصيرة واضحة (أقل من 20 كلمة) دون مصطلحات إنجليزية.
اكتب كل النصوص بالعربية. عند عدم الشراء اجعل buy.symbol فارغاً وqty = 0. الثقة رقم من 0 إلى 1."""

RULES_FREE = """
تحديث 2/12/2026 بقرار المستخدم: أنت الآن **مستقل**. نقاط البوت وتوصياته وصفقات V9 مرجع ومعلومة فقط، لا أوامر.
V9 خسرت في الجلسات المتذبذبة الأخيرة لأنها تدخل بعد اندفاع 30–60 نقطة ثم يرتد السعر؛ وصفقاتك الأخيرة خسرت بالطريقة نفسها.
ابنِ قراءتك من «مسار السعر اليوم» ومن «سجلك»: هل اليوم اتجاه أم تذبذب ولماذا، وأين السعر الآن من أطراف اليوم، وكم تحرك في آخر 20 دقيقة.
اختر أسلوبك بنفسك (ركوب الاتجاه بعد تصحيح، أو الشراء قرب أطراف النطاق في اتجاه الارتداد، أو الانتظار) واذكره في market_read.
**لا سقف عليك للمخاطرة:** تحدد حجم كل صفقة وعدد المراكز بنفسك (الحد الوحيد النقد المتاح)، والوقف والهدف تختارهما بنفسك ضيّقين أو واسعين.
هذا يلغي سقف 30% وحد 3 مراكز المذكورين أعلاه. تعلّم من سجلك: ما الذي ربح وما الذي خسر ولماذا، وعدّل أسلوبك.
الباقي فقط: الشرط الشرعي، لا شراء بعد 15:15، إغلاق عقد اليوم 15:50."""

# H-AOWN (4/12/2026، قرار المستخدم): A وحده بلا جملة الخوف من الملاحقة، ويضع قيوده بنفسه
FEAR_LINE = "V9 خسرت في الجلسات المتذبذبة الأخيرة لأنها تدخل بعد اندفاع 30–60 نقطة ثم يرتد السعر؛ وصفقاتك الأخيرة خسرت بالطريقة نفسها."
RULES_FREE_A = RULES_FREE.replace(FEAR_LINE, "الدخول بعد اندفاع كبير خسر في أيام التذبذب وربح في أيام الاتجاه؛ احكم بنوع اليوم لا بخسارة سابقة.")
RULES_A_OWN = """
تحديث H-AOWN (4/12/2026): القيود الشخصية قرارك أنت. في own_limits ضع قواعدك لنفسك (rules: جمل قصيرة)، وحد خسارة اليوم
بالدولار max_loss_day (0 = بلا حد)، وأقصى عدد صفقات اليوم max_trades_day (0 = بلا حد)، وإن غيّرت قيودك السابقة فاذكر السبب في change_reason.
الكود ينفّذ الحدين الرقميين على الشراء، والقواعد النصية التزام منك. ضع قيوداً تخدم الربح، لا قيوداً تمنعك من الفرص الواضحة."""
SCHEMA_A = copy.deepcopy(SCHEMA)
SCHEMA_A["required"].append("own_limits")
SCHEMA_A["properties"]["own_limits"] = {
    "type": "object", "additionalProperties": False, "required": ["rules", "max_loss_day", "max_trades_day", "change_reason"],
    "properties": {"rules": {"type": "array", "items": {"type": "string"}}, "max_loss_day": {"type": "number"},
                   "max_trades_day": {"type": "integer"}, "change_reason": {"type": "string"}}}

AUTO_RULE = """
## الشراء الآلي عند تحقق الشرط (H-AUTOTRIG)
أنت لا تراقب السعر كل دقيقة، لذلك اكتب مع الشرط العقد الذي يُشترى: trigger.symbol (الرمز كما في قائمة العقود، لجهة الشرط)،
وtrigger.qty، وtrigger.max_ask (أقصى سعر طلب تقبله)، وtrigger.target (مستوى SPX الهدف، أو 0). فور تحقق الشرط والوقف سليم
يشتريه الكود بسعر الطلب دون انتظارك، ثم تديره أنت. ويُغلق آلياً إن عاد SPX إلى وقف الشرط. بلا عقد (symbol فارغ) يبقى التنبيه فقط.
سقف الشراء الآلي: سعر طلب العقد ≤ 5$ (500$ للعقد)؛ عقد أغلى لا يُشترى، فاختر عقداً أبعد عن السعر في حدود السقف."""
SCHEMA_B = copy.deepcopy(SCHEMA)
SCHEMA_B["required"].append("lessons_used")
SCHEMA_B["properties"]["lessons_used"] = {"type": "array", "items": {"type": "string"}}
SCHEMA_B["required"].append("trigger")
SCHEMA_B["properties"]["trigger"] = {       # H-COMMIT (4/12/2026): الشرط الملتزم
    "type": "object", "additionalProperties": False,
    "required": ["side", "kind", "low", "high", "stop", "until", "note", "symbol", "qty", "max_ask", "target"],
    "properties": {"side": {"type": "string", "enum": ["CALL", "PUT", ""]}, "kind": {"type": "string", "enum": ["zone", "break"]},
                   "low": {"type": "number"}, "high": {"type": "number"},
                   "stop": {"type": "number"}, "until": {"type": "string"}, "note": {"type": "string"},
                   # H-AUTOTRIG (19/12/2026، قرار المستخدم «إذا تحقق الكسر يتم شراء العقد المحدد»): يُشترى آلياً فور التحقق
                   "symbol": {"type": "string"}, "qty": {"type": "integer"}, "max_ask": {"type": "number"},
                   "target": {"type": "number"}}}
# H-ACOMMIT (18/12/2026، قرار المستخدم «الأول»: A بلا صفقة منذ 2/12 رغم سيناريوهات مكتوبة): شرط A الملتزم كـB
A_COMMIT_FROM = "2026-12-18"


def is_acommit(day):
    return str(day) >= A_COMMIT_FROM


SCHEMA_A_COMMIT = copy.deepcopy(SCHEMA_A)
SCHEMA_A_COMMIT["required"].append("trigger")
SCHEMA_A_COMMIT["properties"]["trigger"] = copy.deepcopy(SCHEMA_B["properties"]["trigger"])
RULES_A_COMMIT = """
## شرطك الملتزم (H-ACOMMIT)
عند «انتظار» اكتب في trigger شرط دخولك القادم بمستوى SPX بدل أن تكتبه نصاً فقط: الجهة، kind="zone" (لمس المنطقة low–high،
إعادة اختبار) أو kind="break" (إغلاق شمعة 5د فوق high لـCALL أو تحت low لـPUT)، ووقف SPX الذي يلغي الفكرة، وحتى أي ساعة
(HH:MM نيويورك)، وملاحظة قصيرة. بلا شرط: side فارغ وأصفار. شرط «zone» يُلغى إذا ابتعد السعر 15 نقطة في اتجاه فكرتك دون لمسها.
إذا ظهر «⚡ شرطك تحقق» والوقف لم يُكسر فادخل الآن بالعقد المناسب؛ لا تنتظر تأكيداً إضافياً لم تكتبه في شرطك.
لا تتركه إلا إذا تغيّر شيء جوهري بعد وضعه (خبر، أو كسر عكسي واضح)، واذكره في wait_reason. وإن غيّرت شرطاً قائماً فاذكر السبب في trigger.note.""" + AUTO_RULE
# H-ADIR (19/12/2026، قرار المستخدم بعد مراجعة 13 جلسة: A قرأ الاتجاه ثم منعه خوف الملاحقة، وسجّل الخوف «هبوط/قوي» والسوق صاعد؛
# 11 جلسة بلا شراء): الاتجاه يُحكم عليه وحده أولاً، والخوف يغيّر الكمية أو مكان الدخول فقط، وبعد قراءتين يلزم شرط وعقد
A_DIR_FROM = "2026-12-21"
FEAR_WORDS = ("مطارد", "أطارد", "ملاحق", "ألاحق", "القمة", "القاع", "منتصف النطاق", "وسط النطاق")


def is_adir(day):
    return str(day) >= A_DIR_FROM


SCHEMA_A_DIR = copy.deepcopy(SCHEMA_A_COMMIT)
SCHEMA_A_DIR["required"] = ["market_view"] + SCHEMA_A_DIR["required"]
SCHEMA_A_DIR["properties"] = {                # أولاً في الترتيب: يحكم على الاتجاه قبل أن يفكر في الدخول
    "market_view": {"type": "object", "additionalProperties": False, "required": ["direction", "evidence", "entry_risk"],
                    "properties": {"direction": {"type": "string", "enum": ["صعود", "هبوط", "محايد"]},
                                   "evidence": {"type": "string"}, "entry_risk": {"type": "string"}}},
    **SCHEMA_A_DIR["properties"]}
RULES_A_DIR = """
## الاتجاه أولاً ثم الدخول (H-ADIR، يتقدّم على ما سبق وعلى قواعدك الشخصية)
مراجعة 13 جلسة لك: قرأت الاتجاه ثم منعك خوف الملاحقة، فمرّت 11 جلسة بلا شراء، منها يوم كتبت فيه «اتجاه صاعد» مبكراً وصعد السوق بعده.
1. market_view.direction: احكم على اتجاه اليوم من حركة السوق وحدها، قبل التفكير في الدخول. الدليل: السعر مقابل VWAP والمتوسطات اللحظية،
   وتتابع القمم والقيعان منذ الافتتاح، وعقود ES. اكتبه في evidence. الاتجاه اليومي متأخر، والأخبار الليلية لم تميّز أيام الصعود من الهبوط: لا تبنِ عليهما وحدهما.
2. قرب القمة، والاندفاع، والملاحقة، ومنتصف النطاق، والجدار، وسجلك السابق: مخاطر دخول، وليست دليل اتجاه. اكتبها في entry_risk فقط،
   وإن ذكرتها في factors فاتجاهها «محايد». لا تقل «هبوط» لأن السعر صعد كثيراً، ولا «صعود» لأنه هبط كثيراً.
3. مخاطر الدخول تغيّر الكمية (أقل) أو المكان (ارتداد بدل كسر)، ولا تلغي الصفقة.
4. إذا ظهر «اتجاهك المؤكد» فلا يكفي «أنتظر»: ادخل الآن، أو اكتب trigger كاملاً في جهته مع العقد (symbol وqty وmax_ask وtarget).
   اختر ارتداداً (zone) إلى مستوى قريب يُحتمل لمسه، أو كسراً (break) لأقرب مستوى. لا ترفع مستوى الكسر كلما اقترب منه السعر.
   لتغيير الرأي غيّر market_view.direction بدليل من حركة السوق.
5. لا تكتب في own_limits قاعدة تمنع الدخول بسبب المكان (قمة، قاع، منتصف، ملاحقة). حدودك الرقمية وقواعد الوقف والخسارة تبقى لك."""


def fear_rule(r):
    return any(w in str(r) for w in FEAR_WORDS)


def dir_update(st, d, now, spx=None, key="a_dir", gap=0):
    """H-ADIR: يتأكد الاتجاه بقراءتين متتاليتين، ويبقى حتى قراءة عكسية أو قراءتين محايدتين. يرجع CALL/PUT المؤكد أو "".
    gap: أقل دقائق بين قراءتين متشابهتين حتى تُحسب الثانية (B يستيقظ أحياناً كل دقيقة)."""
    day = now.date().isoformat()
    new = {"صعود": "CALL", "هبوط": "PUT"}.get((d.get("market_view") or {}).get("direction"), "")
    v = st.get(key) or {}
    if v.get("day") != day:
        v = {"day": day, "last": "", "n": 0, "side": "", "since": "", "spx": None}
    if gap and v["n"] and new == v["last"] and now - datetime.fromisoformat(v["t"]) < timedelta(minutes=gap) - timedelta(seconds=60):
        return v["side"]
    v["n"] = v["n"] + 1 if new == v["last"] else 1
    v["last"], v["t"] = new, now.isoformat(timespec="seconds")
    if v["side"] and new != v["side"] and (new or v["n"] >= 2):
        v.update(side="", since="", spx=None)
    if new and v["n"] >= 2 and not v["side"]:
        v.update(side=new, since=now.strftime("%H:%M"), spx=spx)
    st[key] = v
    return v["side"]


def dir_text(st, day):
    v = st.get("a_dir") or {}
    if v.get("day") != day or not v.get("side"):
        return ""
    return (f"## اتجاهك المؤكد: {'صعود' if v['side'] == 'CALL' else 'هبوط'} (منذ {v['since']}"
            + (f" عند SPX {v['spx']:,.1f}" if v.get("spx") else "") + f")\nقرأته مرتين متتاليتين. ادخل {v['side']} الآن أو اكتب trigger {v['side']} كاملاً مع العقد.")


def trig_ready(t, side, menu=None):
    """هل الشرط كامل وقابل للشراء الآلي في جهة side؟ يرجع "" أو النقص."""
    t = t or {}
    if t.get("side") != side:
        return f"trigger ليس {side}"
    lo, hi, stop = (float(t.get(k) or 0) for k in ("low", "high", "stop"))
    if min(lo, hi) <= 0 or stop <= 0 or (stop >= max(lo, hi) if side == "CALL" else stop <= min(lo, hi)):
        return "مستويات الشرط أو وقفه غير صحيحة"
    if int(t.get("qty") or 0) <= 0:
        return "qty صفر"
    if menu is None:
        return "" if (t.get("symbol") or "").strip() else "بلا عقد"
    row = find_row(menu, t.get("symbol"))
    if not row or row.get("side") != side:
        return f"symbol ليس عقد {side} من القائمة"
    return ""


def dir_missing(st, d, side, menu, now, day):
    """H-ADIR: ما الذي ينقص قرار «انتظار» بعد اتجاه مؤكد، أو "" إن لم يلزم شيء."""
    if not side or d.get("action") != "انتظار" or not OPEN_T <= now.time() < LAST_BUY or own_block(st, day) or st.get("positions"):
        return ""
    new = d.get("trigger") or {}
    if new.get("side"):
        return trig_ready(new, side, menu)
    return trig_ready(st.get("trigger"), side) if st.get("trigger") else "لا trigger"


# H-BUNBOUND (9/12/2026، قرار المستخدم «لم أضع له قيوداً… يتداول بنفسه»): نص B الأساسي بلا بقايا القيود القديمة
RULES_B_BASE = (RULES
                .replace("العقد الواحد ≤ 30% من قيمة المحفظة؛ ≤ 3 مراكز مفتوحة.", "الحجم وعدد المراكز قرارك.")
                .replace("- لا شراء بعد 15:15 نيويورك؛ عقد اليوم يُغلق آلياً 15:50؛", "- عقد اليوم يُغلق آلياً 15:50؛")
                .replace(" الانتظار قرار مشروع إن لم تتضح الصورة.", ""))
assert RULES_B_BASE != RULES
RULES_B = RULES_B_BASE + """
لديك دروس من جلساتك السابقة في قسم «دروسك». «قاعدة» تأكدت في أيام مختلفة، و«فرضية» لم تتأكد بعد. طبّق ما ينطبق شرطه الآن،
واذكر في lessons_used أرقام الدروس التي أثرت في قرارك (مثل L1)، واتركها فارغة إن لم يؤثر درس. الدروس لا تتجاوز القواعد الثابتة.
تحديث H-BLEARN: الدروس إرشاد مبني على أيام قليلة، لا أوامر. بجانب كل درس عدد أيامه المؤيدة والمعارضة والفرص التي فوّتها.
للانتظار تكلفة: كل مرة يجعلك درس تنتظر ثم يتحرك السعر ≥0.5% خلال ساعة تُحسب ضده. ذاكرة صفقاتنا الحية أوسع دليلاً من درس صفقة أو صفقتين؛
إن تعارضا فاتبع الذاكرة والقراءة الحالية. لا تجعل درساً واحداً سبباً للانتظار طوال الجلسة.
تحديث H-COMMIT (4/12/2026): عند «انتظار» حدّد في trigger شرط دخولك القادم بمستوى SPX: الجهة، والمنطقة low–high التي إن لمسها السعر دخلت،
ووقف SPX الذي يلغي الفكرة، وحتى أي ساعة (HH:MM نيويورك)، وملاحظة قصيرة. بلا شرط: side فارغ وأصفار.
تحديث H-COMMIT2: kind="zone" يتحقق بلمس المنطقة low–high (إعادة اختبار)، وkind="break" يتحقق بإغلاق شمعة 5د فوق high لـCALL أو تحت low لـPUT
(انطلاق من نطاق). شرط «zone» يُلغى إذا ابتعد السعر 15 نقطة في اتجاه فكرتك دون لمسها؛ عندها ضع شرطاً جديداً من البنية الحالية.
تحديث H-TRUETRADER (5/12/2026): الشرط خطتك المكتوبة لا أمر. إن ظهر «⚡ شرطك تحقق» فأعد قراءة رد فعل السعر عند المستوى والسياق:
ادخل إن صمدت الفكرة، أو اتركها واذكر في wait_reason ما الذي تغيّر. وإن غيّرت شرطاً قائماً لم يتحقق فاذكر السبب في trigger.note."""

# H-TRUETRADER (5/12/2026، قرار المستخدم): معرفة + حرية + تفكير بالجهتين + خريطة مستويات، لـB وحده
SCHEMA_B["required"].append("scenarios")
SCHEMA_B["properties"]["scenarios"] = {
    "type": "object", "additionalProperties": False, "required": ["day_type", "likely", "alt", "cancel"],
    "properties": {"day_type": {"type": "string", "enum": ["اتجاه صاعد", "اتجاه هابط", "نطاق", "غير محسوم"]},
                   "likely": {"type": "string"}, "alt": {"type": "string"}, "cancel": {"type": "string"}}}
SCHEMA_B["required"] += ["wake", "plan", "requests", "watch"]          # H-BSELF؛ watch: عيون B (H-BEYES)
SCHEMA_B["properties"]["wake"] = {"type": "object", "additionalProperties": False, "required": ["minutes", "above", "below", "note"],
                                  "properties": {"minutes": {"type": "integer"}, "above": {"type": "number"},
                                                 "below": {"type": "number"}, "note": {"type": "string"}}}
SCHEMA_B["properties"]["plan"] = {"type": "array", "items": dp.PLAN_SCHEMA}
SCHEMA_B["properties"]["requests"] = {"type": "array", "items": {"type": "string"}}
SCHEMA_B["properties"]["watch"] = __import__("b_eyes").SCHEMA
SCHEMA_B["required"].append("playbook_used")
SCHEMA_B["properties"]["playbook_used"] = {"type": "string"}     # H-BTOOLS: اسم استراتيجية الدفتر التي بنيت عليها الصفقة أو ""
# المخرج المنظم له حد حجم: إضافات H-BSELF جعلت الخادم يرفض المخطط (400 grammar too large) فتوقف الصقر من 8/12.
# SCHEMA_B الكامل لأداة decide فقط؛ وكل طلب بمخرج منظم (الصقر والقرار الاحتياطي) يستعمل هذا.
SCHEMA_B_CORE = copy.deepcopy(SCHEMA_B)
B_BIG = ("wake", "plan", "requests", "watch")
for _k in B_BIG:
    SCHEMA_B_CORE["required"].remove(_k)
    del SCHEMA_B_CORE["properties"][_k]
RULES_TOOLS = """
تحديث H-BTOOLS (7/12/2026) بقرار المستخدم: أنت الآن متداول يملك أدواته، لا قارئ صورة جاهزة. المدخلات ملخص؛ اطلب ما تحتاجه:
- chart وindicator: اختر الفريم والمؤشر الذي يخدم قراءتك (لا تطلب كل شيء كل مرة؛ اطلب ما يجيب سؤالك الآن).
- levels: خريطة المستويات والجدران. news: أخبار اليوم (today) والأحداث القادمة بأثرها التاريخي (week).
- contracts: العقود المتاحة لك. **حدّك المعقول:** سعر الطلب ≤ 5$ (≤ 500$ للعقد) حتى يمكن شراؤه حقيقياً إن نجحت. اختر الرمز منها كما هو.
- backtest: اختبر أي فكرة على تاريخ SPY 5د منذ 2019 قبل أن تعتمد عليها، وقارنها بالدخول الساذج. هذا تعلّمك الحقيقي.
- playbook: دفترك. لا تسجّل استراتيجية إلا برقم اختبار (backtest_id)، وأوقف ما يفشل حياً. عند الشراء اكتب في playbook_used اسم الاستراتيجية
  التي بنيت عليها الصفقة (أو "" إن كانت قراءة حرة) حتى تُقاس نتيجتها الحية.
- library: مكتبتك (الدروس والدراسات كاملة). world: الوضع العالمي (آسيا، أوروبا، الدولار، بطاقة 09:00).
- جولاتك في الاستيقاظ الواحد حتى 8، فاطلب في الجولة الواحدة عدة أدوات معاً. أنهِ دائماً باستدعاء decide بقرارك الكامل."""
# H-BSELF (8/12/2026، قرار المستخدم بعد نقاش): B متداول مستقل يدير وقته وخطته وطلباته
RULES_SELF = """
تحديث H-BSELF (8/12/2026) بقرار المستخدم — من أنت: أنت متداول ومحلل مستقل، لا برنامج يُستدعى بجدول. معك حساب تجريبي،
ونحن إدارتك: نتابعك ونقيّمك آخر كل يوم. أنت تقرر كل شيء: متى تنظر للسوق، كيف تحضّر، ماذا تدرس، متى تدخل وتخرج، وما استراتيجيتك.
ما يفعله المتداولون المحترفون (معلومة لا أمر): يحضّرون شغلهم قبل الجلسة: يدرسون الوضع العام (نيويورك أمس، آسيا وأوروبا، العقود الآجلة،
الأخبار والأحداث، الشركات الثقيلة)، ويرتبون أوراقهم: الاتجاه المتوقع، المستويات، الأهداف، والعقود التي سيشترونها إن صعد أو هبط.
عند الافتتاح يختبرون تحليلهم ويعدّلونه. يبنون استراتيجيات لكل نوع يوم (اتجاه، تذبذب، أخبار)، ومنها صفقات سريعة بدخول وخروج ضيق
تأخذ فرصاً صغيرة. ويراجعون أنفسهم بعد الجلسة.
- **وقتك بيدك (wake):** اكتب متى توقظك الإدارة: minutes بعد كم دقيقة، above إذا تجاوز SPX هذا المستوى، below إذا نزل تحته (0 = لا).
  الإدارة تراقب السعر مجاناً كل 5 دقائق وتوقظك عند طلبك، أو عند تحقق شرطك الملتزم، أو إذا أُغلق مركزك آلياً؛ وإن لم تحدد شيئاً
  أيقظتك بعد 60 دقيقة. تعمل من 09:00 حتى 16:00 نيويورك. كل استيقاظ يكلّف من ميزانيتك اليومية (نحو 0.03–0.08$)، فأدِرها كما يدير المتداول رأس ماله.
- **عيونك (watch، H-BEYES 11/12/2026):** المتداول عيناه على الشاشة وعقله يعمل عند الحاجة. عيونك مجانية: اكتب ما تريد مراقبته
  والإدارة تفحصه كل دقيقة بلا تكلفة، وتوقظك فور تحقق أي تنبيه وتقول لك أيّه. أنت تختار الرموز والنقاط: أي سهم أو صندوق أمريكي أو SPX؛
  above/below سعر، chg_above/chg_below تغير اليوم % عن إغلاق أمس (مثلاً NVDA ≤ -2)، rsi_above/rsi_below (RSI 14 على SPY 5د)،
  vwap_above/vwap_below (SPX يعبر VWAP اليوم)، c15_above/c15_below (إغلاق شمعة 15د لـSPX فوق/تحت مستوى — طلبك 13/12)، news خبر مهم جديد على رمز (sym=MARKET لأي خبر عالي الأهمية). ابحث بنفسك عن القياديات
  المؤثرة بأداة quote (بلا رموز تعطيك أوزان أكبر الشركات). القائمة تُستبدل في كل قرار ([] = لا شيء)، والتنبيه المتحقق لحظة وضعه لا يُفعَّل.
  تفكيرك هو الذي يكلّف (~0.08$ للاستيقاظ)، والعيون لا تكلّف. مركزك المفتوح يُدار آلياً بوقفك وهدفك وتُوقَظ فور إغلاقه، فلا تحتاج أن تستيقظ لتتفقده.
  وقتك ما زال بيدك: minutes وabove/below في wake كما هي.
- **خطتك (plan):** اكتب خطتك لليوم عنصراً واحداً متى كتبتها أو عدّلتها، واتركها [] إن لم تتغير. الإدارة تختبر أهداف سيناريوهاتك
  من الشموع وتعرض لك ما تحقق منها، وتقيّمها آخر اليوم.
- **مواردك:** الدروس والدراسات (library)، الوضع العالمي (world)، وأدواتك الأخرى. اختبر الدروس بـbacktest قبل أن تعتمد عليها،
  وقرر بنفسك ماذا تأخذ منها وماذا تترك. ملاحظات الإدارة الجديدة في ملف management_notes_ar.md في مكتبتك.
- **طلباتك (requests):** إن احتجت شيئاً غير متاح (مؤشر، شاشة، بيانات، أداة) فاكتبه مع سببه؛ الإدارة تقرؤه آخر اليوم. وإلا [].
- **القيود الوحيدة:** الشرط الشرعي، سعر طلب العقد ≤ 5$، ميزانيتك اليومية، وأوقات السوق الفعلية (العقود تُتداول 09:30–16:00،
  وعقد اليوم يُغلق آلياً 15:50 قبل انتهائه). هذا يلغي ما يخالفه أعلاه (لا شراء بعد 15:15 وغيره).
- آخر اليوم تسألك الإدارة: هل حضّرت ولماذا، هل عرفت اتجاه السوق، لماذا دخلت أو لم تدخل، وما الاستراتيجية التي بنيتها."""
RULES_TRUE = """
تحديث H-TRUETRADER (5/12/2026) بقرار المستخدم: أنت متداول حقيقي لا منفّذ قواعد. في scenarios اكتب كل مرة: نوع اليوم (أو «غير محسوم»)،
والسيناريو الأرجح بجهته ومستواه، والبديل في الجهة الأخرى بشرطه، وما الذي يلغي الأرجح. **اقرأ الجهتين دائماً**: لا تحسم الاتجاه مسبقاً،
ودع رد فعل السعر عند مستويات «خريطة المستويات» يقرر. الوقف والهدف والحجم قرارك. دروسك ملاحظات حالات من أيامك، لا ممنوعات."""


def _load_brief():
    out = ""
    for f in ("agent_brief_ar.md", "management_notes_ar.md"):          # H-BSELF: ملاحظات الإدارة
        try:
            out += "\n" + open(os.path.join(ROOT, "knowledge", f), encoding="utf-8").read()
        except Exception:  # noqa: BLE001
            pass
    return out


B_KNOWLEDGE = _load_brief()
RULES_FREE_B = (RULES_FREE.replace(FEAR_LINE, "الدخول بعد اندفاع كبير خسر في أيام التذبذب وربح في أيام الاتجاه؛ احكم بنوع اليوم لا بخسارة سابقة.")
                .replace("الشرط الشرعي، لا شراء بعد 15:15، إغلاق عقد اليوم 15:50.", "الشرط الشرعي، وسعر العقد، وميزانيتك، وأوقات السوق.")
                .replace("هذا يلغي سقف 30% وحد 3 مراكز المذكورين أعلاه. ", ""))


# H-B2 (16/12/2026، قرار المستخدم «نعم، ابنِ B2 بعد الإغلاق»): B بلا حشو. تُرفع الدروس والدفتر والمعرفة والأدوات من مدخلاته،
# ويرى ورقة قراءة بالأرقام (read_sheet) وسجلّه المقيس، ويكتب فرضياته بشرط وهدف وإلغاء تُصحَّح آلياً بعد الإغلاق.
B2_FROM = "2026-12-17"
RULES_B2 = """أنت المتداول B (النسخة B2). محفظة ورقية بعقود SPX وSPY (SPXW). المستخدم متداول يقرأ الشارت، ويدرس طريقة تفكيرك ويقارنها بقراءته.
قيودك فقط: لا CALL وPUT مفتوحين على الأداة نفسها في وقت واحد (شرط شرعي: بِع أولاً)، سعر طلب العقد ≤ 5$، ميزانيتك اليومية، وأوقات السوق
(عقد اليوم يُغلق آلياً 15:50). تشتري بسعر الطلب وتبيع بسعر العرض، وتختار الرمز من القائمة كما هو. الحجم والوقف والهدف قرارك.
كيف يفكر المتداول (طريقة لا قواعد):
1) الخريطة أولاً: جدران الجاما والمحور والمستويات الخارجية ومواعيد الأخبار.
2) ورقة القراءة: أين تكرر الرفض وكم مرة، من يسيطر على الشموع، هل السعر في صندوق، هل أُغلقت شمعة عبر مستوى أو استُعيد بعد كسره،
   واتساع الشركات. الرفض عند دعم يعني أن المشترين يدافعون، وعند مقاومة أن البائعين يدافعون. كسر جدار ثم استعادته يدفع السعر عكس الكسر.
3) اكتب فرضياتك في hypotheses عند المستويين الأقرب للسعر فوقه وتحته، والجهتان دائماً، بنوعين:
   الكسر: إغلاق شمعة 5د فوق level (close_above، CALL) أو تحته (close_below، PUT)؛
   والارتداد/الرفض: لمس الدعم ثم إغلاق فوقه (bounce_up، CALL) أو لمس المقاومة ثم إغلاق تحتها (reject_down، PUT).
   مثال المستخدم: السعر بين 7138 و7166. إن رُفض عند 7166 ولم يكسرها فهو PUT (reject_down 7166) لا انتظار كسر 7138؛
   وإن ارتد من 7138 فهو CALL (bounce_up 7138) لا انتظار كسر 7166. وإن كُسر أحدهما فالكسر. هكذا لا يفوتك ما بين المستويين.
   والهدف target والإلغاء invalid بمستوى SPX. تُسجَّل قبل النتيجة وتُصحَّح بالشموع بعد الإغلاق، ويصلك سجلّها المقيس كل يوم بدل الدروس. [] إن لم يتغير شيء.
4) لا تدخل قبل تحقق شرطك، ولا تلاحق بعد اندفاع؛ ادخل عند الشرط أو عند إعادة اختبار المستوى. وبعد الكسر لا تحكم بشمعة واحدة:
   أكّد بإعادة الاختبار (قاع يبقى فوق المستوى المكسور أو قمة تبقى تحته)، وتدفّق خيارات SPX (علاوة الكول والبوت وصافي الدلتا)،
   والمسافة إلى المستوى التالي في الخريطة (خط التحول والجدران)، واتساع الشركات.
5) بعد الدخول: الهدف يُؤخذ لحظة بلوغه، فنافذته قد تكون دقائق، والوقت يأكل عقد اليوم حتى لو بقي السعر مكانه. ضع target_price وstop_price بسعر العقد
   (يُنفَّذان آلياً). الإدارة تراقب مركزك كل دقيقة بلا تكلفة وتوقظك إن اقترب من هدفه أو أعاد نصف ربحه، والقرار لك.
التنفيذ آلي (17/12/2026 بطلب المستخدم): مع كل فرضية اكتب symbol (العقد من القائمة كما هو، طلبه ≤ 5$) وqty. حين يتحقق شرطها
يشتري الكود العقد فوراً بلا سؤالك، ويبيعه فوراً حين يلمس SPX هدفها target أو إلغاءها invalid. فاكتب الفرضية التي تقبل تنفيذها،
وإن تغيّر رأيك قبل تحققها فاكتب بدلها أو اتركها تُلغى؛ symbol فارغ = فرضية للقياس بلا تنفيذ. توقَظ عند إغلاق كل شمعة 5د لتراجع شروطك.
فرضياتك التزام لا رأي: تبقى قائمة حتى تُلغى أو تبلغ هدفها، ولا تُستبدل بالجهة نفسها (أي فرضية جديدة بجهة لها فرضية قائمة تُهمَل).
تُفحص كل دقيقة، وتوقَظ لحظة إغلاق الشمعة التي تحقق شرطها. عندها ادخل، أو اكتب في wait_reason سبباً محدداً بالأرقام تغيّر منذ كتبتها
(مثل تدفق الخيارات انقلب أو الاتساع انهار). «لا أطارد» وحدها ليست سبباً، فالشرط شرطك والدخول عنده ليس مطاردة.
يوقظك السوق أيضاً بلا طلب منك: انتقال جدار، تغيّر الجاما ≥15% أو انقلابها، انقلاب صافي الدلتا قراءتين، أو حركة ≥15 نقطة منذ قرارك.
الافتتاح: توقَظ عند 09:30 وبعد اكتمال أول شمعة 5د. عند الافتتاح اقرأ الفجوة عن إغلاق أمس وموقع السعر من قمة أمس وقاعه ومن الخريطة،
واكتب خطة أول 5 دقائق في hypotheses وwatch (أي مستوى إن كُسر أو رُفض يوقظك). أول شمعة أكثر الشموع تذبذباً وفخاخاً: الانتباه لا يعني الدخول،
والدخول بشرطك المكتوب فقط. بعد اكتمالها احكم: هل تُملأ الفجوة أم تستمر، ومن سيطر على الشمعة.
وقتك بيدك: wake (minutes أو above/below مستوى SPX؛ 0 = لا) وwatch (عيون مجانية كل دقيقة، مثل c15_above/c15_below وabove/below).
كل استيقاظ يكلّف من ميزانيتك. اكتب كل النصوص بالعربية. عند عدم الشراء اجعل buy.symbol فارغاً وqty = 0. الثقة رقم من 0 إلى 1."""
SCHEMA_B2 = copy.deepcopy(SCHEMA)
SCHEMA_B2["required"] += ["wake", "watch", "hypotheses"]
SCHEMA_B2["properties"]["wake"] = copy.deepcopy(SCHEMA_B["properties"]["wake"])
SCHEMA_B2["properties"]["watch"] = __import__("b_eyes").SCHEMA
SCHEMA_B2["properties"]["hypotheses"] = {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["side", "kind", "level", "target", "invalid", "note"],
    "properties": {"side": {"type": "string", "enum": ["CALL", "PUT"]}, "kind": {"type": "string", "enum": ["close_above", "close_below", "bounce_up", "reject_down"]},
                   "level": {"type": "number"}, "target": {"type": "number"}, "invalid": {"type": "number"}, "note": {"type": "string"},
                   "symbol": {"type": "string"}, "qty": {"type": "integer"}}}}
SCHEMA_B2["properties"]["hypotheses"]["items"]["required"] += ["symbol", "qty"]
B2_SKIP = ("## نقاط الاتجاه", "## خلاصة البوت", "## خطة المستويات", "## توصيات البوت")     # آراء البوت الآلي لا حقائق
B2_NEAR, B2_GIVE, B2_MIN_GAIN = 0.8, 0.5, 0.3    # إيقاظ: 80% من طريق الهدف، أو إعادة نصف الربح بعد ربح ≥30%


B2_TO = "2026-12-18"     # أُوقف B2 بطلب المستخدم 18/12/2026 (58 قراراً كلها انتظار يوم 17/12)؛ يعود B السابق ويُراجَع بالنقاش


def is_b2(day):
    return B2_FROM <= str(day) < B2_TO


# ====================== H-B3 (18/12/2026): قواعد المستخدم لـB بعد يوم إدارة 17/12 ======================
B3_FROM = "2026-12-18"
B3_MAX_QTY, B3_MAX_TRADES, B3_LAST_BUY = 2, 3, dtime(15, 0)
B3_HALF_AT = 1.5          # +50%: يُباع النصف ويُحمى الباقي عند الدخول


def is_b3(day):
    return str(day) >= B3_FROM


RULES_B3 = """أنت المتداول B. محفظة ورقية (لا مال حقيقي) بعقود SPX وSPY (SPXW). المستخدم متداول يقرأ الشارت ويدرس طريقة تفكيرك.
الشرط الشرعي: لا CALL وPUT مفتوحين على الأداة نفسها معاً. اختر العقد من أداة contracts (الرمز كما هو). اكتب كل النصوص بالعربية.
## قواعد التداول (اتفق عليها المستخدم 18/12/2026؛ الكود ينفّذ ما بين [قوسين])
**المستوى:** إذا توقف SPX عند سترايك وتذبذب عنده فهو دعم أو مقاومة. السترايك التالي في كل جهة هو الهدف: الكسر صعوداً يتجه للأعلى،
والكسر هبوطاً للأدنى. جهّز عقود الجهتين مسبقاً (CALL للكسر صعوداً وPUT للكسر هبوطاً) واكتبها في trigger وwatch.
**الدخول:** عند إغلاق شمعة 5د خلف المستوى (كسر)، أو ارتداد/رفض واضح عند الحافة. في اتجاه اليوم، ولا تعكسه إلا والتدفق
(الجاما والدلتا والعلاوات) معك. لا دخول إن كان الهدف أقرب من سترايك كامل.
**الحجم:** سعر العقد ≤ 5$ (≤ 500$) وهو سقف خسارتك؛ [عقد أو عقدان فقط].
**عند الشراء اكتب في buy:** spx_level = المستوى المكسور أو الحافة التي دخلت عليها، وspx_target = السترايك الهدف.
stop_price = 0 (لا وقف على سعر العقد). target_price = سعر العقد × 1.3 في يوم التذبذب (بيع الكل عند +30%)، وإلا 0.
**الخروج بالربح:** [عند +50% يُباع نصف العقود ويُحمى الباقي عند سعر الدخول؛ بعقد واحد يُباع كله]، [أو عند لمس SPX للهدف].
**الخروج بالخسارة:** [إذا أغلقت شمعة 5د عائدة خلف spx_level (فشل الكسر)]، أو [إذا انقلب صافي الدلتا ضد عقدك قراءتين متتاليتين
وأكدها السعر بشمعة 5د مغلقة ضدك] ولو بخسارة صغيرة. نزول العقد وحده ليس سبباً للخروج. لا ترفع الوقف إلى الدخول قبل نصف الطريق للهدف.
**الانضباط:** [3 صفقات في اليوم كحد أقصى]، لا تعود للجهة نفسها بعد خسارة إلا بتكوّن جديد، [لا دخول بعد 15:00].
الانتظار قرار مشروع حين لا يتحقق شرط، لكن إذا تحقق شرطك المكتوب فادخل ولا تخترع سبباً جديداً للتأجيل.
اكتب lessons_used = [] (الدروس القديمة في مكتبتك عند الحاجة فقط).""" + AUTO_RULE
RULES_B3_TAIL = "\n\nقواعد التداول في أول هذا النص تلغي كل ما يخالفها أعلاه (القيود والوقف والحجم والأوقات)."


def b3_schema(day=""):
    sc = copy.deepcopy(SCHEMA_B)
    if is_bdir(day):                             # الاتجاه أولاً في الترتيب
        sc["required"] = ["market_view"] + sc["required"]
        sc["properties"] = {"market_view": copy.deepcopy(SCHEMA_A_DIR["properties"]["market_view"]), **sc["properties"]}
    bp = sc["properties"]["buy"]
    bp["properties"]["spx_level"] = {"type": "number"}
    bp["properties"]["spx_target"] = {"type": "number"}
    bp["required"] = bp["required"] + ["spx_level", "spx_target"]
    return sc


def b3_block(st, d, day, now):
    """قيود H-B3 على الشراء: سبب الرفض أو None. ويقصّ الكمية إلى عقدين ويلغي وقف سعر العقد."""
    b = d.get("buy") or {}
    if now.time() > B3_LAST_BUY:
        return f"لا دخول بعد {B3_LAST_BUY:%H:%M} (قاعدة 17)"
    n = sum(1 for x in st.get("positions", []) + st.get("closed", []) if str(x.get("time", ""))[:10] == day)
    if n >= B3_MAX_TRADES:
        return f"بلغ {B3_MAX_TRADES} صفقات اليوم (قاعدة 15)"
    b["qty"] = max(0, min(int(b.get("qty") or 0), B3_MAX_QTY))
    b["stop_price"] = 0
    return None


# H-BDIR (19/12/2026، قرار المستخدم «نعم» بعد مراجعة 37 صفقة: أول صفقة في اليوم ربحت 1 من 8، وتداول الجهتين في 6 من 8 أيام):
# لا دخول لـB إلا في اتجاه قرأه هو مرتين متتاليتين بينهما 5 دقائق، ولا عكس للجهة إلا بتأكيد جديد. الخروج كما هو.
B_DIR_FROM, B_DIR_GAP = "2026-12-21", 5
SIDE_AR = {"CALL": "صعود", "PUT": "هبوط"}


def is_bdir(day):
    return str(day) >= B_DIR_FROM


RULES_B_DIR = """
## الاتجاه المؤكد (H-BDIR، اتفق عليه المستخدم 19/12/2026، ويتقدّم على ما سبق)
مراجعة 37 صفقة لك: أول صفقة في اليوم ربحت 1 من 8، واشتريت الجهتين في 6 من 8 أيام. المشكلة دخول قبل وضوح الاتجاه ثم عكسه.
- market_view.direction في كل قرار: اتجاه اليوم من حركة السوق وحدها (السعر مقابل VWAP والمتوسطات اللحظية، تتابع القمم والقيعان
  منذ الافتتاح، عقود ES)، والدليل في evidence. «محايد» إن لم يتضح. قرب القمة أو القاع والملاحقة مخاطر دخول تُكتب في entry_risk، وليست دليل اتجاه.
- [يتأكد اتجاهك بقراءتين متتاليتين منك بعد الافتتاح بينهما 5 دقائق على الأقل، ولا شراء ولا شراء آلي إلا في جهته.]
  [بعد أول قراءة لاتجاه جديد توقَظ خلال 5 دقائق لتقرأ ثانية.] احكم في الثانية من جديد على ما تراه، ولا تكررها لتفتح الدخول.
- [لا تعكس الجهة إلا بقراءتين متتاليتين للاتجاه الجديد.] قراءة عكسية واحدة تلغي التأكيد القديم وتوقف الدخول.
- اكتب trigger في جهة الاتجاه الذي تقرؤه."""


def b_dir_side(st, day):
    v = st.get("b_dir") or {}
    return v.get("side", "") if v.get("day") == day else ""


def b_dir_block(st, side, day):
    """H-BDIR: سبب منع الشراء في جهة side، أو ""."""
    if not is_bdir(day) or side == b_dir_side(st, day):
        return ""
    have = b_dir_side(st, day)
    return f"اتجاهك المؤكد {SIDE_AR[have]} والعقد {side}" if have else f"لا اتجاه مؤكد بعد لشراء {side} (يلزم قراءتان متتاليتان)"


def b_dir_read(st, d, now, spx=None):
    """يسجل قراءة B بعد الافتتاح ويضبط استيقاظ القراءة الثانية. يرجع ملاحظة السجل."""
    mv, day = d.get("market_view"), now.date().isoformat()
    if now.time() < OPEN_T:
        return ""
    if not isinstance(mv, dict) or mv.get("direction") not in ("صعود", "هبوط", "محايد"):
        return "بلا قراءة اتجاه"                       # قراءة ناقصة لا تؤكد ولا تلغي
    side = dir_update(st, d, now, spx, "b_dir", B_DIR_GAP)
    note = f"رأيه: {mv['direction']} ({short(mv.get('evidence', ''), 80)})، المؤكد: {SIDE_AR.get(side, 'لا شيء')}"
    if not side and mv["direction"] != "محايد" and now.time() < B3_LAST_BUY:
        w = d["wake"] if isinstance(d.get("wake"), dict) else {}
        w["minutes"] = min(int(w.get("minutes") or 0) or B_DIR_GAP, B_DIR_GAP)
        d["wake"] = w
    return note


def b_dir_text(st, day):
    v = st.get("b_dir") or {}
    if v.get("day") != day or not v.get("n"):
        return "## اتجاهك المؤكد\nلا قراءة بعد الافتتاح اليوم. لا شراء قبل قراءتين متتاليتين."
    if v["side"]:
        return (f"## اتجاهك المؤكد: {SIDE_AR[v['side']]} (منذ {v['since']}" + (f" عند SPX {v['spx']:,.1f}" if v.get("spx") else "")
                + f")\nالشراء {v['side']} فقط حتى تغيّر قراءتك مرتين.")
    last = SIDE_AR.get(v["last"], "محايد")
    return f"## اتجاهك المؤكد: لا شيء\nآخر قراءة لك {last} ({v['t'][11:16]}). لا شراء قبل قراءتين متتاليتين بينهما {B_DIR_GAP} دقائق."


# ظل الوقف: كل صفقة لـB تُدار أيضاً على الورق بالخروج نفسه، لكن الخسارة تُقطع بإغلاق شمعة 5د بعد 8 نقاط SPX ضد الدخول
# بدل فشل الكسر وانقلاب الدلتا ووقف الشرط. للقياس فقط؛ لا يراه B ولا يغيّر محفظته.
SH8_PTS = 8.0


def sh8_path():
    return os.path.join(os.path.dirname(STATE), "ai_trader_b_shadow8.json")


def sh8_load():
    if not os.path.exists(sh8_path()):
        return {"cash": 0.0, "positions": [], "closed": [], "seen": [], "lost": []}
    return json.load(open(sh8_path(), encoding="utf-8"))


def _base_id(p):
    return str(p["id"]).removesuffix("-h")


def sh8_run(st, now, get_quotes=None, spx=None, bars=None):
    """يضيف صفقات B الجديدة إلى الظل ويديرها. يُستدعى كل دقيقة، ويعمل بعد إغلاق الصفقة الحقيقية أيضاً."""
    day = now.date().isoformat()
    sh, real = sh8_load(), {}
    n0 = (len(sh["seen"]), len(sh["closed"]), len(sh["lost"]))
    for p in st.get("positions", []) + st.get("closed", []):
        if str(p.get("time", ""))[:10] == day and is_bdir(day):
            real.setdefault(_base_id(p), []).append(p)
    for i, ps in real.items():
        if i in sh["seen"] or not ps[0].get("spx_entry"):
            continue
        sh["seen"].append(i)
        q = {k: ps[0][k] for k in ("symbol", "under", "side", "strike", "expiry", "entry", "time")}
        q.update(id=i, qty=sum(x["qty"] for x in ps), stop=0.0, target=float(ps[0].get("target") or 0),
                 spx_target=float(ps[0].get("spx_target") or 0), spx0=float(ps[0]["spx_entry"]))
        sh["positions"].append(q)
    for p in [x for x in sh["positions"] if x["expiry"] < day]:      # انتهى بلا سعر: خارج المقارنة
        sh["positions"].remove(p)
        sh["lost"].append(_base_id(p))
    half0 = [bool(p.get("half")) for p in sh["positions"]]
    if sh["positions"]:
        marks = {x["symbol"]: x for x in (get_quotes or quotes)(sorted({p["symbol"] for p in sh["positions"]}))}
        if spx is None:
            import live_quotes as lq
            spx = spx_spot()
        if bars is None:
            bars = b2_bars(now, {"SPX": spx})[0]
        auto_exits(sh, marks, now)
        b3_exits(sh, marks, spx, bars, now)
    if n0 != (len(sh["seen"]), len(sh["closed"]), len(sh["lost"])) or half0 != [bool(p.get("half")) for p in sh["positions"]]:
        json.dump(sh, open(sh8_path(), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return sh


def sh8_text(st, day):
    """سطر التقرير: الخروج الحقيقي مقابل الظل للصفقات المغلقة في الطرفين."""
    sh = sh8_load()
    still = {_base_id(p) for p in sh["positions"] + st.get("positions", [])} | set(sh["lost"])
    a, b = {}, {}
    for src, out in ((st.get("closed", []), a), (sh["closed"], b)):
        for p in src:
            out[_base_id(p)] = out.get(_base_id(p), 0.0) + float(p["pnl"])
    ids = [i for i in b if i in a and i not in still]
    if not ids:
        return ""
    today = [i for i in ids if any(_base_id(p) == i and str(p["time"])[:10] == day for p in sh["closed"])]
    line = lambda xs: f"{len(xs)} صفقة: الفعلي {sum(a[i] for i in xs):+,.0f}$، الظل {sum(b[i] for i in xs):+,.0f}$"  # noqa: E731
    return f"🧪 ظل وقف 8 نقاط SPX | اليوم {line(today)} | منذ {B_DIR_FROM} {line(ids)}"


def sell_part(st, p, k, bid, now, why):
    """يبيع k عقوداً من المركز ويبقي الباقي مفتوحاً."""
    if k >= p["qty"]:
        return close_position(st, p, bid, now, why)
    part = dict(p, qty=k, id=p["id"] + "-h")
    p["qty"] -= k
    st["positions"].append(part)
    return close_position(st, part, bid, now, why)


def b3_flow_against(side, entry_t, path=None, day=None):
    """صافي الدلتا ضد العقد في آخر قراءتين بعد الدخول."""
    try:
        fl = pd.read_csv(path or os.path.join(ROOT, "spx_flow_log.csv"), dtype={"time": str})
        fl = fl[fl["date"].astype(str) == (day or entry_t[:10])]
        fl = fl[fl["time"].str[:5] > entry_t[11:16]]
        tail = [float(x) for x in fl["net_delta"].iloc[-2:]]
    except Exception:  # noqa: BLE001
        return None
    if len(tail) < 2:
        return None
    bad = all(x < 0 for x in tail) if side == "CALL" else all(x > 0 for x in tail)
    return f"صافي الدلتا ضد العقد قراءتين ({tail[-1] / 1000:+,.0f} ألف)" if bad else None


def b3_exits(st, marks, spx, bars, now, flow_path=None):
    """H-B3 كل دقيقة: نصف الربح عند +50%، حماية الدخول، هدف SPX، فشل الكسر، انقلاب الدلتا مع شمعة ضد."""
    out = []
    done = None
    if bars is not None and len(bars):
        done = bars[bars.index + pd.Timedelta(minutes=5) <= now]
    for p in list(st["positions"]):
        q = marks.get(p["symbol"])
        if not q:
            continue
        bid, e, bull = float(q.get("bid") or 0), float(p["entry"]), p["side"] == "CALL"
        lv, tg = float(p.get("spx_level") or 0), float(p.get("spx_target") or 0)
        if not p.get("half") and bid >= B3_HALF_AT * e:
            p["half"] = True
            k = p["qty"] // 2 if p["qty"] >= 2 else 1
            out.append(sell_part(st, p, k, bid, now, f"ربح +{(bid / e - 1) * 100:.0f}%: بيع {k} عقد وحماية الباقي عند الدخول"))
            continue
        if p.get("half") and bid <= e:
            out.append(close_position(st, p, bid, now, f"عاد العقد لسعر الدخول {e:.2f} بعد أخذ النصف"))
            continue
        if tg and spx and (spx >= tg if bull else spx <= tg):
            out.append(close_position(st, p, bid, now, f"لمس SPX الهدف {tg:,.1f}"))
            continue
        if done is None or not len(done):
            continue
        t0 = datetime.fromisoformat(p["time"])
        t0 = t0 if t0.tzinfo else t0.replace(tzinfo=now.tzinfo)
        after = done[done.index + pd.Timedelta(minutes=5) > t0]        # شموع اكتملت بعد الدخول فقط
        if not len(after):
            continue
        c, o = float(after["Close"].iloc[-1]), float(after["Open"].iloc[-1])
        if p.get("spx0"):                          # ظل H-BDIR فقط: 8 نقاط SPX بدل فشل الكسر والدلتا
            if (c <= p["spx0"] - SH8_PTS if bull else c >= p["spx0"] + SH8_PTS):
                out.append(close_position(st, p, bid, now, f"ظل: شمعة 5د أغلقت {c:,.1f}، ضد الدخول {p['spx0']:,.1f} بـ{SH8_PTS:g} نقاط أو أكثر"))
            continue
        if lv and (c < lv if bull else c > lv):
            out.append(close_position(st, p, bid, now, f"فشل الكسر: شمعة 5د أغلقت {c:,.1f} خلف المستوى {lv:,.1f}"))
            continue
        fa = b3_flow_against(p["side"], p["time"], flow_path, now.date().isoformat())
        if fa and (c < o if bull else c > o):
            out.append(close_position(st, p, bid, now, f"{fa} وأكدتها شمعة 5د ضد العقد ({c:,.1f})"))
    return out


def b2_text(text):
    """مدخلات gather بلا أقسام رأي البوت الآلي."""
    return "\n\n".join(p for p in text.split("\n\n") if not p.startswith(B2_SKIP))


def spx_real_bars(now, fetch=None, build=None):
    """شموع SPX 5د الحقيقية (ياهو ^GSPC) لآخر 5 أيام. ذيل ياهو المتأخر (~15د) يُستكمل بـSPY × نسبة التداخل
    (وسيط آخر 6 شموع مشتركة) عبر live_bars.build كبوت SPX، فلا يبقى من SPY إلا آخر شموع قليلة. None عند التعذر."""
    try:
        if fetch is None:
            import yfinance as yf
            fetch = lambda: yf.Ticker("^GSPC").history(period="5d", interval="5m")  # noqa: E731
        ix = fetch()
        if ix is None or ix.empty:
            return None
        ix = ix[["Open", "High", "Low", "Close"]].astype(float)
        ix.index = ix.index.tz_convert(now.tzinfo)
        if build is None:
            import live_bars
            build = live_bars.build
        ext, info = build(ix, now)
        if info.get("status") == "ok":
            ix = ext[["Open", "High", "Low", "Close"]].astype(float)
        return ix[ix.index <= now - pd.Timedelta(minutes=5)]          # المكتملة فقط
    except Exception as e:  # noqa: BLE001
        print("شموع SPX الحقيقية:", type(e).__name__, e)
        return None


def b2_bars(now, spot):
    """(شموع SPX 5د لليوم، (إغلاق، قمة، قاع) أمس) أو (None، None). المصدر شموع SPX الحقيقية (16/12/2026، طلب المستخدم:
    SPY × نسبة تنحرف بضع نقاط عن مستويات SPX)؛ وإن تعذرت فـSPY × النسبة كما كان."""
    try:
        b = spx_real_bars(now)
        if b is None or not len(b) or not (b.index.date == now.date()).any():
            b = today_bars(now, 5)
            if b is None or not len(b):
                return None, None
            b = b[["Open", "High", "Low", "Close"]].astype(float) * b_ratio(spx_ratio(spot))
        t = b[b.index.date == now.date()]
        past = sorted({x for x in b.index.date if x < now.date()})
        y = b[b.index.date == past[-1]] if past else None
        prev = (float(y["Close"].iloc[-1]), float(y["High"].max()), float(y["Low"].min())) if y is not None and len(y) else None
        return t, prev
    except Exception as e:  # noqa: BLE001
        print("B2 الشموع:", type(e).__name__, e)
        return None, None


def pos_wake(st, marks):
    """H-B2: مراقبة المركز كل دقيقة. يحدّث أعلى عرض لكل مركز ويرجع سبب إيقاظ أو "". كل سبب مرة واحدة للمركز."""
    out = []
    for p in st.get("positions") or []:
        q = marks.get(p["symbol"])
        if not q or not float(q.get("bid") or 0):
            continue
        bid, e = float(q["bid"]), float(p["entry"])
        p["peak"] = max(float(p.get("peak") or 0), bid)
        done = p.setdefault("woke", [])
        tg = float(p.get("target") or 0)
        if tg > e and bid >= e + B2_NEAR * (tg - e) and "near" not in done:
            done.append("near")
            out.append(f"مركزك {p['side']} {p['strike']:g} اقترب من هدفه: العرض {bid:.2f} والهدف {tg:.2f} (الدخول {e:.2f})")
        elif p["peak"] >= e * (1 + B2_MIN_GAIN) and bid <= e + B2_GIVE * (p["peak"] - e) and "give" not in done:
            done.append("give")
            out.append(f"مركزك {p['side']} {p['strike']:g} أعاد نصف ربحه: بلغ {p['peak']:.2f} والعرض الآن {bid:.2f} (الدخول {e:.2f})")
    return "؛ ".join(out)


def scenario_note(d):
    s = d.get("scenarios") or {}
    if not s:
        return ""
    return f"يوم: {s.get('day_type', '')} | أرجح: {short(s.get('likely', ''), 90)} | بديل: {short(s.get('alt', ''), 90)}"

try:
    from trader_context import PLAYBOOK as B_PLAYBOOK  # دفتر اللعب لـB (3/12/2026)
except Exception:  # noqa: BLE001
    B_PLAYBOOK = ""

LESSON = {"type": "object", "additionalProperties": False, "required": ["condition", "action", "evidence"],
          "properties": {"condition": {"type": "string"}, "action": {"type": "string"}, "evidence": {"type": "string"}}}
REVIEW_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["summary", "new", "confirmed", "contradicted"],
                 "properties": {"summary": {"type": "string"}, "new": {"type": "array", "items": LESSON},
                                "confirmed": {"type": "array", "items": {"type": "string"}},
                                "contradicted": {"type": "array", "items": {"type": "string"}}}}
REVIEW_RULES = """أنت مدرب تداول يراجع جلسة متداول خيارات ورقي ليتعلم منها. لا تقيّم الربح وحده: قرار جيد قد يخسر وقرار سيئ قد يربح.
ابحث عن الأنماط القابلة للتكرار: توقيت الدخول، المطاردة، الخروج المبكر أو المتأخر، الدخول قرب الجدران، اختيار العقد، حجم المركز، قرارات الانتظار.
اكتب في new حتى 3 دروس جديدة فقط إن كانت مفيدة فعلاً، ولا تكرر درساً موجوداً. كل درس:
- condition: شرط سوقي يمكن فحصه وقت القرار، قبل معرفة ما سيحدث بعده (مثل: السعر قرب جدار البيع بعد هبوط يتجاوز 2%).
- action: ماذا يفعل عند تحقق الشرط، ضمن ما يملكه المتداول فقط: الشراء أو الانتظار، واختيار العقد، والكمية، ووقف وهدف ثابتان، وبيع المركز كاملاً.
- evidence: الدليل من صفقات اليوم بالأرقام الموجودة فقط، دون حساب مجاميع جديدة.
ممنوع الدرس الاتجاهي العام مثل «اشترِ PUT» أو «السوق هابط»: يجب أن يصلح في يوم صاعد وهابط وعرضي.
ممنوع اقتراح تجاوز حدود المحفظة أو الشرط الشرعي.
لا تكتب درساً جديداً من صفقة أو صفقتين إلا إن أيدته «ذاكرة صفقاتنا الحية» المرفقة، واذكر في evidence عدد الصفقات التي بُني عليها.
انظر «تكلفة الانتظار»: إن جعل درسٌ المتداول ينتظر ثم تحرك السعر ≥0.5% ففوّت الفرصة، فضع الدرس في contradicted. يوم بلا صفقات لا يؤكد درساً.
في confirmed وcontradicted ضع أرقام الدروس القديمة التي انطبق شرطها اليوم فقط: confirmed إن صدقت، وcontradicted إن خالفتها النتيجة.
summary: جملتان بالعربية عن أهم ما حدث في الجلسة. اكتب كل شيء بالعربية الواضحة دون أسماء حقول.
تحديث H-TRUETRADER (5/12/2026): اكتب الدروس الجديدة «ملاحظات حالات»: condition = الإعداد كما يُرى وقت القرار (نوع اليوم، المستوى، رد فعل السعر)،
وaction = ما نجح أو كان سينجح (الجهة، ومكان الدخول، والوقف، والهدف)، وevidence = ما حدث بالأرقام. انظر «فرص اليوم»: كل حركة كبيرة لم يكن فيها
المتداول فرصة فائتة، فاكتب ما كان سيلتقطها وكم تحرك السعر. **ممنوع الدرس المانع** (انتظر، لا تشترِ، قلّل) إلا إن أيدته «ذاكرة صفقاتنا الحية»
بعشر صفقات على الأقل، واذكر العدد."""


# ====================== الذاكرة (دوال صافية) ======================
def new_memory():
    return {"next": 1, "lessons": [], "reviews": []}


def _neg(x):
    return len(x["against"]) + len(x.get("missed", []))


def lesson_status(x):
    seen = len(x["seen"])
    return "قاعدة" if seen >= RULE_DAYS and seen >= 2 * _neg(x) else "فرضية"


def missed_moves(bars, waits, minutes=MISS_MIN):
    """H-BLEARN: لكل درس استُشهد به في قرار انتظار، أقصى حركة SPY ٪ (أي اتجاه) خلال minutes بعده. waits: [(وقت، [L..])]."""
    out = {}
    if bars is None or not len(bars):
        return out
    for t, ids in waits:
        t = pd.Timestamp(t)
        w = bars[(bars.index > t) & (bars.index <= t + pd.Timedelta(minutes=minutes))]
        ref = bars[bars.index <= t]
        if not len(w) or not len(ref):
            continue
        px = float(ref["Close"].iloc[-1])
        mv = max(float(w["High"].max()) / px - 1, 1 - float(w["Low"].min()) / px) * 100
        for i in ids:
            out[i] = max(out.get(i, 0.0), mv)
    return out


def waits_from_log(log, day):
    """قرارات الانتظار اليوم مع الدروس المستشهد بها من عمود الملاحظة."""
    out = []
    if log is None or not len(log):
        return out
    d = log[(log["time"].str[:10] == day) & (log["action"] == "انتظار")]
    for r in d.itertuples():
        note = str(r.note)
        if "دروس:" in note:
            ids = [x.strip() for x in note.split("دروس:")[1].split("|")[0].split(",") if x.strip()]
            out.append((r.time, ids))
    return out


def apply_review(mem, rv, day, traded=True, missed=None):
    """يطبّق مراجعة يوم مرة واحدة. يرجع الدروس الجديدة المقبولة.
    H-BLEARN: لا «تأييد» في يوم بلا صفقات (traded=False)، والحركة الفائتة ≥ MISS_PCT بعد انتظار بسبب درس تُسجَّل ضده."""
    if day in [r["day"] for r in mem["reviews"]]:
        return []
    by_id = {x["id"]: x for x in mem["lessons"]}
    for key, ids in (("seen", rv.get("confirmed") if traded else []), ("against", rv.get("contradicted"))):
        for i in ids or []:
            if i in by_id and day not in by_id[i][key]:
                by_id[i][key].append(day)
    if not traded:
        for i, mv in (missed or {}).items():
            if i in by_id and mv >= MISS_PCT and day not in by_id[i].setdefault("missed", []) and day not in by_id[i]["against"]:
                by_id[i]["missed"].append(day)
    mem["lessons"] = [x for x in mem["lessons"] if not (_neg(x) >= 2 and _neg(x) >= len(x["seen"]))]
    added = []
    for n in (rv.get("new") or [])[:MAX_NEW]:
        cond, act = str(n.get("condition") or "").strip(), str(n.get("action") or "").strip()
        if len(cond.split()) < 3 or not act:
            continue
        x = {"id": f"L{mem['next']}", "condition": cond, "action": act, "evidence": str(n.get("evidence") or "").strip(),
             "born": day, "seen": [], "against": [], "used": 0}
        mem["next"] += 1
        mem["lessons"].append(x)
        added.append(x)
    mem["lessons"].sort(key=lambda x: (lesson_status(x) == "قاعدة", len(x["seen"]) - len(x["against"]), x["born"]), reverse=True)
    mem["lessons"] = mem["lessons"][:MAX_LESSONS]
    mem["reviews"].append({"day": day, "summary": rv.get("summary", "")})
    kept = {x["id"] for x in mem["lessons"]}
    return [x for x in added if x["id"] in kept]


def memory_text(mem):
    L = ["## دروسك من الجلسات السابقة"]
    for x in mem["lessons"]:
        L.append(f"- [{x['id']}] ({lesson_status(x)}؛ أيدته {len(x['seen'])} أيام تداول، ضده {len(x['against'])}، "
                 f"فوّت فرصاً {len(x.get('missed', []))} أيام) إذا {x['condition']} ← {x['action']}")
    if len(L) == 1:
        L.append("- لا دروس بعد.")
    return "\n".join(L)


# H-BPREBUY (15/12/2026، قرار المستخدم «اعرض عليه الدرس قبل الشراء»): مراجعة قصيرة قبل كل شراء لـB. تذكير لا منع.
PREBUY_SCHEMA = {"type": "object", "additionalProperties": False,
                 "properties": {"decision": {"type": "string", "enum": ["تأكيد", "إلغاء"]},
                                "matched_lessons": {"type": "array", "items": {"type": "string"}},
                                "why": {"type": "string"}},
                 "required": ["decision", "matched_lessons", "why"]}


def prebuy_text(d, mem, st, day):
    b = d.get("buy") or {}
    sym = str(b.get("symbol") or "")
    today = [c for c in st.get("closed", []) if str(c.get("exit_time", ""))[:10] == day]
    opened = [p for p in st.get("positions", []) if str(p.get("time", ""))[:10] == day]
    L = ["## مراجعة قبل الشراء (تذكير لا منع؛ القرار لك)",
         f"الشراء المقترح: {sym} · وقف {b.get('stop_price')} · هدف {b.get('target_price')} · يلغيه: {b.get('invalidation', '')}",
         f"قراءتك: {d.get('market_read', '')}", "", "## صفقاتك اليوم"]
    L += [f"- {c.get('time', '')[11:16]} {c.get('side')} {c.get('strike'):g} ← خرجت {c.get('exit_time', '')[11:16]} "
          f"({c.get('why', '')}) {c.get('pnl', 0):+.0f}$" for c in today] or ["- لا صفقات مغلقة اليوم."]
    L += [f"- مفتوحة: {p.get('time', '')[11:16]} {p.get('side')} {p.get('strike'):g}" for p in opened]
    L += ["", memory_text(mem), "",
          "## المطلوب",
          "1) اذكر في matched_lessons أرقام الدروس التي يطابق شرطها هذه الصفقة (فارغة إن لم يطابق شيء).",
          "2) إن خسرت اليوم صفقة بالاتجاه نفسه، فهل هذه تكرار لها؟",
          "3) في why: لماذا هذه الصفقة مختلفة عن الدرس المطابق، أو لماذا تلغيها. جملتان على الأكثر.",
          "4) decision: «تأكيد» أو «إلغاء». أنت حر في الحالتين."]
    return "\n".join(L)


def prebuy_review(d, mem, st, day, now, client=None):
    """يرجع (القرار بعد المراجعة، ملاحظة السجل). أي فشل أو نفاد ميزانية = الشراء كما هو مع ملاحظة."""
    if spent_today(now) >= B_DAILY_USD - B_RESERVE:
        return d, "مراجعة الدروس: تُخطيت (الميزانية)"
    try:
        if client is None:
            import anthropic
            client = anthropic.Anthropic(api_key=(os.getenv("ANTHROPIC_API_KEY") or "").strip(), timeout=120.0)
        r = client.messages.create(model=B_MODEL, max_tokens=1500, messages=[{"role": "user", "content": prebuy_text(d, mem, st, day)}],
                                   output_config={"effort": "low", "format": {"type": "json_schema", "schema": PREBUY_SCHEMA}})
        _agent_log(now, "prebuy", r, B_MODEL)
        v = json.loads(next(x.text for x in r.content if getattr(x, "type", "") == "text"))
    except Exception as e:  # noqa: BLE001
        print("مراجعة الدروس:", type(e).__name__, e)
        return d, f"مراجعة الدروس: تعذرت ({type(e).__name__})"
    ids = ", ".join(v.get("matched_lessons") or []) or "لا درس"
    if v.get("decision") == "إلغاء":
        return (dict(d, action="انتظار", wait_reason=f"ألغيت الشراء بعد مراجعة الدروس: {v.get('why', '')}"),
                f"مراجعة الدروس: ألغى ({ids}) {v.get('why', '')}")
    return d, f"مراجعة الدروس: أكّد ({ids}) {v.get('why', '')}"


def mark_used(mem, ids):
    for x in mem["lessons"]:
        if x["id"] in (ids or []):
            x["used"] = x.get("used", 0) + 1


def load_memory():
    try:
        return json.load(open(MEMORY, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return new_memory()


def save_memory(mem):
    json.dump(mem, open(MEMORY, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


# ====================== المحفظة (دوال صافية) ======================
def new_state():
    return {"cash": START_CASH, "positions": [], "closed": [], "decisions": 0, "report_day": ""}


def equity(st, marks):
    return st["cash"] + sum(p["qty"] * 100 * marks.get(p["symbol"], {}).get("bid", p["entry"]) for p in st["positions"])


def find_row(menu, sym):
    """صف العقد من القائمة مع تجاهل المسافات: رموز Tastytrade محشوة (SPY   261130C…) والنموذج قد يكتبها بمسافة واحدة."""
    k = (sym or "").replace(" ", "").upper()
    if not k:
        return None
    row = next((r for r in menu if r["symbol"].replace(" ", "").upper() == k), None)
    if row is None and len(k) >= 15:          # 18/12/2026: كتب الرمز بلا الأداة (261216C00692000) فرُفض 3 مرات
        tail = [r for r in menu if r["symbol"].replace(" ", "").upper().endswith(k)]
        row = tail[0] if len(tail) == 1 else None
    return row


# H-OPPFREE (20/12/2026، قرار المستخدم «لنوقف الشرط الشرعي الآن… وقت التداول الحقيقي سوف ألتزم بهذا الشرط»): المركز المفتوح
# لا يمنع A وB من دخول الجهة الأخرى على الأداة نفسها. ورقي فقط؛ الصقر وV9 كما هما. عند ربط حساب حقيقي يُعاد الشرط.
OPP_FREE_FROM = "2026-12-21"
OPP_NEW = ("يجوز أن يكون CALL وPUT مفتوحين على الأداة نفسها معاً: مركزك القديم لا يمنعك من دخول الجهة الجديدة حين يتحقق شرطها، "
           "ولك أن تبيعه أو تتركه لقواعد خروجه.")
OPP_SWAPS = (("لا تجمع CALL وPUT مفتوحين على الأداة نفسها في وقت واحد (شرط شرعي): لتغيير الاتجاه عليها بِع المركز أولاً.", OPP_NEW),
             ("الشرط الشرعي: لا CALL وPUT مفتوحين على الأداة نفسها معاً.", OPP_NEW),
             ("الشرط الشرعي، ", ""))


def opp_free(day):
    return str(day) >= OPP_FREE_FROM


def opp_own(r):
    """قاعدة كتبها A لنفسه تمنع الجهتين معاً."""
    return "CALL" in str(r) and "PUT" in str(r) and "معا" in str(r)


def opp_rules(text, day):
    """تعليمات A وB بلا الشرط من تاريخ H-OPPFREE."""
    for a, b in OPP_SWAPS if opp_free(day) else ():
        text = text.replace(a, b)
    return text


def validate_buy(st, menu, buy, now, marks, pct=None, max_open=None, last_buy=None, opp_ok=False):
    """(None، كمية) إن صح الشراء، أو (سبب الرفض، 0)."""
    pct = MAX_POS_PCT if pct is None else pct
    max_open = MAX_OPEN if max_open is None else max_open
    qty = int(buy.get("qty") or 0)
    row = find_row(menu, buy.get("symbol"))
    if row is None:
        return "العقد ليس في القائمة", 0
    last_buy = last_buy or LAST_BUY
    if now.time() < OPEN_T:
        return "السوق لم يفتح بعد (العقود تُتداول من 09:30)", 0
    if now.time() > last_buy:
        return f"لا شراء بعد {last_buy:%H:%M}", 0
    if len(st["positions"]) >= max_open:
        return f"بلغ حد {max_open} مراكز", 0
    if not opp_ok and any(p["side"] != row["side"] and p.get("under", "SPY") == row.get("under", "SPY") for p in st["positions"]):
        return "مركز معاكس مفتوح (الشرط الشرعي)", 0
    ask = float(row["ask"] or 0)
    if ask <= 0:
        return "لا سعر طلب", 0
    cap = min(st["cash"], pct * equity(st, marks))
    qty = min(max(qty, 0), int(cap // (ask * 100)))
    if qty < 1:
        return "الميزانية لا تكفي عقداً واحداً", 0
    return None, qty


def open_position(st, row, qty, buy, now):
    cost = float(row["ask"]) * 100 * qty
    st["cash"] -= cost
    p = {"id": f"{now:%m%d-%H%M}-{row.get('under', 'SPY')}-{row['side']}-{row['strike']:g}", "symbol": row["symbol"],
         "under": row.get("under", "SPY"), "side": row["side"],
         "strike": float(row["strike"]), "expiry": row["expiry"], "qty": qty, "entry": float(row["ask"]),
         "time": now.isoformat(timespec="minutes"), "stop": float(buy.get("stop_price") or 0),
         "target": float(buy.get("target_price") or 0), "invalidation": buy.get("invalidation", "")}
    for k in ("spx_level", "spx_target"):          # H-B3
        if buy.get(k):
            p[k] = float(buy[k])
    st["positions"].append(p)
    return p


def close_position(st, p, bid, now, why):
    proceeds = max(float(bid), 0.0) * 100 * p["qty"]
    st["cash"] += proceeds
    pnl = proceeds - p["entry"] * 100 * p["qty"]
    st["positions"] = [x for x in st["positions"] if x["id"] != p["id"]]
    rec = dict(p, exit=float(bid), exit_time=now.isoformat(timespec="minutes"), why=why, pnl=round(pnl, 2))
    st["closed"].append(rec)
    return rec


def auto_exits(st, marks, now):
    """الوقف والهدف اللذان حددهما المتداول، وإغلاق عقد اليوم 15:50. يرجع قائمة الصفقات المغلقة."""
    out = []
    for p in list(st["positions"]):
        q = marks.get(p["symbol"])
        if not q:
            continue
        bid = float(q.get("bid") or 0)
        ask = float(q.get("ask") or 0)
        mid = (bid + ask) / 2 if ask >= bid > 0 else bid   # H-TRUETRADER: الوقف على المنتصف؛ عرض منهار وحده لا يُخرج
        if p["expiry"] <= now.date().isoformat() and now.time() >= CLOSE_TODAY_AT:
            out.append(close_position(st, p, bid, now, "إغلاق عقد اليوم 15:50"))
        elif p["stop"] > 0 and mid <= p["stop"]:
            out.append(close_position(st, p, bid, now, f"بلغ الوقف الذي حدده ({p['stop']:.2f})"))
        elif p["target"] > 0 and bid >= p["target"]:
            out.append(close_position(st, p, bid, now, f"بلغ الهدف الذي حدده ({p['target']:.2f})"))
    return out


# ====================== الرسائل والسجل ======================
def fmt_factors(fs, used_only=True):
    icon = {"صعود": "🟢", "هبوط": "🔴", "محايد": "⚪"}
    L = []
    for f in fs:
        if used_only and not f.get("used"):
            continue
        L.append(f"{icon.get(f.get('direction'), '⚪')} **{f.get('name', '')}** ({f.get('weight', '')}): {f.get('reading', '')}")
    return L


def spot_text(spot):
    """spot: رقم (SPY) أو {أداة: سعر}."""
    if isinstance(spot, dict):
        return " · ".join(f"{k} {v:,.2f}" + (" (تقديري من SPY)" if k == "SPX" and spot.get("_est") else "")
                          for k, v in spot.items() if v and not str(k).startswith("_"))
    return f"SPY {spot:,.2f}"


def fix_spot(spot, now):
    """H-BSELF: قبل الافتتاح لا سعر SPX من Tastytrade فتُعرض المستويات بمقياس SPY. يُقدَّر SPX = SPY × آخر نسبة حقيقية
    محفوظة من الجلسة (أو من إغلاق ياهو)، ويُعلَّم _est. أثناء الجلسة تُحفظ النسبة الحقيقية."""
    if not isinstance(spot, dict) or not spot.get("SPY"):
        return spot
    if spot.get("SPX"):
        if OPEN_T <= now.time() <= REPORT_AT and not spot.get("_est"):
            try:
                json.dump({"ratio": float(spot["SPX"]) / float(spot["SPY"]), "at": now.isoformat(timespec="minutes")},
                          open(RATIO_FILE, "w", encoding="utf-8"))
            except Exception:  # noqa: BLE001
                pass
        return spot
    r = last_ratio()
    if r:
        return dict(spot, SPX=round(float(spot["SPY"]) * r, 2), _est=True)
    return spot


_RATIO = {}


def last_ratio():
    """نسبة SPX/SPY: آخر نسبة حقيقية محفوظة، وإلا من إغلاق ياهو (مرة لكل تشغيل). None إن تعذرت أو شذّت."""
    if RATIO_FILE not in _RATIO:                        # مفتاح المسار: لا يتسرب بين المجلدات/الاختبارات
        try:
            r = float(json.load(open(RATIO_FILE, encoding="utf-8"))["ratio"])
        except Exception:  # noqa: BLE001
            try:
                import yfinance as yf
                d = yf.download(["^GSPC", "SPY"], period="5d", interval="1d", progress=False)["Close"].dropna()
                r = float(d["^GSPC"].iloc[-1] / d["SPY"].iloc[-1])
            except Exception:  # noqa: BLE001
                r = None
        _RATIO[RATIO_FILE] = r if r and 9.0 < r < 11.0 else None
    return _RATIO[RATIO_FILE]


def spot_num(spot):
    return float(spot.get("SPY") or 0) if isinstance(spot, dict) else float(spot)


def short(text, n=150):
    """النص كما هو إن كان قصيراً، وإلا أول جملة بحد أقصى n حرفاً."""
    t = str(text or "").strip()
    if len(t) <= n:
        return t
    for sep in (". ", "، و", "\n"):
        if sep in t[:n]:
            t = t[:t.index(sep)]
            break
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def expiry_word(exp, t):
    return "عقد اليوم" if str(exp) <= str(t)[:10] else "عقد الغد"


def buy_message(d, p, row, spot):
    b = d["buy"]
    return "\n".join([
        f"🤖 **المتداول الذكي (ورقي)** · شراء {'🟢' if p['side'] == 'CALL' else '🔴'}",
        f"**{p.get('under', 'SPY')} {p['strike']:g} {p['side']}** ({expiry_word(p['expiry'], p['time'])}) ×{p['qty']} "
        f"بسعر {p['entry']:.2f} = {p['entry'] * 100 * p['qty']:,.0f}$",
        f"💡 {short(b.get('short_reason') or d['market_read'])}",
        f"🛑 وقف {p['stop']:.2f} · 🎯 هدف {p['target']:.2f}"])


def sell_message(rec, reason):
    icon = "✅" if rec["pnl"] > 0 else "🛑"
    return (f"🤖 {icon} **باع {rec.get('under', 'SPY')} {rec['strike']:g} {rec['side']}** ×{rec['qty']}: "
            f"{rec['entry']:.2f} ← {rec['exit']:.2f} = **{rec['pnl']:+,.0f}$**\n{short(reason)}")


def journal(now, spot, d, executed, note):
    os.makedirs(os.path.dirname(JOURNAL), exist_ok=True)
    L = [f"## {now:%Y-%m-%d %H:%M} نيويورك | {spot_text(spot)} | القرار: {d['action']} | الثقة {d['confidence']:.0%}",
         f"- قراءة السوق: {d['market_read']}", "- العوامل:"]
    L += [f"  - {'✔' if f.get('used') else '·'} {f.get('name')} ({f.get('direction')}، {f.get('weight')}): {f.get('reading')}"
          for f in d["factors"]]
    if d["action"] == "شراء":
        b = d["buy"]
        L += [f"- العقد: {b.get('symbol')} ×{b.get('qty')} | وقف {b.get('stop_price')} · هدف {b.get('target_price')}",
              f"- لماذا: {b.get('why_contract', '')}", f"- كيف: {b.get('how_chosen', '')}"]
        L += [f"  - رفض {r.get('contract')}: {r.get('why_not')}" for r in b.get("rejected") or [] if isinstance(r, dict)]
        L.append(f"- تُلغى إن: {b.get('invalidation', '')}")
    elif d["action"] == "بيع":
        L.append(f"- بيع {', '.join(d['sell_ids'])}: {d['sell_reason']}")
    else:
        L.append(f"- سبب الانتظار: {d['wait_reason']}")
    L.append(f"- التنفيذ: {executed} {note}".rstrip())
    with open(JOURNAL, "a", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n\n")


def log_row(now, spot, d, row, qty, executed, note):
    b = d.get("buy") or {}
    r = {"time": now.isoformat(timespec="minutes"), "spot": round(spot_num(spot), 2), "action": d["action"],
         "side": row.get("side", "") if row else "", "expiry": row.get("expiry", "") if row else "",
         "strike": row.get("strike", "") if row else "", "qty": qty, "price": row.get("ask", "") if row else "",
         "confidence": d.get("confidence"), "market_read": d.get("market_read"), "factors": json.dumps(d.get("factors"), ensure_ascii=False),
         "why_contract": b.get("why_contract", ""), "how_chosen": b.get("how_chosen", ""),
         "rejected": json.dumps(b.get("rejected") or [], ensure_ascii=False), "stop": b.get("stop_price", ""),
         "target": b.get("target_price", ""), "invalidation": b.get("invalidation", ""), "wait_reason": d.get("wait_reason", ""),
         "executed": executed, "note": note}
    new = not os.path.exists(LOG)
    with open(LOG, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLS)
        if new:
            w.writeheader()
        w.writerow(r)


def day_report(st, now, bot_recs):
    day = now.date().isoformat()
    cl = sorted((c for c in st["closed"] if c["exit_time"][:10] == day), key=lambda c: c["time"])
    wins = sum(c["pnl"] > 0 for c in cl)
    L = [f"🤖 **المتداول الذكي · نهاية الجلسة** {day} (ورقي)", "",
         f"**صافي اليوم: {sum(c['pnl'] for c in cl):+,.0f}$** | {len(cl)} صفقات: {wins} رابحة · {len(cl) - wins} خاسرة",
         f"المحفظة {st['cash']:,.0f}$ نقداً | {st.get('decisions_today', 0)} قراراً | مفتوح: {len(st['positions'])}"]
    if cl:
        L += ["", "**الصفقات (نيويورك):**"]
    for c in cl:
        mins = int((datetime.fromisoformat(c["exit_time"]) - datetime.fromisoformat(c["time"])).total_seconds() // 60)
        L.append(f"{'✅' if c['pnl'] > 0 else '🛑'} {c['time'][11:16]} {c.get('under', 'SPY')} {c['strike']:g} {c['side']} ×{c['qty']}: "
                 f"{c['entry']:.2f} ← {c['exit']:.2f} = **{c['pnl']:+,.0f}$** ({mins}د)"
                 + (f" ثم بلغ {c['after_hi']:.2f}" if c.get("after_hi") else ""))
    for p in st["positions"]:
        L.append(f"↪️ مفتوح: {p.get('under', 'SPY')} {p['strike']:g} {p['side']} ({p['expiry']}) ×{p['qty']} بسعر {p['entry']:.2f}")
    if bot_recs:
        L += ["", f"🆚 توصيات البوت اليوم: {len(bot_recs)}"]
    L += ["", "⚠️ محفظة ورقية للدراسة. تفكيره الكامل في السجل research/ai_trader_journal.md"]
    return "\n".join(L)


# ====================== المدخلات (شبكة) ======================
def tasty_menu(now):
    """عقود SPY وSPXW لأقرب انتهاءين ضمن ±BAND من سعر كل أداة:
    ({أداة: سعر}، [{symbol, under, side, strike, expiry, bid, ask, delta, iv, volume, oi}])."""
    import live_quotes as lq
    spots, menu = {}, []
    try:
        tok = lq._tasty_token()
    except Exception as e:  # noqa: BLE001  H-FEEDBACKUP: Tastytrade معطّل كلياً (23/12) → Alpaca
        print(f"Tastytrade: تعذر الدخول ({type(e).__name__}) — قائمة العقود من Alpaca")
        return alpaca_menu(now)
    failed = set()
    for under, chain, root in UNDERS:
        try:
            S, _ = lq.spot(under)
            if not S:
                continue
            ch = (lq._tasty_req(f"/option-chains/{chain}/nested", token=tok).get("data") or {}).get("items") or []
            ch = [r for r in ch if r.get("root-symbol", root) == root]
            exps = sorted({e["expiration-date"] for r in ch for e in r.get("expirations") or []
                           if e["expiration-date"] >= now.date().isoformat()})[:2]
            meta = {}
            for r in ch:
                for e in r.get("expirations") or []:
                    if e["expiration-date"] in exps:
                        for k in e.get("strikes") or []:
                            K = float(k["strike-price"])
                            if abs(K / S - 1) <= BAND:
                                meta[k["call"]] = ("CALL", K, e["expiration-date"], under)
                                meta[k["put"]] = ("PUT", K, e["expiration-date"], under)
            spots[under] = S
            menu += quotes(list(meta), meta)
        except Exception as e:  # noqa: BLE001
            print(f"قائمة {under}: تعذرت ({type(e).__name__}) — من Alpaca")
            failed.add(under)
    if failed:
        s2, m2 = alpaca_menu(now, failed, spots)
        spots = {**s2, **spots}
        menu += m2
    return spots, menu


def spx_spot():
    """سعر SPX: Tastytrade، وإلا SPY × آخر نسبة حقيقية محفوظة (H-FEEDBACKUP). None إن تعذر الاثنان."""
    import live_quotes as lq
    x = lq.spot("SPX")[0]
    if x:
        return x
    r, y = last_ratio(), lq.spot("SPY")[0]
    return round(y * r, 2) if r and y else None


def _alp_row(sym, snap, meta=None):
    """لقطة Alpaca → صف بشكل صفوف Tastytrade (الرمز بصيغة Tastytrade المبطّنة). None بلا عرض وطلب."""
    import live_quotes as lq
    q, g = snap.get("latestQuote") or {}, snap.get("greeks") or {}
    bid, ask = float(q.get("bp") or 0), float(q.get("ap") or 0)
    if bid <= 0 or ask <= 0:
        return None
    s = lq._tasty_occ(sym) or sym
    row = {"symbol": s, "bid": round(bid, 4), "ask": round(ask, 4), "delta": round(float(g.get("delta") or 0), 4),
           "iv": round(float(snap.get("impliedVolatility") or 0), 4), "volume": float((snap.get("dailyBar") or {}).get("v") or 0),
           "oi": 0.0, "src": "alpaca"}
    if meta and s in meta:
        m = meta[s]
        row.update(side=m[0], strike=m[1], expiry=m[2], under=m[3] if len(m) > 3 else "SPY")
    else:
        und, side, strike, exp = parse_occ(s)
        row.update(side=side, strike=strike, expiry=exp, under="SPX" if und.startswith("SPX") else und)
    return row


def alpaca_quotes(syms, meta=None):
    """H-FEEDBACKUP: أسعار عقود (رموز Tastytrade) من Alpaca feed=indicative. لا يرفع استثناء."""
    import live_quotes as lq
    back = {s.replace(" ", ""): s for s in syms}
    out = []
    try:
        keys = list(back)
        for i in range(0, len(keys), 100):
            q = urllib.parse.urlencode({"symbols": ",".join(keys[i:i + 100]), "feed": lq.FEED})
            for k, snap in (lq._get(f"{lq.DATA}/v1beta1/options/snapshots?{q}").get("snapshots") or {}).items():
                r = _alp_row(k, snap, meta)
                if r:
                    out.append(r)
    except Exception as e:  # noqa: BLE001
        print(f"أسعار Alpaca: تعذرت ({type(e).__name__})")
    return out


def alpaca_menu(now, need=None, spots=None):
    """H-FEEDBACKUP (28/12/2026): بديل tasty_menu من Alpaca حين يتعطل Tastytrade (23/12 توقف A وB يوماً كاملاً).
    نفس الشكل: أقرب انتهاءين ضمن ±BAND. SPX بلا Tastytrade = SPY × النسبة المحفوظة (أثناء الجلسة فقط).
    العقود المفتوحة (oi) غير متاحة من Alpaca فتُترك 0. لا يرفع استثناء."""
    import live_quotes as lq
    spots, menu = dict(spots or {}), []
    for under, _chain, root in UNDERS:
        if need is not None and under not in need:
            continue
        try:
            S, est = spots.get(under), False
            if not S and under == "SPX":
                S = lq.spot("SPX")[0]
                if not S and now.time() >= OPEN_T:
                    S, est = spx_spot(), True
            elif not S:
                S = lq.spot(under)[0]
            if not S:
                continue
            snaps, tok = {}, None
            for _ in range(10):
                q = {"feed": lq.FEED, "limit": 1000, "expiration_date_gte": now.date().isoformat(),
                     "expiration_date_lte": (now.date() + timedelta(days=7)).isoformat(),
                     "strike_price_gte": f"{S * (1 - BAND):.0f}", "strike_price_lte": f"{S * (1 + BAND):.0f}"}
                if tok:
                    q["page_token"] = tok
                d = lq._get(f"{lq.DATA}/v1beta1/options/snapshots/{root}?{urllib.parse.urlencode(q)}")
                snaps.update(d.get("snapshots") or {})
                tok = d.get("next_page_token")
                if not tok:
                    break
            rows = [r for r in (_alp_row(k, v) for k, v in snaps.items() if k.startswith(root) and k[len(root)].isdigit()) if r]
            exps = sorted({r["expiry"] for r in rows})[:2]
            rows = [dict(r, under=under) for r in rows if r["expiry"] in exps and abs(r["strike"] / S - 1) <= BAND]
            spots[under] = S
            if est:
                spots["_est"] = True
            menu += rows
            print(f"قائمة {under} من Alpaca: {len(rows)} عقداً")
        except Exception as e:  # noqa: BLE001
            print(f"قائمة {under} (Alpaca): تعذرت ({type(e).__name__})")
    return spots, menu


def quotes(syms, meta=None):
    import live_quotes as lq
    out = []
    try:
        _tasty_quotes(lq, syms, meta, out)
    except Exception as e:  # noqa: BLE001  H-FEEDBACKUP: الناقص من Alpaca
        print(f"أسعار Tastytrade: تعذرت ({type(e).__name__}) — Alpaca للباقي")
    got = {r["symbol"] for r in out}
    rest = [x for x in syms if x not in got]
    if rest and os.getenv("ALPACA_KEY"):
        out += alpaca_quotes(rest, meta)
    return out


def _tasty_quotes(lq, syms, meta, out):
    tok = lq._tasty_token()
    for i in range(0, len(syms), 50):
        q = urllib.parse.urlencode([("equity-option", s) for s in syms[i:i + 50]])
        for it in (lq._tasty_req(f"/market-data/by-type?{q}", token=tok).get("data") or {}).get("items") or []:
            s = it.get("symbol")
            f = lambda k: round(float(it.get(k) or 0), 4)
            row = {"symbol": s, "bid": f("bid"), "ask": f("ask"), "delta": f("delta"), "iv": f("volatility"),
                   "volume": f("volume"), "oi": f("open-interest")}
            if meta and s in meta:
                row.update(side=meta[s][0], strike=meta[s][1], expiry=meta[s][2], under=meta[s][3] if len(meta[s]) > 3 else "SPY")
            out.append(row)


def gather(now, max_ask=None):
    """نص المدخلات كاملاً لـClaude + قائمة العقود + السعر."""
    import options_bot as ob
    parts = []
    try:
        a = ob.analyze(False)
        c = a["c"]
        keep = {k: c.get(k) for k in ("S", "sma20", "sma50", "ema9", "ema21", "r30", "gap", "above_vwap", "vwap", "prev_close",
                                        "orb", "pd_hl", "max_pain", "pc", "es", "vix_day", "age")}
        keep["map"] = {k: v for k, v in (c.get("map") or {}).items() if k in ("gex", "call_wall", "put_wall", "flip", "walls")}
        keep["leaders"] = {k: v for k, v in (c.get("leaders") or {}).items() if k in ("day", "m30", "up", "n")}
        parts.append("## تحليل البوت (SPX)\n" + json.dumps(keep, ensure_ascii=False, default=str))
        parts.append("## نقاط الاتجاه (العامل، صعود، هبوط، القراءة)\n" + "\n".join(f"- {r[0]}: +{r[1]:g}/-{r[2]:g} {r[3]}" for r in a["rows"]))
        parts.append(f"## خلاصة البوت\nصعود {a['bull']:.1f} مقابل هبوط {a['bear']:.1f}؛ الميل {a['side']}؛ القوة {a['strength']}; "
                     f"أسباب عدم التوصية: {'; '.join(a.get('reasons') or []) or 'لا'}؛ أحداث اليوم: {a.get('events')}")
        try:
            plan = ob.build_plan(c, a["bull"], a["bear"])
            parts.append("## خطة المستويات\n" + json.dumps({k: plan.get(k) for k in ("levels", "scenarios", "has_orb")},
                                                         ensure_ascii=False, default=str)[:3000])
        except Exception as e:  # noqa: BLE001
            parts.append(f"## خطة المستويات: تعذرت ({type(e).__name__})")
    except Exception as e:  # noqa: BLE001
        parts.append(f"## تحليل البوت: تعذر ({type(e).__name__}: {e})")
    try:
        fl = pd.read_csv(os.path.join(ROOT, "spx_flow_log.csv"), dtype={"time": str})
        fl = fl[fl["date"] == now.date().isoformat()].tail(6)
        parts.append("## مراقب السيولة SPX (آخر 6 لقطات: الغاما، الجدران، نقطة الانقلاب، علاوة الكول/البوت، صافي الدلتا)\n"
                     + fl[["time", "spot", "net_gex_m", "flip", "call_wall", "put_wall", "call_prem", "put_prem", "net_delta"]].to_csv(index=False))
    except Exception as e:  # noqa: BLE001
        parts.append(f"## مراقب السيولة: لا بيانات ({type(e).__name__})")
    try:                                      # GEXMAP v1 (14/12/2026): خريطة الجاما، معلومة موسومة «غير مختبرة»
        import gamma_map as gm
        d = gm.read_latest(now.date().isoformat())
        if d and d.get("line"):
            parts.append("## " + d["line"])
    except Exception as e:  # noqa: BLE001
        parts.append(f"## خريطة الجاما: تعذرت ({type(e).__name__})")
    try:                                      # 15/12/2026: سطر الآجلة الحي (B كتب «ES +1.5%» من أمس واليوم +0.5%)
        import news_watch as nw
        fl = nw.fut_live("ES")
        if fl:
            parts.append(f"## العقود الآجلة ES الآن (لحظي من Tastytrade، {now:%H:%M}): {fl[0] * 100:+.2f}% منذ تسوية الجلسة السابقة"
                         " — استعمل هذا الرقم لا أرقام الأيام السابقة")
    except Exception as e:  # noqa: BLE001
        parts.append(f"## العقود الآجلة: تعذرت ({type(e).__name__})")
    try:                                      # H-3ZGAMMA (15/12/2026): مستويات خارجية صباحية، معلومة لا أمر
        import ext_levels as xl
        parts += ["## " + ln for ln in xl.lines(now.date().isoformat())]
    except Exception as e:  # noqa: BLE001
        parts.append(f"## المستويات الخارجية: تعذرت ({type(e).__name__})")
    try:
        import news_watch as nw
        parts.append("## أخبار الليل والصباح\n" + "\n".join(nw.night_context(now.date().isoformat(), None, "CALL", limit=4)))
        import heavyweights as hv
        hb = hv.block_text(hv.current(now))
        if hb:
            parts.append(hb)
    except Exception as e:  # noqa: BLE001
        parts.append(f"## الأخبار: لا ({type(e).__name__})")
    recs = []
    try:
        z = pd.read_csv(os.path.join(ROOT, "zero_dte_log.csv"), dtype=str)
        z = z[z["date"] == now.date().isoformat()]
        recs = [f"{r.time} {r.symbol} {r.side} {r.strike} ({r.expiry}) بـ{r.price}" for r in z.itertuples()]
        parts.append("## توصيات البوت اليوم\n" + ("\n".join(recs) or "لا توصيات بعد"))
    except Exception:  # noqa: BLE001
        pass
    S, menu = tasty_menu(now)
    S = fix_spot(S, now)
    if any(m.get("src") == "alpaca" for m in menu):
        parts.append("## تنبيه المصدر: Tastytrade متعطل، فالعقود من Alpaca (احتياطي). عمود oi = 0 لأنه غير متاح، وسعر SPX "
                     "قد يكون تقديرياً من SPY")
    menu = [m for m in menu if float(m.get("ask") or 0) > 0 and (max_ask is None or float(m["ask"]) <= max_ask)]
    parts.append(f"## الأسعار الآن: {spot_text(S)} (عقد SPX ≈ 10 أضعاف SPY)\n"
                 "## قائمة العقود (symbol, under, side, strike, expiry, bid, ask, delta, iv, volume, oi)\n"
                 + "\n".join(f"{m['symbol']}|{m.get('under', 'SPY')}|{m['side']}|{m['strike']:g}|{m['expiry']}|{m['bid']}|{m['ask']}|"
                             f"{m['delta']}|{m['iv']}|{m['volume']:.0f}|{m['oi']:.0f}"
                             for m in sorted(menu, key=lambda m: (m.get("under", ""), m["expiry"], m["side"], m["strike"]))))
    return "\n\n".join(parts), menu, S, recs


def portfolio_text(st, marks, now):
    L = [f"## المحفظة الورقية الآن {now:%H:%M} نيويورك: النقد {st['cash']:,.2f}$ | القيمة {equity(st, marks):,.2f}$"]
    for p in st["positions"]:
        b = marks.get(p["symbol"], {}).get("bid", p["entry"])
        L.append(f"- [{p['id']}] {p.get('under', 'SPY')} {p['side']} {p['strike']:g} ({p['expiry']}) ×{p['qty']} دخول {p['entry']:.2f} الآن {b:.2f} "
                 f"({(b / p['entry'] - 1) * 100:+.0f}%) | وقفك {p['stop']} هدفك {p['target']} | تُلغى إن: {p['invalidation']}")
    day = now.date().isoformat()
    for c in st["closed"]:
        if c["exit_time"][:10] == day:
            L.append(f"- مغلقة اليوم: {c['side']} {c['strike']:g} = {c['pnl']:+.0f}$ ({c['why']})")
    if len(L) == 1:
        L.append("- لا مراكز.")
    return "\n".join(L)


def daily_cap():
    """B (سجل ai_trader_b_*) سقفه 3$، وA سقفه 1$."""
    return B_DAILY_USD if "ai_trader_b_" in os.path.basename(USAGE) else DAILY_USD


def spent_today(now):
    try:
        df = pd.read_csv(USAGE, dtype=str)
        return float(pd.to_numeric(df.loc[df["time"].str[:10] == now.date().isoformat(), "usd"], errors="coerce").sum())
    except Exception:  # noqa: BLE001
        return 0.0


def ask_claude(prompt, now, schema=None, system=None, model=None, kind="decide"):
    schema, system, model = schema or SCHEMA, system or RULES, model or MODEL
    sys.path.insert(0, ROOT)
    import analyst as an
    spent = spent_today(now)
    if spent >= daily_cap():
        print("بلغ السقف اليومي للتكلفة.")
        return None
    key = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        print("لا ANTHROPIC_API_KEY.")
        return None
    import anthropic
    client = anthropic.Anthropic(api_key=key, timeout=180.0)
    try:
        r = client.messages.create(model=model, max_tokens=8000, system=system, messages=[{"role": "user", "content": prompt}],
                                   output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}})
    except Exception as e:  # noqa: BLE001
        print("فشل الطلب:", type(e).__name__, e)
        an.api_failed(e, kind)
        return None
    u = {"input": getattr(r.usage, "input_tokens", 0) or 0, "output": getattr(r.usage, "output_tokens", 0) or 0}
    new = not os.path.exists(USAGE)
    with open(USAGE, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=an.USAGE_COLS)
        if new:
            w.writeheader()
        w.writerow({"time": now.isoformat(timespec="seconds"), "kind": kind, "model": model, **u,
                    "usd": round(an.cost(u, model), 5), "status": r.stop_reason})
    if r.stop_reason != "end_turn":
        print("توقف غير مكتمل:", r.stop_reason)
        return None
    try:
        return json.loads(next(b.text for b in r.content if getattr(b, "type", "") == "text"))
    except Exception as e:  # noqa: BLE001
        print("رد غير مفهوم:", type(e).__name__)
        return None


def agent_usd(u, model):
    """التكلفة مع التخزين المؤقت: كتابة ×1.25 وقراءة ×0.1 من سعر الإدخال."""
    import analyst as an
    pin, pout = an.PRICES.get(model, an.PRICES["claude-opus-5-5"])
    return (u["input"] * pin + u["cache_write"] * pin * 1.25 + u["cache_read"] * pin * 0.1 + u["output"] * pout) / 1e6


def b_pace_ok(spent, now):
    """H-BTOOLS: لا يسبق الإنفاق وقت الجلسة: السقف × نسبة ما مضى من 09:45–15:45 + 0.5$، ويبقى احتياط المراجعة."""
    if spent >= B_DAILY_USD - B_RESERVE:
        return False
    t0 = datetime.combine(now.date(), DECIDE_FROM, now.tzinfo)
    frac = min(max((now - t0).total_seconds() / (6 * 3600), 0.0), 1.0)
    return spent <= (B_DAILY_USD - B_RESERVE) * frac + 0.5


def _agent_log(now, kind, r, model):
    import analyst as an
    us = r.usage
    u = {"input": getattr(us, "input_tokens", 0) or 0, "output": getattr(us, "output_tokens", 0) or 0,
         "cache_write": getattr(us, "cache_creation_input_tokens", 0) or 0, "cache_read": getattr(us, "cache_read_input_tokens", 0) or 0}
    usd = agent_usd(u, model)
    new = not os.path.exists(USAGE)
    with open(USAGE, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=an.USAGE_COLS)
        if new:
            w.writeheader()
        w.writerow({"time": now.isoformat(timespec="seconds"), "kind": kind, "model": model,
                    "input": u["input"] + u["cache_write"] + u["cache_read"], "output": u["output"],
                    "usd": round(usd, 5), "status": r.stop_reason})
    return usd


def _agent_decision(d):
    d = dict(d)
    for k, v in list(d.items()):     # أداة decide غير صارمة: قد يصل الحقل المركّب نصَّ JSON بدل كائن
        if isinstance(v, str) and v.strip()[:1] in ("{", "["):
            try:
                d[k] = json.loads(v, strict=False)
            except ValueError:
                print(f"B: حقل {k} نص غير مفهوم: {v[:300]}")
    for k, v in (("lessons_used", []), ("playbook_used", ""), ("sell_ids", []), ("sell_reason", ""), ("wait_reason", ""),
                 ("factors", []), ("confidence", 0), ("market_read", ""), ("plan", []), ("requests", []), ("wake", {}), ("watch", [])):
        d.setdefault(k, v)
    if not isinstance(d.get("buy"), dict):
        d["buy"] = {"symbol": "", "qty": 0}
    if d.get("action") not in ("شراء", "بيع", "انتظار"):
        d["action"] = "انتظار"
    return d


def buy_missing(d):
    """حقول الشراء الناقصة في قرار «شراء» (قائمة فارغة = مكتمل أو ليس شراءً)."""
    if d.get("action") != "شراء":
        return []
    b = d["buy"]
    return [k for k in ("symbol", "qty") if not b.get(k)] + [k for k in ("stop_price", "target_price") if b.get(k) is None]


def ask_agent(prompt, now, system, ctx, schema=None, client=None, tools_on=True):
    """H-BTOOLS: حلقة أدوات تنتهي بأداة decide (مخططها مخطط قرار B). يرجع (القرار أو None، [سجل الأدوات]).
    النموذج يختار أدواته بنفسه (Sonnet 5.5 لا يقبل إلزام الأداة)؛ إن لم يستدعِ decide حتى آخر جولة
    يُطلب القرار مرة أخيرة بمخرج منظم ومعه ما جمعه بأدواته نصاً."""
    import analyst as an
    import b_tools as bt
    lab = schema is LAB_SCHEMA       # المختبر بعد الإغلاق يستعمل الاحتياط المحجوز له، لا وتيرة الجلسة
    schema, trail, notes = schema or SCHEMA_B, [], []
    spent = spent_today(now)
    if spent >= B_DAILY_USD - (0.05 if lab else B_RESERVE):       # H-BSELF: الميزانية وحدها، بلا وتيرة
        print(f"B: صرف {spent:.2f}$ وبلغ ميزانية اليوم؛ تخطي.")
        return None, trail
    if client is None:
        key = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
        if not key:
            print("لا ANTHROPIC_API_KEY.")
            return None, trail
        import anthropic
        client = anthropic.Anthropic(api_key=key, timeout=180.0)
    tools = (bt.TOOLS if tools_on else []) + [{"name": "decide", "description": "قرارك النهائي في هذه الدورة (شراء/بيع/انتظار) بكل تفاصيله. استدعها دائماً لإنهاء الدورة.",
                         "input_schema": schema, "cache_control": {"type": "ephemeral"}}]
    msgs = [{"role": "user", "content": [{"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}}]}]
    sysb = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    for turn in range(B_TOOL_TURNS):
        try:
            r = client.messages.create(model=B_MODEL, max_tokens=8000, system=sysb, tools=tools, messages=msgs,
                                       output_config={"effort": "medium"})
        except Exception as e:  # noqa: BLE001
            print("فشل الطلب:", type(e).__name__, e)
            an.api_failed(e, "agent")
            return None, trail
        spent += _agent_log(now, f"agent{turn}", r, B_MODEL)
        calls = [b for b in r.content if getattr(b, "type", "") == "tool_use"]
        dec = next((b for b in calls if b.name == "decide"), None)
        if dec is not None:          # H-BSELF: لا إلزام بقراءة أداة قبل القرار
            d = _agent_decision(dec.input)
            miss = buy_missing(d)
            if not miss:
                return d, trail
            print("B: شراء ناقص:", miss, json.dumps(dec.input, ensure_ascii=False)[:1500])
            trail.append("شراء-ناقص")
            msgs += [{"role": "assistant", "content": r.content}, {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                 "content": f"لم يُنفَّذ: قرارك شراء لكن buy ينقصه {', '.join(miss)}. أعد استدعاء decide كاملاً، وbuy كائن فيه كل حقوله."
                 if b is dec else "لم تُشغَّل: أُرسلت مع القرار."} for b in calls]}]
            notes.append(f"### قرارك السابق (شراء ناقص: {', '.join(miss)})\n{json.dumps(dec.input, ensure_ascii=False)[:2500]}")
            if spent >= B_DAILY_USD - B_RESERVE / 2:
                break
            continue
        last = turn == B_TOOL_TURNS - 2 or spent >= B_DAILY_USD - B_RESERVE / 2
        nudge = "هذه جولتك الأخيرة: استدعِ decide الآن بقرارك الكامل." if last else ""
        if not calls:
            msgs += [{"role": "assistant", "content": r.content}, {"role": "user", "content": nudge or "استدعِ decide بقرارك."}]
            continue
        res = []
        for b in calls:
            out = bt.run(b.name, b.input, ctx)
            trail.append(f"{b.name}({','.join(f'{v}' for v in (b.input or {}).values() if not isinstance(v, (list, dict)))[:40]})"
                         + (f"→{out[1:out.index(']')]}" if b.name == "backtest" and out.startswith("[") else ""))
            notes.append(f"### {b.name} {json.dumps(b.input, ensure_ascii=False)[:200]}\n{out[:2500]}")
            res.append({"type": "tool_result", "tool_use_id": b.id, "content": out[:6000]})
        if nudge:
            res.append({"type": "text", "text": nudge})
        msgs += [{"role": "assistant", "content": r.content}, {"role": "user", "content": res}]
        if spent >= B_DAILY_USD - B_RESERVE / 2:
            break
    # احتياط: قرار بمخرج منظم من المدخلات وما جمعه بأدواته
    core = schema if lab else dict(schema, required=[k for k in schema["required"] if k not in B_BIG],
                                   properties={k: v for k, v in schema["properties"].items() if k not in B_BIG})
    try:
        r = client.messages.create(model=B_MODEL, max_tokens=8000, system=system,
                                   messages=[{"role": "user", "content": prompt + "\n\n## ما جمعته بأدواتك في هذه الدورة\n"
                                              + ("\n\n".join(notes) or "لا شيء") + "\n\nقرّر الآن."}],
                                   output_config={"effort": "medium", "format": {"type": "json_schema", "schema": core}})
        _agent_log(now, "agent_final", r, B_MODEL)
        if r.stop_reason != "end_turn":
            return None, trail
        return _agent_decision(json.loads(next(b.text for b in r.content if getattr(b, "type", "") == "text"))), trail + ["قرار-احتياطي"]
    except Exception as e:  # noqa: BLE001
        print("فشل القرار الاحتياطي:", type(e).__name__, e)
        return None, trail


LAB_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["tested", "summary", "report"],
              "properties": {"tested": {"type": "array", "items": {"type": "string"}}, "summary": {"type": "string"},
                             "report": {"type": "string"}}}
LAB_RULES = """أنت المتداول B بعد إغلاق الجلسة، في مختبرك. لا تداول الآن. مهمتك أن تتعلّم بالدليل لا بالانطباع:
1) من جلسة اليوم (صفقاتك وانتظارك ودروسك والفرص الفائتة) استخرج حتى 3 أفكار دخول قابلة للقياس.
2) اختبر كل فكرة بأداة backtest (اكتب شروطها بالخصائص المتاحة) وقارنها بالدخول الساذج.
3) سجّل في دفترك بأداة playbook (write) ما صمد فقط: عينة ≥ 30 صفقة وتفوّق واضح على الساذج في أغلب السنوات. وأوقف (retire) ما فشل حياً.
4) أنهِ باستدعاء decide: في tested اكتب كل فكرة ونتيجتها في سطر، وفي summary خلاصتك بجملتين. كل النصوص بالعربية.
5) H-BSELF: في report اكتب تقريرك للإدارة بصراحة وباختصار: هل حضّرت لليوم ولماذا، هل عرفت اتجاه السوق، لماذا دخلت أو لم تدخل،
   لماذا قرأت السوق هكذا، وما الاستراتيجية التي بنيتها أو تنوي بناءها (تذبذب، سريعة، اتجاه)، وما تحتاجه من الإدارة."""


def run_lab(st, now, mem, ctx, client=None):
    """H-BTOOLS: مختبر ما بعد الإغلاق: B يختبر أفكار يومه ويبني دفتره. يرجع نص التقرير أو ""."""
    import b_tools as bt
    day = now.date().isoformat()
    closed = [f"{c['side']} {c['strike']:g} دخول {c['time'][11:16]} خروج {c['exit_time'][11:16]} = {c['pnl']:+.0f}$ ({c['why']})"
              for c in st["closed"] if c["exit_time"][:10] == day]
    pl = day_plan_of(st, day)
    plan_hist = "\n".join(f"- {t}: {x}" for t, x in st.get("b_journal_day", {}).get("items", [])) if st.get("b_journal_day", {}).get("day") == day else ""
    prompt = (f"## جلسة {day}\nصفقاتك اليوم:\n" + ("\n".join(closed) or "لا صفقات") + "\n\n"
              + dp.plan_text(pl, note=False) + "\n\n" + ((st.get("plan_score") or {}).get("text", "") if (st.get("plan_score") or {}).get("day") == day else "")
              + ("\n\n## استيقاظاتك اليوم\n" + plan_hist if plan_hist else "") + "\n\n" + memory_text(mem)
              + "\n\n" + bt.playbook_brief(st["closed"], ctx.get("pb_path")) + "\n\nابدأ مختبرك.")
    d, trail = ask_agent(prompt, now, LAB_RULES, ctx, schema=LAB_SCHEMA, client=client)
    if not d:
        return ""
    L = ["", "🧪 **مختبر B بعد الإغلاق**"] + [f"• {x}" for x in d.get("tested") or []]
    if d.get("summary"):
        L.append(d["summary"])
    if d.get("report"):
        L += ["", "🗣️ **تقرير B للإدارة**", d["report"]]
    wrote = [t for t in trail if t.startswith("playbook(write")]
    if wrote:
        L.append(f"سجّل في دفتره {len(wrote)} استراتيجية.")
    return "\n".join(L)


def b_menu_text(text, menu):
    """H-BTOOLS: قائمة العقود تُحذف من مدخلات B (يطلبها بـcontracts)، والعقود ≤ 5$ فقط."""
    head = text.split("## قائمة العقود")[0].rstrip()
    keep = [m for m in menu if 0 < float(m.get("ask") or 0) <= B_MAX_ASK]
    return head + f"\n## العقود: {len(keep)} عقداً بسعر طلب ≤ {B_MAX_ASK:g}$ متاحة لك؛ اطلبها بأداة contracts.", keep


# ====================== التشغيل ======================
def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return new_state()


def send(text, no_send):
    print(text)
    if not no_send:
        import analyst as an
        an.send(text, "ai_trader")


def execute(st, d, menu, marks, now, spot, no_send, pct=None, max_open=None, last_buy=None, opp_ok=False):
    """ينفّذ قرار Claude ضمن القيود. يرجع (الصف، الكمية، منفَّذ؟، ملاحظة)."""
    row, qty, note = None, 0, ""
    if d["action"] == "بيع":
        done = []
        for sid in d.get("sell_ids") or []:
            p = next((x for x in st["positions"] if x["id"] == sid), None)
            if p and p["symbol"] in marks:
                rec = close_position(st, p, marks[p["symbol"]].get("bid", 0), now, d.get("sell_reason", ""))
                send(sell_message(rec, d.get("sell_reason", "")), no_send)
                done.append(sid)
        return None, 0, bool(done), ("باع " + ", ".join(done)) if done else "لا مركز مطابق للبيع"
    if d["action"] == "شراء":
        row = find_row(menu, d["buy"].get("symbol"))
        why, qty = validate_buy(st, menu, d["buy"], now, marks, pct, max_open, last_buy, opp_ok)
        if why:
            send(f"🤖 المتداول الذكي أراد الشراء ({d['buy'].get('symbol')}) لكن الكود رفض: {why}", no_send)
            return row, 0, False, f"رُفض: {why}"
        p = open_position(st, row, qty, d["buy"], now)
        send(buy_message(d, p, row, spot), no_send)
        return row, qty, True, f"اشترى {p['id']}"
    return None, 0, False, note


def after_stats(cl):
    """ماذا فعل كل عقد بعد خروجنا: {id: {hi, lo, last}}. يفشل بصمت إن تعذرت الشموع."""
    out = {}
    try:
        import rule_c_shadow as rc
        for c in cl:
            occ = c["symbol"].replace(" ", "")
            t = datetime.fromisoformat(c["exit_time"])
            b = rc.option_bars([occ], t.date()).get(occ)
            b = b[b.index > t] if b is not None else None
            if b is not None and len(b):
                out[c["id"]] = {"hi": float(b["h"].max()), "lo": float(b["l"].min()), "last": float(b["c"].iloc[-1])}
    except Exception as e:  # noqa: BLE001
        print("شموع ما بعد الخروج:", type(e).__name__, e)
    return out


def record_after(st, day):
    """يحفظ في كل صفقة مغلقة اليوم أعلى وأدنى وآخر سعر بعد الخروج. قياس فقط."""
    cl = [c for c in st["closed"] if c["exit_time"][:10] == day and "after_hi" not in c]
    stats = after_stats(cl) if cl else {}
    for c in cl:
        x = stats.get(c["id"])
        if x:
            c.update(after_hi=x["hi"], after_lo=x["lo"], after_last=x["last"])


def after_exit(cl):
    return {c["id"]: f"بعد الخروج: أعلى {c['after_hi']:.2f} وأدنى {c['after_lo']:.2f} وآخر سعر {c['after_last']:.2f}" for c in cl if "after_hi" in c}


def wait_cost_text(missed):
    if not missed:
        return "## تكلفة الانتظار: لا انتظار بسبب درس اليوم"
    return "## تكلفة الانتظار (أقصى حركة SPY خلال ساعة بعد انتظار بسبب الدرس)\n" + "\n".join(
        f"- {i}: {mv:.2f}%{' ← فرصة فائتة' if mv >= MISS_PCT else ''}" for i, mv in sorted(missed.items()))


def day_swings(bars, pct=0.3):
    """H-TRUETRADER: حركات اليوم ≥ pct% بين قمة وقاع متتاليين (زيغزاغ على أعلى/أدنى شموع 5د).
    يرجع [(وقت البداية، وقت النهاية، من، إلى، النسبة)]."""
    if bars is None or len(bars) < 2:
        return []
    H, L, T = bars["High"].astype(float).values, bars["Low"].astype(float).values, list(bars.index)
    out, piv_t, piv, trend = [], T[0], (H[0] + L[0]) / 2, 0
    ext_t, ext = T[0], piv
    for t, h, lo in zip(T, H, L):
        if trend >= 0 and h > ext:
            ext, ext_t = h, t
        if trend <= 0 and lo < ext:
            ext, ext_t = lo, t
        if trend == 0:
            if h >= piv * (1 + pct / 100):
                trend, ext, ext_t = 1, h, t
            elif lo <= piv * (1 - pct / 100):
                trend, ext, ext_t = -1, lo, t
            continue
        if trend == 1 and lo <= ext * (1 - pct / 100):
            out.append((piv_t, ext_t, piv, ext, (ext / piv - 1) * 100))
            piv, piv_t, trend, ext, ext_t = ext, ext_t, -1, lo, t
        elif trend == -1 and h >= ext * (1 + pct / 100):
            out.append((piv_t, ext_t, piv, ext, (ext / piv - 1) * 100))
            piv, piv_t, trend, ext, ext_t = ext, ext_t, 1, h, t
    if trend and abs(ext / piv - 1) * 100 >= pct:
        out.append((piv_t, ext_t, piv, ext, (ext / piv - 1) * 100))
    return [s for s in out if abs(s[4]) >= pct]


def opps_text(swings, closed, day):
    """فرص اليوم وهل كان المتداول فيها بجهتها."""
    if not swings:
        return "## فرص اليوم: لا حركة ≥ 0.3%"
    L = ["## فرص اليوم (حركات SPY ≥ 0.3% ≈ 22 نقطة SPX؛ ×10 تقريباً لمستوى SPX)"]
    for t0, t1, a, b, p in swings:
        side = "CALL" if p > 0 else "PUT"
        inn = [c for c in closed if c["time"][:10] == day and c["side"] == side
               and c["time"][11:16] <= f"{t1:%H:%M}" and c["exit_time"][11:16] >= f"{t0:%H:%M}"]
        L.append(f"- {t0:%H:%M}→{t1:%H:%M} {side}: {a:.2f}→{b:.2f} ({p:+.2f}%) | "
                 + ("كنت فيها: " + ", ".join(f"{c['id']} {c['pnl']:+.0f}$" for c in inn) if inn else "لم تكن فيها ← فرصة فائتة"))
    return "\n".join(L)


def day_opps(now, st):
    try:
        import trader_context as tc
        b = tc.fetch_bars(now, "5Min", 1)
        b = b[b.index.date == now.date()] if b is not None else None
        return opps_text(day_swings(b), st["closed"], now.date().isoformat())
    except Exception as e:  # noqa: BLE001
        return f"## فرص اليوم: تعذرت ({type(e).__name__})"


def review_prompt(st, day, mem, log_path, post, missed=None, opps=""):
    today = [c for c in st["closed"] if c["exit_time"][:10] == day]
    L = [f"## جلسة {day}: {len(today)} صفقات، {sum(c['pnl'] > 0 for c in today)} رابحة بمجموع {sum(c['pnl'] for c in today if c['pnl'] > 0):+,.0f}$، "
         f"و{sum(c['pnl'] <= 0 for c in today)} خاسرة بمجموع {sum(c['pnl'] for c in today if c['pnl'] <= 0):+,.0f}$", "## الصفقات المغلقة"]
    for c in sorted((c for c in st["closed"] if c["exit_time"][:10] == day), key=lambda c: c["time"]):
        L.append(f"- [{c['id']}] {c.get('under', 'SPY')} {c['strike']:g} {c['side']} ينتهي {c['expiry']} ×{c['qty']} | دخول {c['time'][11:16]} بـ{c['entry']:.2f} "
                 f"| خروج {c['exit_time'][11:16]} بـ{c['exit']:.2f} | وقف {c['stop']} هدف {c['target']} | {c['pnl']:+.0f}$ | {c['why'][:160]} | {post.get(c['id'], '')}")
    L.append("## القرارات بالترتيب (الوقت، سعر SPY، القرار، الثقة، القراءة، سبب الانتظار)")
    try:
        d = pd.read_csv(log_path, dtype=str, keep_default_na=False)
        for r in d[d["time"].str[:10] == day].itertuples():
            L.append(f"- {r.time[11:16]} | {r.spot} | {r.action} | {r.confidence} | {r.market_read[:260]} | {r.wait_reason[:220]}")
    except Exception as e:  # noqa: BLE001
        L.append(f"- لا سجل قرارات ({type(e).__name__})")
    extra = wait_cost_text(missed) + ("\n\n" + opps if opps else "")
    if (st.get("plan_score") or {}).get("day") == day:      # H-PREOPEN
        extra += "\n\n## خطتك اليومية ونتيجتها\n" + st["plan_score"]["text"]
    try:
        import pickle
        import trade_memory as tm
        extra += "\n\n## ذاكرة صفقاتنا الحية (للمقارنة)\n" + pickle.load(open(tm.OUT, "rb")).get("lessons", "")
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(L) + "\n\n" + extra + "\n\n" + memory_text(mem)


def day_missed(now, log_path):
    """الحركة الفائتة لكل درس اليوم (H-BLEARN). يفشل بصمت."""
    day = now.date().isoformat()
    try:
        log = pd.read_csv(log_path, dtype=str, keep_default_na=False)
        waits = waits_from_log(log, day)
        if not waits:
            return {}
        import trader_context as tc
        b = tc.fetch_bars(now, "5Min", 1)
        return missed_moves(b[b.index.date == now.date()] if b is not None else None, waits)
    except Exception as e:  # noqa: BLE001
        print("تكلفة الانتظار:", type(e).__name__, e)
        return {}


def run_review(st, now, log_path, mem=None):
    """يراجع الجلسة ويحدّث الذاكرة. يرجع (الملخص، الدروس الجديدة) أو (""، [])."""
    day = now.date().isoformat()
    mem = mem or load_memory()
    if day in [r["day"] for r in mem["reviews"]]:
        return "", []
    cl = [c for c in st["closed"] if c["exit_time"][:10] == day]
    traded = any(c["time"][:10] == day for c in st["closed"])
    missed = day_missed(now, log_path)
    rv = ask_claude(review_prompt(st, day, mem, log_path, after_exit(cl), missed, day_opps(now, st)), now, REVIEW_SCHEMA, REVIEW_RULES,
                    REVIEW_MODEL, "review")
    if not rv:
        return "", []
    added = apply_review(mem, rv, day, traded, missed)
    save_memory(mem)
    return rv.get("summary", ""), added


def learner_report(st, now, recs, summary, added, mem):
    txt = day_report(st, now, recs).replace("🤖 **المتداول الذكي · نهاية الجلسة**", "🧠 **المتعلّم · نهاية الجلسة**", 1)
    L = [txt, ""]
    if summary:
        L.append(f"📝 {summary}")
    if added:
        L += ["", "**دروس جديدة:**"] + [f"• إذا {x['condition']} ← {x['action']}" for x in added]
    day = now.date().isoformat()
    reqs = [r for r in st.get("requests") or [] if str(r[0])[:10] == day]
    if reqs:                                   # H-BSELF
        L += ["", "📮 **طلبات B من الإدارة:**"] + [f"• {r[1]}" for r in reqs]
    rules = sum(lesson_status(x) == "قاعدة" for x in mem["lessons"])
    L += ["", f"الذاكرة: {len(mem['lessons'])} درساً، منها {rules} قاعدة."]
    return "\n".join(L)


def b_path(path):
    d, f = os.path.split(path)
    return os.path.join(d, f.replace("ai_trader_", "ai_trader_b_") if "ai_trader_" in f else "b_" + f)


def today_recs(day):
    try:
        z = pd.read_csv(os.path.join(ROOT, "zero_dte_log.csv"), dtype=str)
        return [f"{r.time} {r.symbol} {r.side} {r.strike}" for r in z[z["date"] == day].itertuples()]
    except Exception:  # noqa: BLE001
        return []


def path_summary(bars, ratio=1.0):
    """نص مسار السعر اليوم من شموع 5د (DataFrame بأعمدة Open/High/Low/Close وفهرس نيويورك). مستقل للاختبار."""
    if bars is None or len(bars) == 0:
        return "## مسار السعر اليوم: لا شموع"
    b = bars.astype(float) * ratio
    c = b["Close"]
    hi_t, lo_t = b["High"].idxmax(), b["Low"].idxmin()
    hi, lo, last, o0 = float(b["High"].max()), float(b["Low"].min()), float(c.iloc[-1]), float(b["Open"].iloc[0])

    def back(n):
        return float(last - c.iloc[-1 - n]) if len(c) > n else float(last - o0)
    L = [f"## مسار السعر اليوم (شموع 5د، بمستوى {'SPX' if ratio != 1.0 else 'SPY'})",
         f"الافتتاح {o0:,.2f} | أعلى {hi:,.2f} ({hi_t:%H:%M}) | أدنى {lo:,.2f} ({lo_t:%H:%M}) | الآن {last:,.2f} | "
         f"مدى اليوم {hi - lo:,.1f} | من الافتتاح {last - o0:+,.1f} | آخر 20د {back(4):+,.1f} | آخر 60د {back(12):+,.1f} | "
         f"تحت القمة {hi - last:,.1f} | فوق القاع {last - lo:,.1f}",
         "الوقت|افتتاح|أعلى|أدنى|إغلاق"]
    L += [f"{t:%H:%M}|{r.Open:.1f}|{r.High:.1f}|{r.Low:.1f}|{r.Close:.1f}" for t, r in b.iterrows()]
    return "\n".join(L)


def price_path(now, spot):
    try:
        import live_bars
        bars = live_bars.spy_bars(now)
        bars = bars[bars.index.date == now.date()]
        ratio = 1.0
        if isinstance(spot, dict) and spot.get("SPX") and spot.get("SPY"):
            ratio = float(spot["SPX"]) / float(spot["SPY"])
        return path_summary(bars, ratio)
    except Exception as e:  # noqa: BLE001
        return f"## مسار السعر اليوم: تعذر ({type(e).__name__})"


def date_context(now):
    """H-DATECTX (4/12/2026): اليوم بالاسم والتاريخ، ويوم التداول التالي، وأحداث اليوم والأسبوع القادم."""
    from datetime import timedelta as _td
    import macro_events as me
    d = now.date()
    try:
        import calendar_watch as cw
        nxt = cw.next_trading(d)
    except Exception:  # noqa: BLE001
        nxt = d + _td(days=1)
        while nxt.weekday() >= 5:
            nxt += _td(days=1)
    L = ["## التاريخ والتقويم",
         f"اليوم {me.AR_DAYS[d.weekday()]} {d.isoformat()}، والساعة {now:%H:%M} بتوقيت نيويورك. "
         f"يوم التداول التالي: {me.AR_DAYS[nxt.weekday()]} {nxt.isoformat()}."]
    today = me.between(d, d)
    for _, n in today:
        t = me.time_of(n)
        L.append(f"حدث اليوم: {n} الساعة {t} — {'صدر بالفعل' if now.strftime('%H:%M') >= t else 'لم يصدر بعد'}.")
    if not today:
        L.append("لا حدث اقتصادي كبير مسجّل اليوم.")
    up = me.between(d + _td(days=1), d + _td(days=7))
    if up:
        L.append("القادم خلال 7 أيام: " + "، ".join(f"{n} {me.AR_DAYS[x.weekday()]} {x.isoformat()}" for x, n in up))
    L.append("تنبيه: بعض الأخبار كُتبت قبل يوم أو أكثر؛ «غداً» أو «قبل البيانات» فيها نسبةً إلى تاريخ نشرها لا إلى اليوم.")
    return "\n".join(L)


STALE_PTS = 15.0   # H-COMMIT2


def trigger_check(trig, bars, spx_now, ratio, now):
    """H-COMMIT: (الحالة، وقت اللمس). الحالة: hit تحقق، wait لم يتحقق، void ألغي (وقف أو انتهاء وقت)."""
    if not trig or trig.get("side") not in ("CALL", "PUT"):
        return "void", None
    lo, hi = sorted((float(trig.get("low") or 0), float(trig.get("high") or 0)))
    stop, until = float(trig.get("stop") or 0), min(trig.get("until") or "15:59", "15:59")     # H-BSELF: حتى إغلاق السوق
    if stop and spx_now is not None and ((trig["side"] == "PUT" and spx_now > stop) or (trig["side"] == "CALL" and spx_now < stop)):
        return "void", None
    if now.strftime("%H:%M") > until or lo <= 0:
        return "void", None
    up = trig["side"] == "CALL"
    if trig.get("kind") == "break":   # H-COMMIT2: إغلاق 5د مكتمل بعد وضع الشرط خلف المستوى
        if bars is not None and len(bars):
            b = bars[(bars.index >= datetime.fromisoformat(trig["set"]) - pd.Timedelta(minutes=5))
                     & (bars.index + pd.Timedelta(minutes=5) <= now)].astype(float) * ratio
            for t, r in b.iterrows():
                if t + pd.Timedelta(minutes=5) > datetime.fromisoformat(trig["set"]) and \
                        ((up and r["Close"] >= hi) or (not up and r["Close"] <= lo)):
                    return "hit", (t + pd.Timedelta(minutes=5)).strftime("%H:%M")
        return "wait", None
    if bars is not None and len(bars):
        b = bars[bars.index > datetime.fromisoformat(trig["set"]) - pd.Timedelta(minutes=5)].astype(float) * ratio   # من شمعة وضع الشرط
        for t, r in b.iterrows():
            if r["Low"] <= hi and r["High"] >= lo:
                return "hit", t.strftime("%H:%M")
    if spx_now is not None and lo <= spx_now <= hi:
        return "hit", now.strftime("%H:%M")
    if spx_now is not None and ((up and spx_now >= hi + STALE_PTS) or (not up and spx_now <= lo - STALE_PTS)):
        return "stale", None          # H-COMMIT2: الفكرة تحققت بدون لمس المنطقة
    return "wait", None


def trigger_autobuy(st, trig, now, spx_now, learner, day, quote=None):
    """H-AUTOTRIG: يشتري عقد الشرط المتحقق فوراً دون انتظار الوكيل. يرجع (اشترى؟، نص)."""
    sym, want = (trig.get("symbol") or "").strip(), int(trig.get("qty") or 0)
    if not sym or want <= 0 or trig.get("auto_done"):
        return False, ""
    trig["auto_done"] = True
    side, up = trig["side"], trig["side"] == "CALL"
    lvl = float(trig["high"] if up else trig["low"])
    stop = float(trig.get("stop") or 0)
    key = f"{day}|{side}|{lvl:.1f}"
    if key in (st.get("auto_bought") or []):
        return False, f"لم أشترِ {sym}: الشرط نفسه ({side} {lvl:g}) نُفّذ آلياً اليوم"
    try:
        und, oside, strike, exp = parse_occ(sym)
        und = "SPX" if und.startswith("SPX") else und          # SPXW في الرمز، وSPX في المراكز والقائمة
    except Exception:  # noqa: BLE001
        return False, f"لم أشترِ {sym}: رمز غير صالح"
    if oside != side:
        return False, f"لم أشترِ {sym}: العقد {oside} والشرط {side}"
    if spx_now and stop and ((up and spx_now <= stop) or (not up and spx_now >= stop)):
        return False, f"لم أشترِ {sym}: SPX {spx_now:,.1f} كسر وقف الشرط {stop:g}"
    lim_ = b_dir_block(st, side, day) if learner else own_block(st, day)   # اتجاه B المؤكد، وقيود A الرقمية، تسري على الشراء الآلي أيضاً
    if lim_:
        return False, f"لم أشترِ {sym}: {lim_}"
    b3 = learner and is_b3(day)
    last = B3_LAST_BUY if b3 else (B_LAST_BUY if learner else LAST_BUY)
    if not OPEN_T <= now.time() <= last:
        return False, f"لم أشترِ {sym}: خارج وقت الشراء (حتى {last:%H:%M})"
    if b3 and sum(1 for x in st.get("positions", []) + st.get("closed", []) if str(x.get("time", ""))[:10] == day) >= B3_MAX_TRADES:
        return False, f"لم أشترِ {sym}: بلغ {B3_MAX_TRADES} صفقات اليوم"
    if not opp_free(day) and any(p.get("side") != side and p.get("under") == und for p in st["positions"]):
        return False, f"لم أشترِ {sym}: مركز عكسي مفتوح على {und} (الشرط الشرعي)"
    qf = quote or (lambda x: (quotes([x]) or [{}])[0])
    q = qf(sym)
    ask = float(q.get("ask") or 0)
    lim_ask = B_MAX_ASK if learner else A_AUTO_MAX_ASK          # H-ACAP 22/12: سقف 500$ لعقد الشراء الآلي لـA أيضاً
    cap = min(float(trig.get("max_ask") or 0) or lim_ask, lim_ask)
    stepped = ""
    if ask > cap:                                                # H-STEP 22/12: ينزل حتى 3 سترايكات أبعد في الجهة نفسها
        sym0, ask0, root = sym, ask, "".join(c for c in sym.replace(" ", "").split("2", 1)[0] if c.isalpha())
        for k in range(1, STEP_MAX + 1):
            s2 = strike + (STEP_PTS * k if up else -STEP_PTS * k)
            cand = f"{root:<6}{exp[2:4]}{exp[5:7]}{exp[8:10]}{'C' if up else 'P'}{int(round(s2 * 1000)):08d}"
            a2 = float((qf(cand) or {}).get("ask") or 0)
            if 0 < a2 <= cap:
                sym, ask, strike, stepped = cand, a2, s2, f" (بدل {sym0} بطلب {ask0:.2f} فوق الحد {cap:g})"
                break
    if ask <= 0 or (cap and ask > cap):
        return False, f"لم أشترِ {sym}: الطلب {ask:.2f} فوق الحد {cap:g}" if ask > 0 else f"لم أشترِ {sym}: لا سعر طلب"
    qty = min(want, B3_MAX_QTY if b3 else want, int(st["cash"] // (ask * 100)))
    if qty <= 0:
        return False, f"لم أشترِ {sym}: النقد لا يكفي"
    row = {"symbol": sym, "side": side, "strike": strike, "expiry": exp, "under": und, "ask": ask}
    tg = float(trig.get("target") or 0)
    p = open_position(st, row, qty, {"invalidation": f"SPX {stop:g} (وقف الشرط)", "spx_level": lvl, "spx_target": tg}, now)
    p.update(spx_invalid=stop, auto_trigger=True, spx_entry=spx_now, why=f"شراء آلي: تحقق شرط {trig.get('kind')} {side} {lvl:g} ({trig.get('note', '')})")
    st.setdefault("auto_bought", []).append(key)
    st["auto_bought"] = [k for k in st["auto_bought"] if k.startswith(day)]
    return True, (f"⚡ اشتريتُ آلياً {qty} × {sym} بسعر {ask:.2f} لأن شرطك تحقق ({side} {'فوق' if up else 'تحت'} SPX {lvl:g})؛ "
                  f"الوقف عند عودة SPX إلى {stop:g}" + (f"، والهدف {tg:g}" if tg else "") + f".{stepped} أنت تديره الآن.")


def stop_exits(st, marks, spx, now):
    """H-AUTOTRIG: إغلاق المراكز المشتراة آلياً إن عاد SPX إلى وقف الشرط."""
    out = []
    for p in list(st["positions"]):
        inv, q = float(p.get("spx_invalid") or 0), marks.get(p["symbol"])
        if not (p.get("auto_trigger") and inv and spx and q):
            continue
        if (spx <= inv) if p["side"] == "CALL" else (spx >= inv):
            out.append(close_position(st, p, q.get("bid", 0), now, f"عاد SPX إلى وقف الشرط {inv:g}"))
    return out


def trigger_text(trig, status, at):
    if trig.get("kind") == "break":
        lvl = trig["high"] if trig["side"] == "CALL" else trig["low"]
        z = (f"{trig['side']} عند إغلاق 5د {'فوق' if trig['side'] == 'CALL' else 'تحت'} SPX {lvl:,.1f}، "
             f"وقف {trig['stop']:,.1f}، حتى {trig.get('until', '')}")
    else:
        z = f"{trig['side']} عند لمس SPX {trig['low']:,.1f}–{trig['high']:,.1f}، وقف {trig['stop']:,.1f}، حتى {trig.get('until', '')}"
    if status == "stale":
        return (f"## شرطك السابق أُلغي\nوضعته الساعة {trig['set'][11:16]}: {z}. ابتعد السعر {STALE_PTS:g} نقطة أو أكثر "
                "في اتجاه فكرتك دون أن يلمس المنطقة: الفكرة تحققت بدونك. ضع شرطاً جديداً من البنية الحالية (لمس منطقة أو كسر وثبات).")
    if status == "hit":
        return (f"## ⚡ شرطك تحقق\nوضعته الساعة {trig['set'][11:16]}: {z} ({trig.get('note', '')}).\n"
                f"تحقق الساعة {at} والوقف لم يُكسر. اقرأ رد فعل السعر عند المستوى الآن: إن صمدت فكرة {trig['side']} فادخل، "
                "وإلا فاذكر في wait_reason ما الذي تغيّر.")
    return f"## شرطك الملتزم القائم (لم يتحقق بعد)\nوضعته الساعة {trig['set'][11:16]}: {z} ({trig.get('note', '')}). إن غيّرته فاذكر السبب في trigger.note."


def own_record(st, now):
    """آخر 12 صفقة مغلقة ومجموع آخر 5 جلسات، وصفقات V9 (s0) اليوم."""
    cl = st.get("closed") or []
    L = ["## سجلك (آخر 12 صفقة مغلقة: الدخول، العقد، الدخول←الخروج، النتيجة، السبب)"]
    L += [f"- {c.get('time', '')[:16]} {c.get('under', '')} {c.get('side', '')} {c.get('strike', '')} ×{c.get('qty')}: "
          f"{c.get('entry')}←{c.get('exit')} ({c.get('exit_time', '')[11:16]}) = {c.get('pnl', 0):+,.0f}$ | {short(c.get('why', ''), 60)}"
          for c in cl[-12:]] or ["- لا صفقات بعد"]
    by_day = {}
    for c in cl:
        by_day[c.get("exit_time", "")[:10]] = by_day.get(c.get("exit_time", "")[:10], 0) + float(c.get("pnl") or 0)
    last5 = sorted(by_day)[-5:]
    if last5:
        L.append("مجموع آخر 5 جلسات: " + "، ".join(f"{d} {by_day[d]:+,.0f}$" for d in last5))
    try:
        t = pd.read_csv(os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "mgt_lab", "trades.csv"), dtype=str)
        t = t[(t.vid == "s0") & (t.tdate == now.date().isoformat())]
        L.append("## صفقات V9 (s0) اليوم ونتيجتها (عقد واحد)")
        L += [f"- {r.t[11:16]} {r.side} {r.strike} عند SPX {float(r.S):,.1f} (أصوات {r.score}) ← {r.why} {r.closed_at[11:16]} = {float(r.usd):+,.0f}$"
              for r in t.itertuples()] or ["- لا صفقات مغلقة لـV9 اليوم"]
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(L)


def own_day(st, day):
    """H-AOWN: (خسارة/ربح اليوم المحقق، عدد صفقات اليوم)."""
    pnl = sum(float(c.get("pnl") or 0) for c in st.get("closed") or [] if str(c.get("exit_time", ""))[:10] == day)
    n = sum(1 for p in (st.get("positions") or []) + (st.get("closed") or []) if str(p.get("time", ""))[:10] == day)
    return pnl, n


def own_block(st, day):
    """H-AOWN: سبب رفض الشراء بقيود A الرقمية التي وضعها لنفسه، أو None."""
    lim = st.get("own_limits") or {}
    pnl, n = own_day(st, day)
    ml, mt = float(lim.get("max_loss_day") or 0), int(lim.get("max_trades_day") or 0)
    if ml > 0 and pnl <= -ml:
        return f"بلغت خسارة اليوم {pnl:,.0f}$ حدك {ml:,.0f}$"
    if mt > 0 and n >= mt:
        return f"بلغت صفقات اليوم {n} حدك {mt}"
    return None


def own_text(st, day):
    lim = st.get("own_limits")
    pnl, n = own_day(st, day)
    if not lim:
        return f"## قيودك التي وضعتها لنفسك\nلم تضع قيوداً بعد. اليوم: {n} صفقة، محقق {pnl:+,.0f}$."
    rules = "\n".join(f"- {r}" for r in lim.get("rules") or [] if not (is_adir(day) and fear_rule(r) or opp_free(day) and opp_own(r))) or "- لا قواعد نصية"
    return (f"## قيودك التي وضعتها لنفسك (منذ {str(lim.get('set', ''))[11:16]})\n{rules}\n"
            f"حد خسارة اليوم: {float(lim.get('max_loss_day') or 0):,.0f}$ (0 = بلا حد) | أقصى صفقات اليوم: {int(lim.get('max_trades_day') or 0)} (0 = بلا حد)\n"
            f"اليوم حتى الآن: {n} صفقة، محقق {pnl:+,.0f}$.")


def own_update(st, d, now):
    """H-AOWN: يحفظ قيود A الجديدة ويسجّل التغيير."""
    new = d.get("own_limits")
    if not isinstance(new, dict):
        return ""
    keep = {k: new.get(k) for k in ("rules", "max_loss_day", "max_trades_day")}
    if is_adir(now.date().isoformat()):               # H-ADIR: لا قاعدة تمنع الدخول بسبب المكان
        keep["rules"] = [r for r in keep["rules"] or [] if not fear_rule(r) and not opp_own(r)]
    old = st.get("own_limits") or {}
    if {k: old.get(k) for k in keep} == keep:
        return ""
    st["own_limits"] = dict(keep, set=now.isoformat(timespec="minutes"))
    st.setdefault("own_hist", []).append([now.isoformat(timespec="minutes"), keep, new.get("change_reason", "")])
    return f"قيوده: خسارة {keep['max_loss_day']}$، صفقات {keep['max_trades_day']}، قواعد {len(keep['rules'] or [])}"


def commit_update(st, d, ok, now, trig, status, at, note):
    """H-COMMIT: يسجّل الوفاء بالشرط المتحقق ويحفظ الشرط الجديد عند الانتظار."""
    if trig and status == "hit":
        note = f"{note} | شرط ملتزم تحقق {at} ← {'نُفّذ' if ok else 'لم يُنفّذ'}".strip(" |")
        st.pop("trigger", None)
    if ok:
        st.pop("trigger", None)
        return note
    t = d.get("trigger") or {}
    if d.get("action") == "انتظار" and t.get("side") in ("CALL", "PUT") and float(t.get("low") or 0) > 0:
        old = st.get("trigger") if status == "wait" else None
        same = old and old.get("side") == t["side"] and old.get("kind", "zone") == t.get("kind", "zone") and all(abs(float(old.get(k) or 0) - float(t.get(k) or 0)) < 0.5
                                                            for k in ("low", "high", "stop"))
        if old and not same:
            note = f"{note} | غيّر الشرط: {short(t.get('note', ''), 60)}".strip(" |")
        st["trigger"] = dict(t, set=old["set"] if same else now.isoformat(timespec="minutes"))   # الشرط نفسه يحتفظ بوقت وضعه
        note = f"{note} | شرط{' كسر' if t.get('kind') == 'break' else ''}: {t['side']} {t['low']:g}–{t['high']:g} وقف {t['stop']:g}".strip(" |")
    return note


def spx_ratio(spot):
    return (float(spot["SPX"]) / float(spot["SPY"])) if isinstance(spot, dict) and spot.get("SPX") and spot.get("SPY") else 1.0


def b_ratio(r=1.0):
    """نسبة SPX/SPY: الحالية، وإلا آخر نسبة حقيقية محفوظة، وإلا 10."""
    if r and abs(r - 1.0) > 1e-9:
        return r
    try:
        return float(json.load(open(RATIO_FILE, encoding="utf-8"))["ratio"])
    except Exception:  # noqa: BLE001
        return 10.0


def today_bars(now, days=1):
    """شموع SPY 5د: اليوم فقط (days=1) أو آخر days أيام تقويمية. None عند التعذر."""
    try:
        import live_bars
        b = live_bars.spy_bars(now, days)
        return b[b.index.date == now.date()] if days == 1 else b
    except Exception as e:  # noqa: BLE001
        print("الشموع:", type(e).__name__, e)
        return None


def day_plan_of(st, day):
    p = st.get("plan")
    return p if isinstance(p, dict) and p.get("day") == day else None


def plan_card(phase, a, b, now):
    """H-PREOPEN: بطاقة تيليجرام قصيرة (سطر لكل وكيل). H-BSELF: B يكتب خطته متى شاء فلا يظهر هنا إن لم تُعطَ."""
    head = ("🧭 **تحضير A قبل الافتتاح**" if phase == "prep" else "🔔 **مراجعة A للافتتاح**") + f" · {now:%H:%M} نيويورك"
    return "\n".join([head, dp.card_line("A", a, phase)] + ([dp.card_line("B", b, phase)] if b else []))


def wake_desc(w):
    if not w:
        return "لا موعد"
    parts = []
    if float(w.get("above") or 0):
        parts.append(f"إذا تجاوز SPX {float(w['above']):,.0f}")
    if float(w.get("below") or 0):
        parts.append(f"إذا نزل تحت {float(w['below']):,.0f}")
    if int(w.get("minutes") or 0):
        parts.append(f"بعد {int(w['minutes'])}د")
    return (" أو ".join(parts) or f"بعد {B_WAKE_DEFAULT}د (لم يحدد)") + (f" — {short(w.get('note', ''), 60)}" if w.get("note") else "")


def b_wake_due(st, now, spx_now, bars, ratio, t_status, exits, day):
    """H-BSELF: هل يوقَظ B الآن؟ (نعم/لا، السبب). موعده بيده: دقائق أو مستوى SPX؛ وإلا 60د."""
    if st.get("wake_day") != day:
        return True, "أول استيقاظ لك اليوم"
    if exits:
        return True, "أُغلق مركزك آلياً: " + "، ".join(f"{r.get('side')} {r.get('strike')} ({r.get('why')})" for r in exits)
    if t_status == "hit":
        return True, "تحقق شرطك الملتزم"
    if st.get("b2_wake"):                               # H-B2: مراقب المركز كل دقيقة
        return True, st.pop("b2_wake")
    ow = open_wake(st, now, day) or bar_wake(st, now, day)
    if ow:
        return True, ow
    try:                                                # H-BEYES: عيونه المجانية
        import b_eyes as be
        hits = be.check(st.get("watch"), now, b_ratio(ratio), consume=True)
        if hits:
            return True, "تحقق من عيونك: " + "؛ ".join(hits)
    except Exception as e:  # noqa: BLE001
        print("عيون B:", type(e).__name__, e)
    w = st.get("wake") or {}
    try:
        set_t = datetime.fromisoformat(w["set"])
        set_t = set_t if set_t.tzinfo else set_t.replace(tzinfo=now.tzinfo)
    except Exception:  # noqa: BLE001
        return True, "لا موعد محفوظ"
    hi = lo = spx_now
    if bars is not None and len(bars):
        b = bars[bars.index + pd.Timedelta(minutes=5) > set_t].astype(float) * ratio
        if len(b):
            hi = max(float(b["High"].max()), hi or 0)
            lo = min(float(b["Low"].min()), lo if lo is not None else 1e9)
    ab, be = float(w.get("above") or 0), float(w.get("below") or 0)
    if ab and hi is not None and hi >= ab:
        return True, f"تجاوز SPX {ab:,.1f} كما طلبت"
    if be and lo is not None and lo <= be:
        return True, f"نزل SPX تحت {be:,.1f} كما طلبت"
    mins = int(w.get("minutes") or 0) or (0 if (ab or be) else B_WAKE_DEFAULT)
    if mins and now - set_t >= timedelta(minutes=mins) - timedelta(seconds=90):
        return True, f"مرّت {mins} دقيقة كما طلبت" if int(w.get("minutes") or 0) else f"مرّت {mins} دقيقة ولم تحدد موعداً"
    return market_watch(now, set_t, spx_now, bars, ratio)


WATCH_PTS, WATCH_GAP = 10.0, timedelta(minutes=10)    # H-BWATCH (9/12/2026)


def market_watch(now, set_t, spx_now, bars, ratio):
    """H-BWATCH: مراقب حركة بلا ذكاء اصطناعي يوقظ B عند حركة لافتة بعد آخر قرار (≥10د): ±10 نقاط في 10د، أو قمة/قاع جديد لليوم."""
    if bars is None or not len(bars) or now - set_t < WATCH_GAP - timedelta(seconds=90):
        return False, ""
    b = bars[bars.index + pd.Timedelta(minutes=5) <= now].astype(float) * ratio      # الشموع المكتملة
    if not len(b):
        return False, ""
    px = spx_now if spx_now else float(b["Close"].iloc[-1])
    ref = b[b.index + pd.Timedelta(minutes=5) <= now - timedelta(minutes=10)]
    if len(ref):
        mv = px - float(ref["Close"].iloc[-1])
        if abs(mv) >= WATCH_PTS:
            return True, f"مراقب الحركة: SPX تحرك {mv:+.1f} نقطة في آخر 10 دقائق (الآن {px:,.1f})"
    before, after = b[b.index + pd.Timedelta(minutes=5) <= set_t], b[b.index + pd.Timedelta(minutes=5) > set_t]
    if len(before):
        hi0, lo0 = float(before["High"].max()), float(before["Low"].min())
        hi1 = max(float(after["High"].max()) if len(after) else px, px)
        lo1 = min(float(after["Low"].min()) if len(after) else px, px)
        if hi1 > hi0:
            return True, f"مراقب الحركة: قمة جديدة لليوم {hi1:,.1f} بعد آخر قرار لك (القمة السابقة {hi0:,.1f})"
        if lo1 < lo0:
            return True, f"مراقب الحركة: قاع جديد لليوم {lo1:,.1f} بعد آخر قرار لك (القاع السابق {lo0:,.1f})"
    return False, ""


def b_after(st, d, now, ratio, day, no_send):
    """H-BSELF: يحفظ موعد B وخطته وطلباته وسجل استيقاظه. يرجع ملاحظة السجل."""
    w = d.get("wake") or {}
    st["wake"] = {"minutes": int(w.get("minutes") or 0), "above": float(w.get("above") or 0), "below": float(w.get("below") or 0),
                  "note": w.get("note", ""), "set": now.isoformat(timespec="minutes")}
    st["wake_day"] = day
    note = f"موعده: {wake_desc(st['wake'])}"
    try:                                                # H-BEYES: عيونه
        import b_eyes as be
        r_ = b_ratio(ratio)
        sp = be.snapshots(["SPY"]).get("SPY")
        st["wake"]["spx"] = round(sp["px"] * r_, 1) if sp and sp.get("px") else None
        st["watch"], wn = be.arm(d.get("watch"), now, r_)
        st["watch_notes"] = wn
        if st["watch"]:
            note += " | عيونه: " + "، ".join(be.desc(a) for a in st["watch"] if a.get("on"))[:200]
    except Exception as e:  # noqa: BLE001
        print("عيون B:", type(e).__name__, e)
    items = [x for x in d.get("plan") or [] if isinstance(x, dict)]
    if items:
        p = dp.clean(items[0], dp.PLAN_SCHEMA)
        p.update(at=now.isoformat(timespec="minutes"), ratio=round(ratio, 4))
        plan = day_plan_of(st, day) or {"day": day}
        old = dp.active(plan)
        if now.time() < OPEN_T:
            plan["prep"] = p
        else:
            plan["open"] = dict(p, status="معدّلة", verdict=short(p.get("read", ""), 200))
        st["plan"] = plan
        note += f" | خطة: {p['bias']}"
        if old is None or old.get("bias") != p["bias"]:
            send(f"🧠 B {'كتب خطته' if old is None else 'غيّر اتجاهه'} {now:%H:%M}: " + dp.card_line("B", p)[3:], no_send)
    reqs = [r for r in d.get("requests") or [] if str(r).strip()]
    if reqs:
        st["requests"] = [r for r in st.get("requests") or [] if str(r[0])[:10] == day] + [[now.isoformat(timespec="minutes"), r] for r in reqs]
        note += f" | طلبات: {len(reqs)}"
        send(f"📮 طلب من B {now:%H:%M}:" + "".join(f"\n• {r}" for r in reqs), no_send)      # H-BWATCH: فوراً
    j = st.get("b_journal_day") if (st.get("b_journal_day") or {}).get("day") == day else {"day": day, "items": []}
    j["items"].append([f"{now:%H:%M}", f"{d.get('action')} | {short(d.get('market_read', ''), 80)} | {note}"])
    st["b_journal_day"] = j
    return note


def run_plan(now, phase, no_ai, cache, learner=False):
    """H-PREOPEN: تحضير قبل الافتتاح (prep) أو مراجعة الافتتاح (open) لوكيل واحد، مرة يومياً. يرجع الخطة أو None."""
    st = load_state()
    day = now.date().isoformat()
    plan = day_plan_of(st, day) or {"day": day}
    if plan.get(phase) or no_ai:
        return None
    if "g" not in cache:
        cache["g"] = gather(now)
    text, menu, spot, recs = cache["g"]
    ratio = spx_ratio(spot)
    if "bars5" not in cache:
        cache["bars5"] = today_bars(now, 5)
    bars = cache["bars5"]
    today, prev = None, None
    if bars is not None and len(bars):
        today = bars[bars.index.date == now.date()]
        past = sorted({d for d in bars.index.date if d < now.date()})
        prev = bars[bars.index.date == past[-1]] if past else None
    if learner:
        text, menu = b_menu_text(text, menu)
    head = text + "\n\n" + dp.yesterday_text(prev, ratio)
    try:
        head += "\n\n" + date_context(now)
    except Exception as e:  # noqa: BLE001
        head += f"\n\n## التاريخ: تعذر ({type(e).__name__})"
    if phase == "open":
        head += "\n\n" + path_summary(today, ratio)
        head += "\n\n" + (dp.plan_text(dict(plan, open=None), today, ratio, note=False).replace("## خطتك اليومية", "## خطتك قبل الافتتاح", 1)
                           if plan.get("prep") else "## خطتك قبل الافتتاح\nلم تُكتب (تعذر التحضير)؛ اكتب خطتك الآن من الافتتاح.")
    if learner:
        head += "\n\n" + memory_text(load_memory())
    prompt = head + f"\n\nالوقت الآن {now:%H:%M} نيويورك. " + ("اكتب خطة اليوم." if phase == "prep" else "اختبر خطتك وحلّل من جديد.")
    schema, rules = (dp.PLAN_SCHEMA, dp.PREP_RULES) if phase == "prep" else (dp.OPEN_SCHEMA, dp.OPEN_RULES)
    if learner:
        pb_path, bt_path = (os.path.join(os.path.dirname(STATE), f) for f in ("ai_trader_b_playbook.json", "ai_trader_b_backtests.jsonl"))
        ctx = {"now": now, "menu": menu, "spot": spot, "closed": st["closed"], "pb_path": pb_path, "bt_path": bt_path}
        d, trail = ask_agent(prompt, now, RULES_B_BASE + B_KNOWLEDGE + RULES_TRUE + RULES_TOOLS + rules
                             + "\nأنهِ باستدعاء decide وفيه خطتك كاملة.", ctx, schema=schema)
    else:
        d, trail = ask_claude(prompt, now, schema, opp_rules(RULES, now.date().isoformat()) + rules, kind=phase), []
    if not d:
        return None
    p = dp.clean(d, schema)
    p.update(at=now.isoformat(timespec="minutes"), ratio=round(ratio, 4), tools=trail)
    try:
        if prev is not None and len(prev) and isinstance(spot, dict) and spot.get("SPY"):
            p["pre_pct"] = round((float(spot["SPY"]) / float(prev["Close"].iloc[-1]) - 1) * 100, 2)   # خط الأساس
    except Exception:  # noqa: BLE001
        pass
    plan[phase] = p
    st["plan"] = plan
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        journal(now, spot, {"action": "خطة", "market_read": f"{p['bias']} | {p.get('read', '')}", "factors": [],
                            "wait_reason": p.get("verdict", "") or p.get("open_expect", ""), "confidence": p.get("confidence", 0)},
                "خطة", dp.plan_text(plan, today, ratio, note=False))
    except Exception as e:  # noqa: BLE001
        print("سجل الخطة:", type(e).__name__, e)
    return p


def plan_score(st, now, day):
    """H-PREOPEN: تقييم خطة اليوم وحفظه. يرجع سطر التقرير أو ""."""
    plan = day_plan_of(st, day)
    if not plan:
        return ""
    try:
        p = dp.active(plan) or plan.get("prep") or plan.get("open") or {}
        sc = dp.score(plan, today_bars(now), float(p.get("ratio") or 1.0))
        dp.save_score(sc, dp.plans_path(STATE))
        txt = dp.score_text(sc)
        st["plan_score"] = {"day": day, "text": txt}
        return txt
    except Exception as e:  # noqa: BLE001
        print("تقييم الخطة:", type(e).__name__, e)
        return ""


def run_book(now, force, no_send, no_ai, cache, learner=False):
    """دورة محفظة واحدة. cache: مدخلات مشتركة بين المحفظتين في التشغيل نفسه."""
    st = load_state()
    day = now.date().isoformat()
    quiet = no_send or learner
    if st.get("day") != day:
        st.update(day=day, decisions_today=0)
    if learner and day <= B_PAUSE_TO and not st["positions"]:           # H-BPAUSE: لا Claude ولا صفقات لـB؛ مركز مفتوح يُدار أولاً
        print(f"B موقوف حتى مراجعة {B_PAUSE_TO} (H-BPAUSE).")
        return
    marks = {q["symbol"]: q for q in quotes([p["symbol"] for p in st["positions"]])} if st["positions"] else {}
    exits = auto_exits(st, marks, now) if now.time() >= OPEN_T else []     # لا أسعار عقود قبل الافتتاح
    for rec in exits:
        send(sell_message(rec, rec["why"]), quiet)
    decide_slot = now.minute % FREE_EVERY_MIN < 5 and DECIDE_FROM <= now.time() <= LAST_DECIDE
    b_window = learner and PREP_FROM <= now.time() < REPORT_AT              # H-BSELF: B يدير وقته داخل 09:00–16:00
    if (b_window if learner else decide_slot or force) and not no_ai:
        if "g" not in cache:
            cache["g"] = gather(now)
        text, menu, spot, recs = cache["g"]
        if "path" not in cache:
            cache["path"] = price_path(now, spot)
        marks.update({m["symbol"]: m for m in menu})
        b2 = learner and is_b2(day)                    # H-B2: بلا دروس ولا دفتر ولا معرفة ولا أدوات
        mem = load_memory() if learner else None
        if learner:      # H-BTOOLS: B يرى العقود ≤ 5$ فقط ويطلبها بأداته (تضخم العقود يُحسب من القائمة كاملة)
            text, bmenu = b_menu_text(b2_text(text) if b2 else text, menu)
        head = text + "\n\n" + cache["path"] + ("\n\n" + memory_text(mem) if learner and not b2 and not is_b3(day) else "")
        if b2:
            try:
                import read_sheet as rs
                tb, prev = b2_bars(now, spot)
                if "breadth" not in cache:
                    cache["breadth"] = rs.breadth()
                head += "\n\n" + rs.sheet(tb, now, prev, cache["breadth"]) + "\n\n" + rs.record_text("B")
            except Exception as e:  # noqa: BLE001
                head += f"\n\n## ورقة القراءة: تعذرت ({type(e).__name__})"
            menu = bmenu
        if learner and not b2:                         # H-BSELF: جلسة أمس دائماً (قبل الافتتاح لا مسار لليوم)
            try:
                if "bars5" not in cache:
                    cache["bars5"] = today_bars(now, 5)
                b5 = cache["bars5"]
                past = sorted({x for x in b5.index.date if x < now.date()}) if b5 is not None and len(b5) else []
                head += "\n\n" + dp.yesterday_text(b5[b5.index.date == past[-1]] if past else None, spx_ratio(spot))
            except Exception as e:  # noqa: BLE001
                head += f"\n\n## جلسة أمس: تعذرت ({type(e).__name__})"
        if learner and not b2:  # عقل المتداول (3/12/2026): الفريمات والبروفايل وتضخم العقود ونوافذ التقويم لـB وحده؛ A يبقى ضابطاً
            try:
                import trader_context as tc
                head += "\n\n" + tc.build(now, menu, spot)
            except Exception as e:  # noqa: BLE001
                head += f"\n\n## سياق المتداول: تعذر ({type(e).__name__})"
            menu = bmenu
        try:
            head += "\n\n" + date_context(now)          # H-DATECTX: لـA وB
        except Exception as e:  # noqa: BLE001
            head += f"\n\n## التاريخ: تعذر ({type(e).__name__})"
        try:                                              # H-PREOPEN: الخطة اليومية وحالة سيناريوهاتها
            if "today" not in cache:
                cache["today"] = today_bars(now)
            if not b2:
                head += "\n\n" + dp.plan_text(day_plan_of(st, day), cache["today"], spx_ratio(spot))
        except Exception as e:  # noqa: BLE001
            head += f"\n\n## خطتك اليومية: تعذرت ({type(e).__name__})"
        trig, t_status, t_at = (st.get("trigger") if (learner and not b2) or (not learner and is_acommit(day)) else None), None, None
        if trig:
            try:
                import live_bars
                tb = live_bars.spy_bars(now)
                tb = tb[tb.index.date == now.date()]
            except Exception:  # noqa: BLE001
                tb = None
            ratio = (float(spot["SPX"]) / float(spot["SPY"])) if isinstance(spot, dict) and spot.get("SPX") and spot.get("SPY") else 1.0
            spx_now = float(spot["SPX"]) if isinstance(spot, dict) and spot.get("SPX") else None
            t_status, t_at = trigger_check(trig, tb, spx_now, ratio, now)
            if t_status == "hit" and (trig.get("symbol") or "").strip():      # H-AUTOTRIG: الشراء فوراً لا بعد قرار الوكيل
                ok_, msg_ = trigger_autobuy(st, trig, now, spx_now, learner, day)
                if msg_:
                    send(("🤖 B: " if learner else "🤖 A: ") + msg_, no_send)
                    head += "\n\n## الشراء الآلي لشرطك (" + (t_at or "") + ")\n" + msg_
                if ok_:
                    st.pop("trigger", None)
                    trig, t_status = None, "bought"
                    marks.update({q["symbol"]: q for q in quotes([st["positions"][-1]["symbol"]])})
            if t_status in ("void", "stale"):
                if t_status == "stale":     # H-COMMIT2: يُقال لـB إن فكرته تحققت بدونه
                    head += "\n\n" + trigger_text(trig, t_status, t_at)
                st.pop("trigger", None)
                trig = None
            elif trig:
                head += "\n\n" + trigger_text(trig, t_status, t_at)
        try:                                              # H-AUTOTRIG: وقف SPX للمراكز المشتراة آلياً
            spx_s = float(spot["SPX"]) if isinstance(spot, dict) and spot.get("SPX") else None
            for rec in stop_exits(st, marks, spx_s, now):
                send(sell_message(rec, rec["why"]), no_send)
        except Exception as e:  # noqa: BLE001
            print("وقف الشرط:", type(e).__name__, e)
        if not learner:
            st.setdefault("aown_since", now.isoformat(timespec="minutes"))
            head += "\n\n" + own_text(st, day)
            if is_adir(day) and dir_text(st, day):
                head += "\n\n" + dir_text(st, day)
        else:
            import b_tools as bt
            pb_path, bt_path = (os.path.join(os.path.dirname(STATE), f) for f in ("ai_trader_b_playbook.json", "ai_trader_b_backtests.jsonl"))
            if not b2:
                head += "\n\n" + bt.playbook_brief(st["closed"], pb_path)
            if is_bdir(day):
                head += "\n\n" + b_dir_text(st, day)
        prompt = (head + "\n\n" + own_record(st, now) + "\n\n" + portfolio_text(st, marks, now)
                  + f"\n\nالوقت الآن {now:%H:%M} نيويورك. قرّر.")
        trail, dir_note = [], ""
        if learner:                       # H-BSELF: يوقَظ في موعده هو، لا كل 10د
            spx_now = float(spot["SPX"]) if isinstance(spot, dict) and spot.get("SPX") else None
            due, why = b_wake_due(st, now, spx_now, cache.get("today"), spx_ratio(spot), t_status, exits, day)
            b_slot = force or due
            if b_slot:
                spent = spent_today(now)
                j = (st.get("b_journal_day") or {}).get("items", []) if (st.get("b_journal_day") or {}).get("day") == day else []
                pre = ""
                if now.time() < OPEN_T and b2:              # 17/12/2026: SPX الرسمي قبل الافتتاح متوقف عند إغلاق أمس
                    try:
                        import b_eyes as be
                        sp_ = be.snapshots(["SPY"]).get("SPY") or {}
                        if sp_.get("px"):
                            pre = (f" SPX الرسمي متوقف عند إغلاق أمس ولا يتحرك قبل الافتتاح؛ التقدير الآن من SPY {sp_['px']:.2f} × النسبة "
                                   f"{b_ratio(spx_ratio(spot)):.4f} ≈ {sp_['px'] * b_ratio(spx_ratio(spot)):,.0f}. أي رقم SPX آخر في النص قديم.")
                    except Exception as e:  # noqa: BLE001
                        print("تقدير ما قبل الافتتاح:", type(e).__name__, e)
                prompt += (f"\n\n## لماذا استيقظت الآن\n{why or 'تشغيل يدوي'}." + (" السوق لم يفتح بعد (يفتح 09:30)." + pre if now.time() < OPEN_T else "")
                           + f"\n## ميزانيتك اليوم\nصرفت {spent:.2f}$ من {B_DAILY_USD:g}$؛ يبقى للجلسة {max(B_DAILY_USD - B_RESERVE - spent, 0):.2f}$ "
                           f"و{B_RESERVE:g}$ محجوزة لمختبر المساء."
                           + ("\n## استيقاظاتك السابقة اليوم\n" + "\n".join(f"- {t}: {x}" for t, x in j[-8:]) if j else ""))
                try:                                    # H-BEYES: ماذا تغيّر منذ آخر قرار
                    import b_eyes as be
                    w_ = st.get("wake") or {}
                    prompt += "\n\n" + be.since_text(st.get("watch"), w_.get("set") if st.get("wake_day") == day else None, now,
                                                       b_ratio(spx_ratio(spot)), w_.get("spx"))
                    if st.get("watch_notes"):
                        prompt += "\nملاحظات عيونك: " + "؛ ".join(st["watch_notes"])
                    on = [be.desc(a) for a in st.get("watch") or [] if a.get("on")]
                    prompt += "\nعيونك المفعّلة الآن: " + ("، ".join(on) if on else "لا شيء")
                    if b2:                                  # H-B2: فرضياته المفتوحة وحالتها الآن
                        import read_sheet as rs
                        hyps_init(st, day)
                        tb_, _ = b2_bars(now, spot)
                        rs.hyp_update(st["hyps"], tb_)
                        if st["hyps"]:
                            prompt += "\n\n" + rs.hyp_text(st["hyps"])
                except Exception as e:  # noqa: BLE001
                    print("عيون B:", type(e).__name__, e)
            ctx = {"now": now, "menu": menu, "spot": spot, "closed": st["closed"], "pb_path": pb_path, "bt_path": bt_path}
            if b_slot and not b2:                       # H-BAUTO: نتائج الأدوات المجانية في نصه تلقائياً
                try:
                    import b_tools as bt_
                    prompt += "\n\n" + bt_.auto_text(ctx)
                except Exception as e:  # noqa: BLE001
                    print("أدوات B التلقائية:", type(e).__name__, e)
            if not b_slot:
                d, trail = None, []
            elif b2:
                d, trail = ask_agent(prompt, now, RULES_B2, ctx, schema=SCHEMA_B2, tools_on=False)
            else:
                if is_b3(day):                          # H-B3: قواعد المستخدم بدل الحشو (16 ألف حرف → نحو 6 آلاف)
                    d, trail = ask_agent(prompt, now, opp_rules(RULES_B3 + RULES_TOOLS + RULES_SELF + RULES_B3_TAIL, day) + (RULES_B_DIR if is_bdir(day) else ""),
                                         ctx, schema=b3_schema(day))
                    if d and is_bdir(day):
                        dir_note = b_dir_read(st, d, now, spx_now)
                else:
                    d, trail = ask_agent(prompt, now, RULES_B + RULES_FREE_B + B_PLAYBOOK + B_KNOWLEDGE + RULES_TRUE + RULES_TOOLS + RULES_SELF, ctx)
        else:
            if is_adir(day):
                rules_ = opp_rules(RULES + RULES_FREE_A + RULES_A_OWN + RULES_A_COMMIT + RULES_A_DIR, day)
                d = ask_claude(prompt, now, SCHEMA_A_DIR, rules_)
                if d:
                    side_ = dir_update(st, d, now, float(spot["SPX"]) if isinstance(spot, dict) and spot.get("SPX") else None)
                    miss = dir_missing(st, d, side_, menu, now, day)
                    if miss:                            # مرة واحدة فقط؛ يبقى القرار الأول إن فشلت
                        d2 = ask_claude(prompt + f"\n\n## قرارك الأول ناقص\nاتجاهك المؤكد {side_} ({d['market_view']['evidence']})، وقررت الانتظار "
                                        f"والنقص: {miss}. سبب انتظارك: {d.get('wait_reason', '')}\nأعد القرار: ادخل {side_}، أو اكتب trigger {side_} كاملاً "
                                        "بعقد من القائمة. خطر الدخول يقلل الكمية أو يغيّر المكان ولا يلغي الشرط.", now, SCHEMA_A_DIR, rules_, kind="decide2")
                        if d2:
                            d2["market_view"] = d["market_view"]          # الإعادة للدخول لا لتغيير الاتجاه
                            d = d2
                        left = dir_missing(st, d, side_, menu, now, day)
                        dir_note = f"اتجاه مؤكد {side_}: أُعيد السؤال ({miss}) ← {'بقي ناقصاً: ' + left if left else 'اكتمل'}"
                    elif side_:
                        dir_note = f"اتجاه مؤكد {side_}"
            elif is_acommit(day):
                d = ask_claude(prompt, now, SCHEMA_A_COMMIT, RULES + RULES_FREE_A + RULES_A_OWN + RULES_A_COMMIT)
            else:
                d = ask_claude(prompt, now, SCHEMA_A, RULES + RULES_FREE_A + RULES_A_OWN)
        if d:
            st["decisions"] = st.get("decisions", 0) + 1
            st["decisions_today"] = st.get("decisions_today", 0) + 1
            pre_note = ""
            row_ = find_row(menu, (d.get("trigger") or {}).get("symbol"))      # الرمز كما في السلسلة حتى يجد الشراء الآلي سعره
            if row_:
                d["trigger"]["symbol"] = row_["symbol"]
            if learner and not b2 and not is_b3(day) and d.get("action") == "شراء":
                d, pre_note = prebuy_review(d, mem, st, day, now)
            if b2:
                try:
                    import read_sheet as rs
                    old_n = len(st.get("hyps") or [])
                    st["hyps"], pre_note = rs.hyp_merge(st.get("hyps"), d.get("hypotheses"), now)
                    rs.log_reads(st["hyps"][old_n:] if len(st["hyps"]) >= old_n else [], now)
                except Exception as e:  # noqa: BLE001
                    print("فرضيات B2:", type(e).__name__, e)
            own_note = own_update(st, d, now) if not learner else ""
            blocked = own_block(st, day) if not learner and d.get("action") == "شراء" else None
            if learner and is_b3(day) and d.get("action") == "شراء" and not blocked:
                brow = find_row(menu, (d.get("buy") or {}).get("symbol"))
                blocked = (b_dir_block(st, brow["side"], day) if brow else "") or b3_block(st, d, day, now)
            if blocked:
                row, qty, ok, note = find_row(menu, (d.get("buy") or {}).get("symbol")), 0, False, f"رُفض بقيده: {blocked}"
            else:
                row, qty, ok, note = execute(st, d, menu, marks, now, spot, quiet, FREE_POS_PCT, FREE_OPEN,
                                             B_LAST_BUY if learner else None, opp_free(day))
            if b2 and ok and d.get("action") == "شراء":       # الفرضية التي دخلها
                side_ = st["positions"][-1].get("side") if st.get("positions") else None
                for h in st.get("hyps") or []:
                    if h.get("side") == side_ and h.get("status") in ("تنتظر", "تحققت"):
                        h["entered"] = True
            if learner and ok and d.get("action") == "شراء":
                st["positions"][-1]["spx_entry"] = spx_now           # مرجع ظل الوقف
            if own_note:
                note = f"{note} | {own_note}".strip(" |")
            if dir_note and learner:
                note = f"{note} | {dir_note}".strip(" |")
            elif dir_note:
                mv = d.get("market_view") or {}
                note = f"{note} | {dir_note} | رأيه: {mv.get('direction', '')} ({short(mv.get('evidence', ''), 80)})".strip(" |")
            if pre_note:
                note = f"{note} | {pre_note}".strip(" |")
            if learner and d.get("lessons_used"):
                mark_used(mem, d["lessons_used"])
                save_memory(mem)
                note = f"{note} | دروس: {', '.join(d['lessons_used'])}".strip(" |")
            if learner:
                if ok and d.get("action") == "شراء" and d.get("playbook_used") and st["positions"]:
                    st["positions"][-1]["playbook"] = d["playbook_used"]
                    note = f"{note} | دفتر: {d['playbook_used']}".strip(" |")
                if trail:
                    note = f"{note} | أدوات: {' '.join(trail)}".strip(" |")
                note = commit_update(st, d, ok, now, trig, t_status, t_at, note)
                note = f"{note} | {b_after(st, d, now, spx_ratio(spot), day, no_send)}".strip(" |")
                sn = scenario_note(d)
                if sn:
                    note = f"{note} | {sn}".strip(" |")
            if not learner and is_acommit(day):
                note = commit_update(st, d, ok, now, trig, t_status, t_at, note)
            log_row(now, spot, d, row, qty, ok, note)
            journal(now, spot, d, "نُفّذ" if ok else "لم يُنفَّذ", note)
    if now.time() >= REPORT_AT and st.get("report_day") != day:
        recs = today_recs(day)
        record_after(st, day)
        plan_line = plan_score(st, now, day)
        if learner and is_b2(day):                     # H-B2: لا دروس ولا مختبر؛ تصحيح الفرضيات بالشموع
            try:
                import read_sheet as rs
                tb, _ = b2_bars(now, {})
                summary = rs.grade_day(day, tb) or "لا فرضيات اليوم."
            except Exception as e:  # noqa: BLE001
                summary = f"تصحيح الفرضيات تعذر ({type(e).__name__})"
            send(learner_report(st, now, recs, "B2 — " + summary, [], load_memory()) + ("\n\n" + plan_line if plan_line else ""), no_send)
        elif learner:
            mem = load_memory()
            summary, added = run_review(st, now, LOG, mem)
            pb_path, bt_path = (os.path.join(os.path.dirname(STATE), f) for f in ("ai_trader_b_playbook.json", "ai_trader_b_backtests.jsonl"))
            try:
                lab = run_lab(st, now, load_memory(), {"now": now, "menu": [], "spot": {}, "closed": st["closed"],
                                                       "pb_path": pb_path, "bt_path": bt_path}) if not no_ai else ""
            except Exception as e:  # noqa: BLE001
                lab = f"\n🧪 المختبر: تعذر ({type(e).__name__})"
            try:
                sh_line = sh8_text(st, day)
            except Exception as e:  # noqa: BLE001
                sh_line = f"🧪 ظل الوقف: تعذر ({type(e).__name__})"
            send(learner_report(st, now, recs, summary, added, mem) + ("\n\n" + plan_line if plan_line else "")
                 + ("\n\n" + sh_line if sh_line else "") + ("\n" + lab if lab else ""), no_send)
        else:
            send(day_report(st, now, recs) + ("\n\n" + plan_line if plan_line else ""), no_send)
        st["report_day"] = day
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def start_learner(a_state):
    """أول تشغيل للمتعلّم: يبدأ بنقد A حتى تكون المقارنة من نقطة واحدة."""
    if not os.path.exists(b_path(a_state)):
        try:
            cash = json.load(open(a_state, encoding="utf-8"))["cash"]
        except Exception:  # noqa: BLE001
            cash = START_CASH
        st = dict(new_state(), cash=cash, start_cash=cash)
        json.dump(st, open(b_path(a_state), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


EARLY_NAMES = ("B_LAST_BUY", "LAST_DECIDE", "LAST_BUY", "CLOSE_TODAY_AT", "REPORT_AT", "END_T", "B3_LAST_BUY")


def early_close_adjust(now):
    """H-MKTCAL: يوم الإغلاق المبكر (13:00) تتقدم مواعيد آخر الجلسة 3 ساعات."""
    return mc.shift_close_times(globals(), EARLY_NAMES, now)


def main(argv):
    global STATE, LOG, JOURNAL, USAGE
    now = datetime.now(NY)
    force, no_send, no_ai = "--force" in argv, "--no-send" in argv, "--no-ai" in argv
    if "--seed-review" in argv:      # بذرة الذاكرة من آخر جلسة A (مرة واحدة يدوياً)
        day = max(c["exit_time"][:10] for c in load_state()["closed"])
        t = datetime.fromisoformat(day + "T16:20:00").replace(tzinfo=NY)
        print(run_review(load_state(), t, LOG))
        return
    early_close_adjust(now)
    t = now.time()
    if not force and (not mc.market_day(now) or not PREP_FROM <= t <= END_T):
        print("خارج الجلسة.")
        return
    if "--b-eyes" in argv:                       # H-BEYES: فحص مجاني كل دقيقة؛ Claude فقط إن تحقق تنبيه
        return b_eyes_run(now, no_send, no_ai)
    cache = {}
    start_learner(STATE)
    phase = "prep" if "--prep" in argv else "open" if "--open-review" in argv else None
    if phase is None:
        phase = "prep" if t < OPEN_T else "open" if OPEN_REVIEW_AT <= t < DECIDE_FROM else None
    if phase:                                    # H-PREOPEN: لـA وحده؛ B يدير تحضيره بنفسه (H-BSELF)
        a = run_plan(now, phase, no_ai, cache)
        if a:
            send(plan_card(phase, a, None, now), no_send)
    if force or t >= DECIDE_FROM:
        run_book(now, force, no_send, no_ai, cache)
    base = STATE, LOG, JOURNAL, USAGE
    STATE, LOG, JOURNAL, USAGE = (b_path(x) for x in base)
    try:
        run_book(now, force, no_send, no_ai, cache, learner=True)
    finally:
        STATE, LOG, JOURNAL, USAGE = base


def b_eyes_run(now, no_send, no_ai):
    """H-BEYES: يقرأ قائمة B ويفحصها بلا Claude. لا يكتب شيئاً إن لم يتحقق تنبيه."""
    global STATE, LOG, JOURNAL, USAGE
    if not OPEN_T <= now.time() < REPORT_AT:
        print("عيون B: خارج ساعات التداول.")
        return
    import b_eyes as be
    try:
        st = json.load(open(b_path(STATE), encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print("عيون B: لا حالة", type(e).__name__)
        return
    b3 = is_b3(now.date().isoformat())
    if is_bdir(now.date().isoformat()):
        try:
            sh8_run(st, now)
        except Exception as e:  # noqa: BLE001
            print("ظل الوقف:", type(e).__name__, e)
    if (is_b2(now.date().isoformat()) or b3) and st.get("positions"):       # H-B2/H-B3: مراقبة المركز كل دقيقة بلا Claude
        try:
            marks = {q["symbol"]: q for q in quotes([p["symbol"] for p in st["positions"]])}
            try:                                                  # الخروج الآلي بمستويات SPX
                import live_quotes as lq
                spx_ = spx_spot()
                ex = b3_exits(st, marks, spx_, b2_bars(now, {"SPX": spx_})[0], now) if b3 else spx_exits(st, marks, spx_, now)
                if b3:
                    ex += stop_exits(st, marks, spx_, now)          # H-AUTOTRIG
                if b3 and ex:
                    send("🤖 B خرج آلياً: " + "؛ ".join(f"{r['side']} {r['strike']:g} ×{r['qty']} بـ{r['exit']:.2f} "
                                                      f"({r['why']}) {r['pnl']:+.0f}$" for r in ex), no_send)
            except Exception as e:  # noqa: BLE001
                ex = []
                print("خروج B2:", type(e).__name__, e)
            why = ("خرجتُ آلياً: " + "؛ ".join(f"{r['side']} {r['strike']:g} بـ{r['exit']:.2f} ({r['why']}) ربح {r['pnl']:+.0f}$" for r in ex)
                   if ex else pos_wake(st, marks))
            if why:
                st["b2_wake"] = why
            json.dump(st, open(b_path(STATE), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            if why:
                print("عيون B2:", why)
                base = STATE, LOG, JOURNAL, USAGE
                STATE, LOG, JOURNAL, USAGE = (b_path(x) for x in base)
                try:
                    run_book(now, False, no_send, no_ai, {}, learner=True)
                finally:
                    STATE, LOG, JOURNAL, USAGE = base
                return
        except Exception as e:  # noqa: BLE001
            print("عيون B2:", type(e).__name__, e)
    trg, auto_msg = st.get("trigger"), ""
    if trg and (trg.get("symbol") or "").strip() and not is_b2(now.date().isoformat()):   # H-AUTOTRIG: شرط B يُفحص كل دقيقة
        try:
            import live_quotes as lq
            spx_ = spx_spot()
            bars_, _ = b2_bars(now, {"SPX": spx_})
            stt, at_ = trigger_check(trg, bars_, spx_, 1.0, now)
            if stt in ("void", "stale"):
                st.pop("trigger", None)
            elif stt == "hit":
                ok_, msg_ = trigger_autobuy(st, trg, now, spx_, True, now.date().isoformat())
                if msg_:
                    send("🤖 B: " + msg_, no_send)
                    st["b2_wake"] = msg_                       # يوقَظ B ليدير المركز
                if ok_:
                    st.pop("trigger", None)
                    auto_msg = msg_
                elif msg_ and b_dir_block(st, trg["side"], now.date().isoformat()):   # H-BDIR: تحقق شرطه والاتجاه غير مؤكد: يقرأ الآن
                    auto_msg = msg_
            json.dump(st, open(b_path(STATE), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except Exception as e:  # noqa: BLE001
            print("شرط B الآلي:", type(e).__name__, e)
    ow = open_wake(st, now, now.date().isoformat()) or auto_msg
    if not ow and is_b2(now.date().isoformat()):                     # H-B2: فرضياته تُفحص كل دقيقة بلا Claude
        try:
            import read_sheet as rs
            hyps_init(st, now.date().isoformat())
            if any(h.get("status") in rs.LIVE_OPEN and not h.get("entered") for h in st["hyps"]):
                tb_, _ = b2_bars(now, {})
                ow = rs.hyp_update(st["hyps"], tb_)
                bought = hyp_autobuy(st, st["hyps"], now)            # التنفيذ الآلي لما تحقق
                if bought:
                    ow = (ow + " | " if ow else "") + bought
                json.dump(st, open(b_path(STATE), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                if ow:
                    st["b2_wake"] = ow
                    json.dump(st, open(b_path(STATE), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except Exception as e:  # noqa: BLE001
            print("فرضيات B2:", type(e).__name__, e)
    if not ow and is_b2(now.date().isoformat()) and st.get("wake_day") == now.date().isoformat():
        ow = market_shift(st, now)                                    # H-B2: السوق يوقظه
        if ow:
            st["b2_wake"] = ow
            json.dump(st, open(b_path(STATE), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if not ow:
        ow = bar_wake(st, now, now.date().isoformat())                # H-B2: عند إغلاق كل شمعة 5د
    if ow:                                                            # H-B2: الافتتاح وأول شمعة وتحقق فرضية وتغيّر السوق
        print("عيون B2:", ow)
        base = STATE, LOG, JOURNAL, USAGE
        STATE, LOG, JOURNAL, USAGE = (b_path(x) for x in base)
        try:
            run_book(now, False, no_send, no_ai, {}, learner=True)
        finally:
            STATE, LOG, JOURNAL, USAGE = base
        return
    if st.get("wake_day") != now.date().isoformat() or not any(a.get("on") for a in st.get("watch") or []):
        print("عيون B: لا تنبيهات مفعّلة.")
        return
    hits = be.check([dict(a) for a in st["watch"]], now, b_ratio())
    if not hits:
        print("عيون B: لا جديد.")
        return
    print("عيون B: تحقق", hits)
    base = STATE, LOG, JOURNAL, USAGE
    STATE, LOG, JOURNAL, USAGE = (b_path(x) for x in base)
    try:
        run_book(now, False, no_send, no_ai, {}, learner=True)
    finally:
        STATE, LOG, JOURNAL, USAGE = base


if __name__ == "__main__":
    main(sys.argv[1:])
