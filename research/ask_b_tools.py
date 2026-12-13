#!/usr/bin/env python3
"""سؤال B (بنموذجه وتعليماته وذاكرته) عن الأدوات التي يحتاجها — قرار المستخدم 13/12/2026 («1»: نسأل B أولاً).

طلب واحد بلا أدوات، لا يكتب في حالة B ولا يتداول. يطبع الرد وتكلفته، ويحفظه في research/b_tool_requests.md.
تشغيل (على الخادم من مجلد الريبو): python research/ask_b_tools.py
"""
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import ai_trader as at  # noqa: E402
import analyst as an  # noqa: E402
import b_tools as bt  # noqa: E402

OUT = os.path.join(ROOT, "research", "b_tool_requests.md")
CANDIDATES = """1. بروفايل الحجم من شريط صفقات ES: نقطة السيطرة (POC) ومنطقة القيمة (VAH/VAL) لليوم ولأمس بدقة الصفقات.
2. اتساع السوق: كم من الأسهم القيادية صاعد/هابط الآن، ومن يقود ومن يخذل المؤشر.
3. نوع اليوم: احتمال «اتجاه» أم «تذبذب» الآن مع دقة المقياس التاريخية.
4. أيام مشابهة: أقرب 10 أيام تاريخية لشكل اليوم حتى الآن وماذا حدث بعدها.
5. حاسبة العقد: لو تحرك SPX كذا خلال كذا دقيقة كم يصبح سعر عقد معيّن (لاختيار السترايك والتوقيت).
6. تدفق خيارات 0DTE الحي: حجم الكول مقابل البوت اليوم لكل سترايك قريب وأين يتكدّس.
7. «اطلب أداة»: تكتب طلبك للإدارة رسمياً في سجل يصلنا مباشرة."""


def main():
    now = datetime.now(ZoneInfo("America/New_York"))
    import json
    st = json.load(open(os.path.join(ROOT, "ai_trader_b_state.json"), encoding="utf-8"))
    closed = st.get("closed", [])
    pnl = sum(float(x.get("pnl") or 0) for x in closed)
    tools = "\n".join(f"- {t['name']}: {t['description'][:160]}" for t in bt.TOOLS)
    prompt = f"""رسالة من الإدارة (ليست جلسة تداول؛ لا قرار شراء الآن).

نتيجتك حتى الآن: {len(closed)} صفقة، صافي {pnl:+.0f}$.

{at.memory_text(at.load_memory())}

## أدواتك الحالية
{tools}

## أدوات نفكر في بنائها لك
{CANDIDATES}

ملاحظات: كل أداة تضيف وصفاً يُرسل مع كل استيقاظ فيرفع تكلفة القرار قليلاً (سقفك 3$ يومياً)، وكثرة الأدوات قد تشتّت.
قيودك كما هي: سعر العقد ≤5$، السقف اليومي، الشريعة، ساعات السوق. لا نملي عليك؛ أنت تختار.

المطلوب (نص عربي ≤ 450 كلمة):
1) أي الأدوات المقترحة تريد فعلاً؟ رتّبها، ولكل واحدة: لماذا، ومتى ستستعملها في يومك، وكيف ستعرف أنها نفعتك.
2) أي أداة من المقترحة لا تحتاجها، ولماذا.
3) أداة غير موجودة في القائمة تحتاجها (إن وجدت)، بوصف دقيق لما تريده منها.
4) أي أداة من أدواتك الحالية لا تستعملها أو تريد تعديلها."""
    system = at.RULES_B_BASE + at.B_KNOWLEDGE + at.RULES_TRUE + at.RULES_TOOLS
    import anthropic
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"].strip(), timeout=180.0)
    r = client.messages.create(model=at.B_MODEL, max_tokens=3000, system=system, messages=[{"role": "user", "content": prompt}])
    txt = next(b.text for b in r.content if getattr(b, "type", "") == "text")
    u = {"input": r.usage.input_tokens or 0, "output": r.usage.output_tokens or 0}
    usd = an.cost(u, at.B_MODEL)
    head = f"# طلبات B للأدوات ({now:%Y-%m-%d %H:%M} نيويورك، {at.B_MODEL}، {usd:.3f}$)\n\n"
    open(OUT, "w", encoding="utf-8").write(head + txt + "\n")
    print(head + txt)


if __name__ == "__main__":
    main()
