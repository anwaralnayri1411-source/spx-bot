#!/usr/bin/env python3
"""وكيل فوق بوت الشركات (H-STOCKAGENT، 11/12/2026، CLAUDE.md).

قبل إرسال كل توصية يقرؤها الوكيل مع لقطة السهم (stocks_now.json) وحالة السوق، ويقرر: أوافق، أو أرفض، أو أعدّل، مع السبب.
رأي فقط: لا يمنع الإرسال ولا يغيّر العقد. ميزانيته وسجله منفصلان عن المتداول الذكي. لا يرمي أبداً.
"""
import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
DATA = os.getenv("SPXBOT_DATA", "/opt/spxbot/data")
DIR = os.path.join(DATA, "stock_agent")
USAGE, LOG = os.path.join(DIR, "usage.csv"), os.path.join(DIR, "log.csv")
MODEL = os.getenv("STOCK_AGENT_MODEL", "claude-sonnet-5-5")
DAILY_USD = 1.0
VERDICTS = ("أوافق", "أرفض", "أعدّل")
ICON = {"أوافق": "✅", "أرفض": "⛔", "أعدّل": "✏️"}
LOG_COLS = ["time", "ticker", "side", "strike", "exp", "price", "verdict", "why", "change", "model"]
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["verdict", "why", "change"],
    "properties": {"verdict": {"type": "string", "enum": list(VERDICTS)},
                   "why": {"type": "string"}, "change": {"type": "string"}}}
SYSTEM = """أنت متداول خيارات أسهم محترف تراجع توصية بوت قبل إرسالها. اقرأ السهم كما يقرؤه المتداول: أين السعر من مستوياته،
هل الدخول متأخر بعد حركة كبيرة أم عند مستوى، هل الزخم والسيولة والأخبار والسوق مع الجهة، وهل العقد مناسب (المدة، المسافة، السعر، الأرباح).
القرار: «أوافق» إن كانت الصفقة معقولة الآن، «أرفض» إن رأيت سبباً واضحاً ضدها، «أعدّل» إن كانت الفكرة صحيحة والعقد أو التوقيت يحتاج تغييراً.
why: جملة واحدة قصيرة بأهم سبب، بأرقام من المعطيات. change: التعديل المقترح بجملة قصيرة، أو فارغ إن لم يكن «أعدّل».
اكتب بالعربية الواضحة. هذا رأي للمراقبة والتعلم."""


def spent_today(day):
    try:
        with open(USAGE, encoding="utf-8") as f:
            return sum(float(r["usd"] or 0) for r in csv.DictReader(f) if r["time"][:10] == day)
    except Exception:  # noqa: BLE001
        return 0.0


def _num(x, f="{:,.2f}"):
    try:
        return f.format(float(x))
    except Exception:  # noqa: BLE001
        return "غير متاح"


def prompt(i, a, row=None):
    k = i["contracts"][0]
    st = i.get("stop") or (None, None)
    earn = (i.get("dates") or {}).get("earn")
    L = [f"## توصية البوت: {i['ticker']} {i['side']} سترايك {k['strike']} انتهاء {k['exp']} بسعر {k['price']} (تكلفة {_num(k.get('cost'), '{:,.0f}')}$)",
         f"السهم الآن {_num(i.get('S'))} | يحتاج {_num((k.get('need') or 0) * 100, '{:.1f}')}% للتعادل | دلتا {k.get('delta', 'غير متاح')} | "
         f"قوة الإشارة {i.get('strength', 0):.1f}/10 (صعود {i.get('bull', 0):.1f} / هبوط {i.get('bear', 0):.1f})",
         f"وقف البوت على السهم: {'خط ' + _num(st[0]) if st[0] else 'احتياطي'} ({_num((st[1] or 0.015) * 100, '{:.1f}')}%) | الهدف +100% من العقد",
         f"موعد الأرباح: {earn or 'غير معروف'}",
         "## أسباب البوت\n" + ("\n".join(f"- {w}" for w in i.get("why") or []) or "لا"),
         "## العناوين\n" + ("\n".join(f"- {h}" for h in (i.get("heads") or [])[:3]) or "لا"),
         f"## السوق: VIX {_num(a.get('vix'), '{:.1f}')} | SPY خمسة أيام {_num((a.get('spy5') or 0) * 100, '{:+.1f}')}% "
         f"({'فوق' if a.get('spy_up') else 'تحت'} متوسط 20) | {'صدمة' if a.get('shock') else 'لا صدمة'}"]
    if row:
        import stock_reading as sr
        L.append(sr.prompt(row))
    return "\n".join(L)


def snapshot_row(tk):
    try:
        import stocks_export as se
        snap = json.load(open(se.OUT, encoding="utf-8"))
        return next((r for r in snap.get("stocks") or [] if r["ticker"] == tk), None)
    except Exception:  # noqa: BLE001
        return None


def ask_claude(p, now):
    import analyst as an
    if spent_today(now.date().isoformat()) >= DAILY_USD:
        print("وكيل الشركات: بلغ السقف اليومي.")
        return None
    key = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        print("وكيل الشركات: لا ANTHROPIC_API_KEY.")
        return None
    import anthropic
    try:
        r = anthropic.Anthropic(api_key=key, timeout=90.0).messages.create(
            model=MODEL, max_tokens=1500, system=SYSTEM, messages=[{"role": "user", "content": p}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}})
    except Exception as e:  # noqa: BLE001
        print("وكيل الشركات: فشل الطلب:", type(e).__name__)
        an.api_failed(e, "stock_agent")
        return None
    u = {"input": getattr(r.usage, "input_tokens", 0) or 0, "output": getattr(r.usage, "output_tokens", 0) or 0}
    _append(USAGE, an.USAGE_COLS, {"time": now.isoformat(timespec="seconds"), "kind": "stock_agent", "model": MODEL, **u,
                                   "usd": round(an.cost(u, MODEL), 5), "status": r.stop_reason})
    if r.stop_reason != "end_turn":
        return None
    return json.loads(next(b.text for b in r.content if getattr(b, "type", "") == "text"))


def _append(path, cols, row):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        if new:
            w.writeheader()
        w.writerow({c: row.get(c, "") for c in cols})


def review(i, a, now, ask=None, row=None):
    """رأي الوكيل في توصية: {"verdict","why","change"} أو None. لا يرمي."""
    try:
        d = (ask or ask_claude)(prompt(i, a, row if row is not None else snapshot_row(i["ticker"])), now)
        if not d or d.get("verdict") not in VERDICTS:
            return None
        d = {"verdict": d["verdict"], "why": (d.get("why") or "").strip()[:300], "change": (d.get("change") or "").strip()[:200]}
        k = i["contracts"][0]
        _append(LOG, LOG_COLS, {"time": now.isoformat(timespec="minutes"), "ticker": i["ticker"], "side": i["side"],
                                "strike": k["strike"], "exp": k["exp"], "price": k["price"], "model": MODEL, **d})
        return d
    except Exception as e:  # noqa: BLE001
        print("وكيل الشركات:", type(e).__name__, e)
        return None


def line(d, esc=lambda s: s):
    """سطر الرسالة، أو فارغ بلا رأي."""
    if not d:
        return ""
    s = f"🤖 <b>الوكيل: {ICON[d['verdict']]} {d['verdict']}</b> — {esc(d['why'])}"
    if d["verdict"] == "أعدّل" and d.get("change"):
        s += f" | ✏️ {esc(d['change'])}"
    return s
