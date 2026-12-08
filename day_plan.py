"""خطة اليوم للوكيلين A وB (H-PREOPEN، مسجّل في CLAUDE.md 8/12/2026 بطلب المستخدم).

التحضير قبل الافتتاح يكتب خطة بمخطط ثابت، ومراجعة الافتتاح تعدّلها، وكل قرار بعد 09:45 يرى حالة سيناريوهاتها
محسوبة من الشموع (تحقق، هدف، وقف) بلا تكلفة، ونهاية اليوم تُقيَّم الخطة وتُحفظ. دوال نقية قدر الإمكان للاختبار.
"""
import json
import os

import pandas as pd

BIASES = ["صاعد", "هابط", "نطاق", "غير محسوم"]
RANGE_PCT = 0.4          # «نطاق» صحيح إن كانت حركة الافتتاح←الإغلاق أقل من 0.4%

SCEN = {"type": "object", "additionalProperties": False,
        "required": ["name", "side", "kind", "low", "high", "stop", "target1", "target2", "note"],
        "properties": {"name": {"type": "string"}, "side": {"type": "string", "enum": ["CALL", "PUT"]},
                       "kind": {"type": "string", "enum": ["zone", "break"]},
                       "low": {"type": "number"}, "high": {"type": "number"}, "stop": {"type": "number"},
                       "target1": {"type": "number"}, "target2": {"type": "number"}, "note": {"type": "string"}}}
LEVEL = {"type": "object", "additionalProperties": False, "required": ["price", "kind", "why"],
         "properties": {"price": {"type": "number"}, "kind": {"type": "string", "enum": ["دعم", "مقاومة", "محور"]},
                        "why": {"type": "string"}}}
PLAN_SCHEMA = {"type": "object", "additionalProperties": False,
               "required": ["bias", "confidence", "read", "open_expect", "levels", "scenarios", "no_trade_if"],
               "properties": {"bias": {"type": "string", "enum": BIASES}, "confidence": {"type": "number"},
                              "read": {"type": "string"}, "open_expect": {"type": "string"},
                              "levels": {"type": "array", "items": LEVEL}, "scenarios": {"type": "array", "items": SCEN},
                              "no_trade_if": {"type": "string"}}}
OPEN_SCHEMA = json.loads(json.dumps(PLAN_SCHEMA))
OPEN_SCHEMA["required"] += ["verdict", "status"]
OPEN_SCHEMA["properties"]["verdict"] = {"type": "string"}
OPEN_SCHEMA["properties"]["status"] = {"type": "string", "enum": ["ثابتة", "معدّلة", "ملغاة"]}

PREP_RULES = """
تحديث H-PREOPEN (8/12/2026) بقرار المستخدم: الآن **قبل افتتاح السوق**. لا تداول الآن؛ مهمتك تحضير خطة اليوم كمتداول محترف:
1) اقرأ الليل: العقود الآجلة، أخبار الليل والصباح، أحداث اليوم والأسبوع، وجلسة أمس (مستوياتها وإغلاقها) وخريطة المستويات.
2) **تنبيه مهم:** قبل الافتتاح، حقول تحليل البوت عن نطاق أول 30د (orb) والفجوة (gap) وr30 وVWAP و«توصيات اليوم» تخص **جلسة أمس**،
   وقسم «جلسة أمس» أدناه هو أمس. لا تكتب عن اليوم شيئاً لم يحدث بعد.
3) اكتب الخطة: bias اتجاهك المتوقع لليوم، confidence من 0 إلى 1، read قراءتك بجمل قصيرة، open_expect ماذا تتوقع عند الافتتاح وأول 30 دقيقة،
   levels أهم المستويات (SPX)، وscenarios حتى 3 سيناريوهات بمستويات SPX: الجهة، kind=zone (لمس المنطقة low–high) أو break (إغلاق 5د فوق high
   لـCALL أو تحت low لـPUT)، الوقف، الهدف 1 والهدف 2، وملاحظة. اقرأ الجهتين: سيناريو للجهة الأخرى بشرطه. no_trade_if متى لا تتداول اليوم.
كل النصوص بالعربية. الأرقام بمستوى SPX (≈ SPY × النسبة)."""
OPEN_RULES = """
تحديث H-PREOPEN (8/12/2026): السوق افتتح للتو. أمامك خطتك التي كتبتها قبل الافتتاح وشموع الافتتاح الأولى.
اختبر تحليلك: في verdict اكتب بجملتين ما أصاب وما أخطأ في تحضيرك (الافتتاح، الاتجاه، المستويات). ثم حلّل من جديد واكتب الخطة كاملة
بالمخطط نفسه (قد تبقى كما هي)، وفي status: «ثابتة» أو «معدّلة» أو «ملغاة». لا تحسم الاتجاه قبل أن يقول السعر كلمته؛ «غير محسوم» مقبول.
كل النصوص بالعربية. الأرقام بمستوى SPX."""
DECIDE_NOTE = ("اختبر خطتك في كل قرار: إن تحقق سيناريو فاقرأ رد فعل السعر قبل الدخول؛ إن وصل هدفه أو ضُرب وقفه أو أُلغي "
               "فأعد التحليل ولا تكرر الفكرة نفسها بلا سبب جديد.")


def clean(d, schema):
    """يبقي مفاتيح المخطط فقط (رد B قد يحمل حقول قرار افتراضية)."""
    d = {k: v for k, v in (d or {}).items() if k in schema["properties"]}
    d["scenarios"] = [s for s in d.get("scenarios") or [] if isinstance(s, dict) and s.get("side") in ("CALL", "PUT")][:3]
    d["levels"] = [x for x in d.get("levels") or [] if isinstance(x, dict)][:8]
    if d.get("bias") not in BIASES:
        d["bias"] = "غير محسوم"
    return d


def active(plan):
    """الخطة السارية: مراجعة الافتتاح إن وُجدت ولم تُلغَ، وإلا التحضير."""
    if not plan:
        return None
    o = plan.get("open")
    if o and o.get("status") == "ملغاة":
        return None
    return o or plan.get("prep")


def _spx(bars, ratio):
    return bars.astype(float) * ratio


def scenario_check(s, bars, ratio=1.0):
    """حالة سيناريو من شموع 5د اليوم (فهرس = بداية الشمعة). يرجع dict: state، at، t1، t2، stop.
    state: wait لم يتحقق، void أُلغي قبل التحقق (وصل الوقف أولاً)، live تحقق وقائم، t1/t2 وصل الهدف، stop ضُرب الوقف بعد التحقق."""
    r = {"state": "wait", "at": None, "t1": None, "t2": None, "stop": None}
    if bars is None or len(bars) == 0:
        return r
    b = _spx(bars, ratio)
    up = s.get("side") == "CALL"
    lo, hi = sorted((float(s.get("low") or 0), float(s.get("high") or 0)))
    stop, t1, t2 = (float(s.get(k) or 0) for k in ("stop", "target1", "target2"))
    hm = lambda t: (t + pd.Timedelta(minutes=5)).strftime("%H:%M")  # noqa: E731  وقت إغلاق الشمعة
    rows = list(b.iterrows())
    i0 = None
    for i, (t, x) in enumerate(rows):
        if s.get("kind") == "break":
            hit = (up and x["Close"] >= hi) or (not up and x["Close"] <= lo)
        else:
            hit = x["Low"] <= hi and x["High"] >= lo
        if hit:
            i0, r["at"] = i, hm(t)
            if s.get("kind") != "break" and stop and ((up and x["Low"] <= stop) or (not up and x["High"] >= stop)):
                r.update(state="stop", stop=hm(t))
                return r
            break
        if stop and ((up and x["Low"] <= stop) or (not up and x["High"] >= stop)):
            r.update(state="void", stop=hm(t))
            return r
    if i0 is None:
        return r
    r["state"] = "live"
    for t, x in rows[i0 + 1:]:
        if stop and ((up and x["Low"] <= stop) or (not up and x["High"] >= stop)):
            r.update(state="stop", stop=hm(t))
            return r
        if t1 and r["t1"] is None and ((up and x["High"] >= t1) or (not up and x["Low"] <= t1)):
            r.update(state="t1", t1=hm(t))
        if t2 and ((up and x["High"] >= t2) or (not up and x["Low"] <= t2)):
            r.update(state="t2", t2=hm(t))
            if r["t1"] is None:
                r["t1"] = hm(t)
            return r
    return r


STATE_AR = {"wait": "لم يتحقق بعد", "void": "أُلغي قبل التحقق (لمس الوقف أولاً)", "live": "تحقق وقائم",
            "t1": "وصل الهدف 1", "t2": "وصل الهدف 2", "stop": "ضُرب الوقف"}


def scen_line(s):
    how = "لمس" if s.get("kind") != "break" else ("إغلاق 5د فوق" if s.get("side") == "CALL" else "إغلاق 5د تحت")
    z = (f"{s['high']:,.0f}" if s.get("side") == "CALL" else f"{s['low']:,.0f}") if s.get("kind") == "break" \
        else f"{s['low']:,.0f}–{s['high']:,.0f}"
    return f"{s.get('side')} {how} {z} ← {s.get('target1', 0):,.0f}/{s.get('target2', 0):,.0f}، وقف {s.get('stop', 0):,.0f}"


def status_line(s, c):
    x = STATE_AR[c["state"]]
    if c["at"]:
        x += f" (تحقق {c['at']}"
        x += f"، هدف1 {c['t1']}" if c["t1"] else ""
        x += f"، هدف2 {c['t2']}" if c["t2"] else ""
        x += f"، وقف {c['stop']}" if c["stop"] and c["state"] == "stop" else ""
        x += ")"
    elif c["state"] == "void":
        x += f" ({c['stop']})"
    return x


def plan_text(plan, bars=None, ratio=1.0, note=True):
    """نص الخطة السارية وحالة سيناريوهاتها للقرار."""
    p = active(plan)
    if not p:
        if plan and (plan.get("open") or {}).get("status") == "ملغاة":
            return "## خطتك اليومية\nألغيت خطتك عند الافتتاح: " + (plan["open"].get("verdict") or "")
        return "## خطتك اليومية\nلم تُكتب خطة قبل الافتتاح اليوم."
    src = "مراجعة الافتتاح" if p is plan.get("open") else "التحضير قبل الافتتاح"
    L = [f"## خطتك اليومية ({src} {p.get('at', '')[11:16]})",
         f"الاتجاه المتوقع: {p.get('bias')} (ثقة {float(p.get('confidence') or 0):.0%}) | {p.get('read', '')[:300]}"]
    if p is plan.get("open") and plan.get("prep"):
        L.append(f"تحضيرك قبل الافتتاح كان: {plan['prep'].get('bias')}. حكمك عند الافتتاح: {p.get('verdict', '')[:200]}")
    if p.get("levels"):
        L.append("المستويات: " + "، ".join(f"{x['price']:,.0f} {x['kind']}" for x in p["levels"]))
    for i, s in enumerate(p.get("scenarios") or [], 1):
        line = f"{i}. {s.get('name', '')}: {scen_line(s)}"
        if bars is not None and len(bars):
            line += " | الآن: " + status_line(s, scenario_check(s, bars, ratio))
        L.append(line)
    if p.get("no_trade_if"):
        L.append(f"لا تتداول إن: {p['no_trade_if'][:200]}")
    if note:
        L.append(DECIDE_NOTE)
    return "\n".join(L)


def bias_ok(bias, o, c):
    """صحة الاتجاه المتوقع مقابل حركة الافتتاح←الإغلاق، أو None إن لم يُحسب."""
    if not o or bias not in ("صاعد", "هابط", "نطاق"):
        return None
    pct = (c / o - 1) * 100
    return {"صاعد": pct > 0, "هابط": pct < 0, "نطاق": abs(pct) < RANGE_PCT}[bias]


def score(plan, bars, ratio=1.0):
    """تقييم نهاية اليوم: dict قابل للحفظ."""
    out = {"day": plan.get("day")}
    if bars is None or len(bars) == 0:
        return out
    b = _spx(bars, ratio)
    o, c = float(b["Open"].iloc[0]), float(b["Close"].iloc[-1])
    out.update(spx_open=round(o, 1), spx_close=round(c, 1), move_pct=round((c / o - 1) * 100, 2))
    for k in ("prep", "open"):
        p = plan.get(k)
        if not p:
            continue
        sc = [dict(s, **scenario_check(s, bars, ratio)) for s in p.get("scenarios") or []]
        out[k] = {"bias": p.get("bias"), "ok": bias_ok(p.get("bias"), o, c), "status": p.get("status"), "pre_pct": p.get("pre_pct"),
                  "scen": [{"name": s.get("name"), "side": s.get("side"), "state": s["state"], "at": s["at"],
                            "t1": s["t1"], "t2": s["t2"], "stop": s["stop"]} for s in sc]}
    return out


def score_text(sc):
    if not sc.get("prep") and not sc.get("open"):
        return ""
    mark = {True: "✅", False: "❌", None: "—"}
    L = [f"🧭 خطة اليوم: SPX {sc.get('move_pct', 0):+.2f}% من الافتتاح للإغلاق"]
    for k, name in (("prep", "التحضير"), ("open", "مراجعة الافتتاح")):
        p = sc.get(k)
        if not p:
            continue
        hits = [s for s in p["scen"] if s["at"]]
        t1 = sum(1 for s in hits if s["t1"])
        L.append(f"{name}: {p['bias']} {mark[p['ok']]} | سيناريوهات تحققت {len(hits)}/{len(p['scen'])}، وصلت الهدف 1: {t1}")
    return "\n".join(L)


def save_score(sc, path):
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(sc, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001
        print("حفظ تقييم الخطة:", type(e).__name__, e)


def card_line(name, p, kind="prep"):
    """سطر البطاقة لوكيل واحد."""
    if not p:
        return f"{name}: تعذر"
    if kind == "open" and p.get("status") == "ملغاة":
        return f"{name}: ألغى خطته — {p.get('verdict', '')[:90]}"
    s = (p.get("scenarios") or [None])[0]
    head = f"{name}: {p.get('bias')} ({float(p.get('confidence') or 0):.0%})"
    if kind == "open":
        head += f" [{p.get('status', '')}]"
    return head + (f" — {scen_line(s)}" if s else "")


def yesterday_text(bars, ratio=1.0):
    """ملخص جلسة أمس من شموعها (بمستوى SPX إن أعطيت النسبة)."""
    if bars is None or len(bars) == 0:
        return "## جلسة أمس: لا شموع"
    b = _spx(bars, ratio)
    o, h, l, c = float(b["Open"].iloc[0]), float(b["High"].max()), float(b["Low"].min()), float(b["Close"].iloc[-1])
    last = b[b.index >= b.index[-1] - pd.Timedelta(minutes=55)]
    return (f"## جلسة أمس {b.index[0]:%Y-%m-%d} (بمستوى {'SPX' if ratio != 1.0 else 'SPY'})\n"
            f"افتتاح {o:,.1f} | أعلى {h:,.1f} ({b['High'].idxmax():%H:%M}) | أدنى {l:,.1f} ({b['Low'].idxmin():%H:%M}) | "
            f"إغلاق {c:,.1f} ({(c / o - 1) * 100:+.2f}%) | آخر ساعة {float(last['Close'].iloc[-1] - last['Open'].iloc[0]):+,.1f}")


def plans_path(state_path):
    return os.path.join(os.path.dirname(state_path), os.path.basename(state_path).replace("_state.json", "_plans.jsonl"))
