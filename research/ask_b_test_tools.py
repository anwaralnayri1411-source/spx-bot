#!/usr/bin/env python3
"""جلسة B خارج السوق: يوضح ملاحظته عن backtest ويختبر أدواته الجديدة بنفسه كما يرى (المستخدم 13/12/2026:
«بخصوص الملاحظة اسأله لكي يوضح لك، وبخصوص الطلبات الأخرى اعملها له واسأله يختبرها هو على ما يراه»).

لا يتداول ولا يكتب في حالة B. سقف 1.5$ و20 جولة. التقرير في DATA/research/b_tool_tests.md.
تشغيل على الخادم: python research/ask_b_test_tools.py
"""
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = "/opt/spxbot/repo" if os.path.isdir("/opt/spxbot/repo") else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import ai_trader as at  # noqa: E402
import analyst as an  # noqa: E402
import b_tools as bt  # noqa: E402

CAP, TURNS = 1.5, 20
OUT = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "research", "b_tool_tests.md")
NEW = {"autopsy", "similar", "daytype", "calc", "backtest"}

PROMPT = """رسالة من الإدارة (اليوم الأحد، السوق مغلق؛ لا تداول في هذه الجلسة).

بنينا لك كل ما طلبته أمس:
- calc (حاسبة العقد) — تعمل في الجلسة فقط لأنها تحتاج أسعار العقود الحية.
- autopsy (تشريح صفقاتك الـ28).
- similar (الأيام المشابهة) وdaytype (نوع اليوم)، كلاهما يعرض دقته التاريخية مقابل المعدل كما اشترطت، ويمكن تشغيلهما على
  أي يوم ماضٍ بـdate وtime ليعرضا ما حدث فعلاً بعدها.
- تنبيه عيون جديد c15_above/c15_below (إغلاق شمعة 15د لـSPX فوق/تحت مستوى).

أولاً — توضيح: كتبتَ أن backtest «يختبر على SPY لا على سعر العقد». الأداة فيها measure=contract منذ 11/12: التسعير بسعر
العقد (delta وdte وspread_pct وiv_mult) والوقف والهدف % من سعر العقد، مع خروج جزئي وإعادة دخول. هل كنت تقصد شيئاً آخر
ينقصها؟ وضّح بدقة ما الذي تحتاجه ولا تقدّمه الأداة، أو قل إنها تكفي.

ثانياً — اختبر الأدوات الجديدة بنفسك كما ترى: أنت تقرر ماذا تختبر وكيف (أياماً ماضية تعرفها، صفقاتك، فرضياتك عن الوقف
والهدف…). عندك ميزانية هذه الجلسة نحو 1.5$. بعدها اكتب تقريرك بالعربية (≤ 500 كلمة):
1) ماذا اختبرت وكيف، والنتائج بالأرقام.
2) حكمك على كل أداة: نافعة / غير نافعة / لم تُختبر بعد، ولماذا.
3) كيف ستستعملها في جلساتك القادمة (أو لا).
4) توضيح ملاحظة backtest.
5) أي تعديل تطلبه على هذه الأدوات.
أنهِ برسالتك النصية (لا تستدعِ أداة في الرد الأخير)."""


def main():
    now = datetime.now(ZoneInfo("America/New_York"))
    st = json.load(open(os.path.join(ROOT, "ai_trader_b_state.json"), encoding="utf-8"))
    ctx = {"now": now, "menu": [], "spot": {}, "closed": st["closed"],
           "pb_path": os.path.join(ROOT, "ai_trader_b_playbook.json") + ".sandbox",
           "bt_path": os.path.join(os.path.dirname(OUT), "b_tool_tests_backtests.jsonl")}
    system = at.RULES_B_BASE + at.B_KNOWLEDGE + at.RULES_TRUE + at.RULES_TOOLS + "\n" + at.memory_text(at.load_memory())
    tools = [t for t in bt.TOOLS if t["name"] != "playbook"]
    import anthropic
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"].strip(), timeout=300.0)
    msgs = [{"role": "user", "content": PROMPT}]
    sysb = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    spent, log, final = 0.0, [], ""
    for turn in range(TURNS):
        last = spent >= CAP or turn == TURNS - 1
        kw = {"tools": tools, "tool_choice": {"type": "none"} if last else {"type": "auto"}}
        if last and turn:
            msgs[-1]["content"].append({"type": "text", "text": "انتهت ميزانية الجلسة: اكتب تقريرك الآن نصاً."})
        r = client.messages.create(model=at.B_MODEL, max_tokens=6000, system=sysb, messages=msgs, **kw)
        u = r.usage
        spent += at.agent_usd({"input": u.input_tokens or 0, "output": u.output_tokens or 0,
                               "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
                               "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0}, at.B_MODEL)
        calls = [b for b in r.content if getattr(b, "type", "") == "tool_use"]
        if not calls:
            final = "\n".join(b.text for b in r.content if getattr(b, "type", "") == "text")
            break
        msgs.append({"role": "assistant", "content": r.content})
        res = []
        for c in calls:
            out = bt.run(c.name, c.input, ctx)
            log.append(f"- {c.name} {json.dumps(c.input, ensure_ascii=False)[:200]} → {len(out)} حرفاً")
            print(f"[{turn}] {c.name} {json.dumps(c.input, ensure_ascii=False)[:160]}", flush=True)
            res.append({"type": "tool_result", "tool_use_id": c.id, "content": out[:12000]})
        msgs.append({"role": "user", "content": res})
    head = f"# اختبار B لأدواته ({now:%Y-%m-%d %H:%M} نيويورك، {at.B_MODEL}، {spent:.2f}$، {len(log)} استدعاء)\n\n"
    body = head + final + "\n\n## سجل الأدوات\n" + "\n".join(log) + "\n"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w", encoding="utf-8").write(body)
    print(body)


if __name__ == "__main__":
    main()
