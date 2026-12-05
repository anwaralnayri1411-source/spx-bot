#!/usr/bin/env python3
"""وكيل ظل MGT (H-MGTAGENT، الإصدار 3، مسجّل في CLAUDE.md 5/12/2026). ورق فقط.

يُستدعى من mgt_shadow.py:
- events(): «العين» تحدد متى يُسأل الوكيل (كسر قمة/قاع الجلسة، عبور رقم 10، خط Murrey) دون أن تقرر.
- decide(): الوكيل يقرأ دروس الطريقة (knowledge/mgt_method_ar.md) ودروسه ويقرر: دخول، أو مرتقبة، أو تخطٍّ.
- manage(): قاعدتهم: −1.00$ وقف؛ عند +1.00$ يُسأل الوكيل: بيع أو احتفاظ بوقف يختاره.
- review(): بعد التقرير يكتب دروسه (حتى 3 في اليوم، 15 كحد).
- match(): مطابقة دخولاته مع صفقات MGT المسجّلة لليوم.
"""
import csv
import json
import os
import re

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "mgt_shadow")
MEMORY = os.path.join(DIR, "agent_memory.json")
USAGE = os.path.join(DIR, "agent_usage.csv")
DECISIONS = os.path.join(DIR, "agent_decisions.csv")
KNOW = os.path.join(ROOT, "knowledge", "mgt_method_ar.md")
RECS = os.path.join(ROOT, "mgt_recs_log.csv")
MODEL = os.getenv("MGT_AGENT_MODEL", "claude-haiku-5-5")
DAILY_USD = 1.0
STEP = 1.00                 # 100$ للعقد
ROUND = 10.0
CAND_LO, CAND_HI = 1.50, 5.00
MAX_LESSONS, MAX_NEW = 15, 3
PENDING_BARS = 6
CLOSE_AT = "15:55"

DECIDE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["action", "side", "strike", "wait_for", "reason"],
                 "properties": {"action": {"type": "string", "enum": ["enter", "wait", "skip"]},
                                "side": {"type": "string", "enum": ["CALL", "PUT", ""]},
                                "strike": {"type": "number"}, "wait_for": {"type": "string"}, "reason": {"type": "string"}}}
HOLD_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["action", "stop", "reason"],
               "properties": {"action": {"type": "string", "enum": ["sell", "hold"]}, "stop": {"type": "number"},
                              "reason": {"type": "string"}}}
REVIEW_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["lessons", "drop", "summary"],
                 "properties": {"lessons": {"type": "array", "items": {"type": "string"}},
                                "drop": {"type": "array", "items": {"type": "integer"}}, "summary": {"type": "string"}}}


# ====================== العين (دوال صافية) ======================
def events(done5, sess_start, mml=None):
    """أحداث آخر شمعة 5د منتهية من الجلسة الحالية في الاتجاهين. done5: o,h,l,c بفهرس بداية الشمعة."""
    sb = done5[done5.index >= sess_start]
    if len(sb) == 0:
        return []
    if len(sb) == 1:
        return ["أول شمعة في الجلسة"]
    c, pc = float(sb["c"].iloc[-1]), float(sb["c"].iloc[-2])
    prior = sb.iloc[:-1]
    ev = []
    if c > float(prior["h"].max()):
        ev.append("إغلاق 5د فوق قمة الجلسة")
    if c < float(prior["l"].min()):
        ev.append("إغلاق 5د تحت قاع الجلسة")
    if np.floor(c / ROUND) != np.floor(pc / ROUND):
        ev.append(f"عبور رقم {ROUND * np.floor(max(c, pc) / ROUND):.0f} {'صعوداً' if c > pc else 'هبوطاً'}")
    for L in mml or []:
        if min(c, pc) < L <= max(c, pc):
            ev.append(f"عبور خط Murrey {L:.2f} {'صعوداً' if c > pc else 'هبوطاً'}")
            break
    return ev


def candidates(chain, S, n=5):
    """عقود الجهتين المرشحة: خارج المال، طلب 1.50–5.00$، الأقرب إلى 4$ ثم إلى 1.90$."""
    out = {}
    for side in ("CALL", "PUT"):
        ok = [r for r in chain if r.get("side") == side and CAND_LO <= r["ask"] <= CAND_HI and r["bid"] > 0 and
              ((side == "CALL" and r["strike"] > S) or (side == "PUT" and r["strike"] < S))]
        near4 = sorted(ok, key=lambda r: abs(r["ask"] - 4.0))[:n]
        near2 = [r for r in sorted(ok, key=lambda r: abs(r["ask"] - 1.9)) if r not in near4][:2]
        out[side] = sorted(near4 + near2, key=lambda r: r["strike"])
    return out


def manage(e, bid, now):
    """قاعدتهم على مركز الإصدار 3. يرجع 'ask_hold' حين يبلغ +1.00$ أول مرة (ليُسأل الوكيل)، وإلا None.
    يغلق ورقياً عند الوقف أو 15:55 من يوم العقد."""
    if e.get("exit") is not None:
        return None
    now_hm = now.strftime("%H:%M")
    e["last_bid"] = bid
    E = e["entry"]
    e.setdefault("stop_px", round(E - STEP, 2))
    if e.get("t_loss100") is None and e.get("t_win100") is None and bid <= E - STEP:
        e["t_loss100"] = now_hm
    if e.get("t_win100") is None and e.get("t_loss100") is None and bid >= E + STEP:
        e["t_win100"] = now_hm
        e["stop_px"] = max(e["stop_px"], E)              # افتراضياً: وقف عند الدخول حتى يقرر الوكيل
        return "ask_hold"
    if bid <= e["stop_px"]:
        e["exit"], e["exit_t"], e["exit_why"] = bid, now_hm, "وقف"
    elif now.date().isoformat() >= e["tdate"] and now_hm >= CLOSE_AT:
        e["exit"], e["exit_t"], e["exit_why"] = bid, now_hm, "إغلاق 15:55"
    return None


def apply_hold(e, d, bid, now_hm):
    """تنفيذ ورقي لقرار الوكيل عند +100$: بيع الآن، أو احتفاظ بوقف يختاره (تحت الطلب الحالي). بلا رد: وقف عند الدخول."""
    if not d:
        e["hold_why"] = "لا رد: وقف عند الدخول"
        return
    e["hold_why"] = d.get("reason", "")
    if d.get("action") == "sell":
        e["exit"], e["exit_t"], e["exit_why"] = bid, now_hm, "بيع عند +100$"
    else:
        s = float(d.get("stop") or e["entry"])
        e["stop_px"] = round(min(s, bid - 0.05), 2)


def usd_agent(e):
    px = e.get("exit") if e.get("exit") is not None else e.get("last_bid", e["entry"])
    return round((px - e["entry"]) * 100, 2)


def usd_rule100(e):
    """قاعدتهم المجردة: أول ±100$، وإلا آخر سعر."""
    if e.get("t_win100") is not None:
        return 100.0
    if e.get("t_loss100") is not None:
        return -100.0
    return round((e.get("last_bid", e["entry"]) - e["entry"]) * 100, 2)


def mgt_win(e):
    """تقفيلة MGT اليومية (تصحيح المستخدم 5/12): رابحة فقط إن بلغت +100$؛ وغير ذلك خاسرة ولو أُغلقت بربح أقل."""
    return e.get("t_win100") is not None


# ====================== الذاكرة والطلب ======================
def load_memory():
    try:
        return json.load(open(MEMORY, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"lessons": [], "reviews": []}


def save_memory(m):
    os.makedirs(DIR, exist_ok=True)
    json.dump(m, open(MEMORY, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def system_prompt():
    try:
        know = open(KNOW, encoding="utf-8").read()
    except Exception:  # noqa: BLE001
        know = ""
    m = load_memory()
    les = "\n".join(f"{i}. {x}" for i, x in enumerate(m["lessons"], 1)) or "لا دروس بعد."
    return ("أنت متداول عقود SPXW لليوم نفسه، تعمل بطريقة MGT كما فُككت من صفقاتهم الحقيقية، على الورق للدراسة. "
            "لا قيود عليك في الجهة ولا العدد ولا السلّم: الدروس أدناه طريقة عمل تفهمها لا أوامر. "
            "قرر كمتداول: دخول الآن، أو «مرتقبة» (تنتظر شرطاً واضحاً تكتبه في wait_for، كإغلاق 5د خلف قمة الجلسة)، أو تخطٍّ. "
            "عند الدخول اختر الجهة والسترايك من العقود المرشحة فقط. reason جملة أو جملتان بالعربية.\n\n"
            + know + "\n\n## دروسك أنت (كتبتها من مراجعاتك اليومية)\n" + les)


def ask(prompt, now, schema, kind, system=None):
    import analyst as an
    try:
        df = pd.read_csv(USAGE, dtype=str)
        spent = float(pd.to_numeric(df.loc[df["time"].str[:10] == now.date().isoformat(), "usd"], errors="coerce").sum())
    except Exception:  # noqa: BLE001
        spent = 0.0
    if spent >= DAILY_USD:
        print("وكيل MGT: بلغ السقف اليومي.")
        return None
    key = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        print("وكيل MGT: لا ANTHROPIC_API_KEY.")
        return None
    import anthropic
    client = anthropic.Anthropic(api_key=key, timeout=120.0)
    try:
        r = client.messages.create(model=MODEL, max_tokens=3000, system=system or system_prompt(),
                                   messages=[{"role": "user", "content": prompt}],
                                   output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}})
    except Exception as e:  # noqa: BLE001
        print("وكيل MGT فشل الطلب:", type(e).__name__)
        an.api_failed(e, "mgt_agent")
        return None
    u = {"input": getattr(r.usage, "input_tokens", 0) or 0, "output": getattr(r.usage, "output_tokens", 0) or 0}
    os.makedirs(DIR, exist_ok=True)
    new = not os.path.exists(USAGE)
    with open(USAGE, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=an.USAGE_COLS)
        if new:
            w.writeheader()
        w.writerow({"time": now.isoformat(timespec="seconds"), "kind": kind, "model": MODEL, **u,
                    "usd": round(an.cost(u, MODEL), 5), "status": r.stop_reason})
    if r.stop_reason != "end_turn":
        return None
    try:
        return json.loads(next(b.text for b in r.content if getattr(b, "type", "") == "text"))
    except Exception:  # noqa: BLE001
        return None


def log_decision(row):
    os.makedirs(DIR, exist_ok=True)
    new = not os.path.exists(DECISIONS)
    with open(DECISIONS, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)


# ====================== القرار ======================
def decide_prompt(ctx, cands, mine, pending):
    f = lambda x, d=2: "—" if x is None or x != x else f"{x:+.{d}f}" if isinstance(x, float) else str(x)  # noqa: E731
    L = [f"## الآن {ctx['now']} نيويورك · الجلسة {ctx['sess']} · عقد {ctx['tdate']}",
         f"SPX {ctx['S']:,.2f} | قمة الجلسة {ctx['hi']:,.2f} · قاعها {ctx['lo']:,.2f} | VWAP {f(ctx.get('vwap'))}",
         f"الحدث في الشمعة المنتهية: {'، '.join(ctx['events']) or 'لا حدث'}",
         f"الزخم: 15د {f(ctx.get('r15'), 3)}% · 30د {f(ctx.get('r30'), 3)}% · 60د {f(ctx.get('r60'), 3)}% | "
         f"ES منذ الإغلاق {f(ctx.get('es_close'), 3)}%",
         f"الفريمات: M1 {ctx['votes'].get('M1')} M5 {ctx['votes'].get('M5')} M15 {ctx['votes'].get('M15')} M30 {ctx['votes'].get('M30')} "
         f"| ADX {f(ctx.get('adx'), 1)} · RSI {f(ctx.get('rsi'), 1)}"]
    if pending:
        L.append(f"## مرتقبة قائمة منذ {pending['t'][11:16]}: {pending.get('side') or ''} — تنتظر: {pending['wait_for']}")
    L.append("## مراكزك اليوم")
    L += [f"- {e['t'][11:16]} {e['side']} {e['strike']:g} دخول {e['entry']:.2f} الآن {e.get('last_bid', e['entry']):.2f}"
          + (f" (خرج {e['exit']:.2f} {e.get('exit_why', '')})" if e.get("exit") is not None else "") for e in mine] or ["- لا مراكز"]
    L.append("## العقود المرشحة (السترايك: الطلب)")
    for side in ("CALL", "PUT"):
        L.append(f"- {side}: " + ("، ".join(f"{r['strike']:g}: {r['ask']:.2f}" for r in cands.get(side, [])) or "لا عقود"))
    return "\n".join(L)


def hold_prompt(e, bid, S, now_hm):
    return (f"## {now_hm} نيويورك: عقدك {e['side']} {e['strike']:g} بلغ +100$\n"
            f"دخلت {e['t'][11:16]} بسعر {e['entry']:.2f}، والطلب الآن {bid:.2f}، والقمة حتى الآن {e.get('peak', bid):.2f}. SPX {S or '—'}.\n"
            "قاعدتهم: أول +100$ تُحسب رابحة، وبعدها القرار لك. إما بيع الآن، أو احتفاظ بوقف (سعر عقد) تختاره. "
            "بحثنا: 138 من 143 صفقة رجعت إلى سعر الدخول بعد +100$.")


# ====================== المراجعة والمطابقة ======================
def mgt_day(day):
    try:
        d = pd.read_csv(RECS, dtype=str, keep_default_na=False)
    except Exception:  # noqa: BLE001
        return [], None
    d = d[d["date_ny"] == day]
    tr = []
    for r in d.itertuples():
        m = re.match(r"SPXW (\d+) (CALL|PUT)", r.contract)
        if m and r.kind in ("rec", "rec_report"):
            net = re.search(r"صافي معلن ([+\-−]?\d+)", r.note)
            tr.append({"strike": float(m.group(1)), "side": m.group(2), "entry": float(r.entry or 0),
                       "net": float(net.group(1).replace("−", "-")) if net else None})
    rep = next((r.contract for r in d.itertuples() if r.kind == "daily_report"), None)
    return tr, rep


def match(day, mine):
    """نسبة صفقات MGT لليوم التي دخل الوكيل مثلها (الجهة نفسها وسترايك ضمن ±10)."""
    tr, rep = mgt_day(day)
    if not tr:
        return {"n_mgt": 0, "text": "لا تقرير MGT مسجّل لهذا اليوم بعد."}
    hit = [t for t in tr if any(e["side"] == t["side"] and abs(e["strike"] - t["strike"]) <= 10 for e in mine)]
    sides = {s: sum(t["side"] == s for t in tr) for s in ("CALL", "PUT")}
    mine_s = {s: sum(e["side"] == s for e in mine) for s in ("CALL", "PUT")}
    pct = len(hit) / len(tr)
    txt = (f"MGT: {len(tr)} صفقة ({sides['PUT']} PUT · {sides['CALL']} CALL)" + (f"، إقفالهم: {rep}" if rep else "")
           + f"\nالوكيل: {len(mine)} دخولاً ({mine_s['PUT']} PUT · {mine_s['CALL']} CALL)"
           + f"\nالمطابقة: {len(hit)} من {len(tr)} ({pct:.0%}) بالجهة نفسها وسترايك ضمن ±10")
    return {"n_mgt": len(tr), "n_hit": len(hit), "pct": pct, "text": txt}


def review(day, mine, decisions, match_txt, now):
    """مراجعة نهاية اليوم: يكتب الوكيل حتى 3 دروس ويستطيع حذف القديم."""
    m = load_memory()
    L = [f"## مراجعة يوم {day}", "### صفقاتك"]
    L += [f"- {e['t'][5:16]} {e['side']} {e['strike']:g} دخول {e['entry']:.2f} → "
          f"{'خرج ' + format(e['exit'], '.2f') + ' (' + e.get('exit_why', '') + ')' if e.get('exit') is not None else 'آخر ' + format(e.get('last_bid', 0), '.2f')}"
          f" | بحساب MGT: {'رابحة' if mgt_win(e) else 'خاسرة'} | حقيقي: {usd_agent(e):+.0f}$ | سبب الدخول: {e.get('reason', '')}" for e in mine] or ["- لا صفقات"]
    L.append("### قراراتك (مرتقبة/تخطٍّ) مختصرة")
    L += [f"- {d['time'][11:16]} {d['action']} {d.get('side', '')} {d.get('reason', '')[:120]}" for d in decisions[-25:]] or ["- لا قرارات"]
    L += ["### مقارنة بـMGT", match_txt or "لا تقرير لهم بعد", "### دروسك الحالية"]
    L += [f"{i}. {x}" for i, x in enumerate(m["lessons"], 1)] or ["لا دروس"]
    L.append(f"\nاكتب حتى {MAX_NEW} دروس جديدة قصيرة وعملية من اليوم (ما الذي جعل الدخول يبلغ +100$ أو −100$، ومتى كان الانتظار أفضل)، "
             f"ورقم أي درس قديم ثبت خطؤه في drop. summary جملتان.")
    sys_ = "أنت متداول يراجع يومه بصدق ليطوّر طريقته. لا تكتب درساً من صفقة واحدة كأنه قاعدة مطلقة؛ اذكر الحالة التي ينطبق فيها."
    d = ask("\n".join(L), now, REVIEW_SCHEMA, "mgt_review", system=sys_)
    if not d:
        return None
    keep = [x for i, x in enumerate(m["lessons"], 1) if i not in set(d.get("drop") or [])]
    new = [x.strip() for x in (d.get("lessons") or [])[:MAX_NEW] if x.strip()]
    m["lessons"] = (keep + [f"[{day}] {x}" for x in new])[-MAX_LESSONS:]
    m["reviews"] = (m.get("reviews") or [])[-30:] + [{"day": day, "summary": d.get("summary", ""), "new": new}]
    save_memory(m)
    return d
