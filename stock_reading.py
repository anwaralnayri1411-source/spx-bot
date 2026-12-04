#!/usr/bin/env python3
"""قراءة الوكيل لشركة عند الطلب (H-STOCKSDESK، 5/12/2026).

تُستدعى من المنصة عند البحث عن سهم من قائمة بوت الشركات: تكتب قراءة بطريقة مطر (نوع اليوم، الأرجح، البديل،
ما يلغيه، مفتاح اليوم) من لقطة stocks_now.json، وتحفظها 15 دقيقة في SPXBOT_DATA/platform/stock_reading/<رمز>.json.
عرض فقط؛ لا توصية ولا تداول. تشغيل: python stock_reading.py TSLA [--force]
تطبع JSON القراءة دائماً (أو {"error": ...}) وتخرج برمز 0.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import stocks_export as se  # noqa: E402

DIR = os.path.join(se.OUT_DIR, "stock_reading")
CACHE_MIN = 15
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["day_type", "likely", "alt", "cancel", "key_level", "summary"],
    "properties": {"day_type": {"type": "string", "enum": ["اتجاه صاعد", "اتجاه هابط", "نطاق", "غير محسوم"]},
                   "likely": {"type": "string"}, "alt": {"type": "string"}, "cancel": {"type": "string"},
                   "key_level": {"type": "number"}, "summary": {"type": "string"}}}
SYSTEM = """أنت محلل أسهم وخيارات يقرأ وضع شركة واحدة الآن بطريقة محمد مطر: المستويات أولاً، ثم سيناريو أرجح وبديل في الجهة الأخرى،
وما الذي يلغي الأرجح (يُفضَّل إغلاق شمعة 15د خلف مستوى)، ومفتاح اليوم = أهم مستوى. اقرأ الجهتين ولا تحسم مسبقاً؛ قل «غير محسوم» إن لم يتضح.
استعمل المستويات المعطاة بأرقامها، والزخم والسيولة والأخبار وموعد الأرباح إن كان قريباً. summary جملة واحدة قصيرة.
اكتب بالعربية الواضحة. هذا للمراقبة والتعلم، ليس توصية."""


def path(tk):
    return os.path.join(DIR, f"{tk}.json")


def cached(tk, now):
    try:
        r = json.load(open(path(tk), encoding="utf-8"))
        if datetime.fromisoformat(r["generated"]) >= now - timedelta(minutes=CACHE_MIN):
            return r
    except Exception:  # noqa: BLE001
        pass
    return None


def prompt(row):
    L = [f"## {row['ticker']} ({row.get('name', '')}) الآن {row.get('price')} | التغيّر {row.get('change_pct')}% | "
         f"أعلى اليوم {row.get('day_high')} أدنى اليوم {row.get('day_low')} | إغلاق أمس {row.get('prev_close')}",
         "## خريطة المستويات (عشر جلسات، 5د)"]
    for x in row.get("levels") or []:
        L.append(f"- {x['level']} ({x['lo']}–{x['hi']}) لمسات {x['touches']} {x.get('name', '')}")
    m, f = row.get("momentum") or {}, row.get("flow") or {}
    L.append(f"## الزخم من نقاط البوت: {m.get('state', 'لا')} (صعود {m.get('bull')} / هبوط {m.get('bear')})")
    L.append(f"## حجم الخيارات اليوم: كول {f.get('call_vol')} / بوت {f.get('put_vol')} (كول {f.get('call_pct')}%)")
    L.append(f"## موعد الأرباح القادم: {row.get('earnings') or 'غير معروف'}")
    L.append("## الأخبار\n" + ("\n".join(f"- {n['time'][:16]} {n['title']} ({n.get('direction', '')})" for n in row.get("news") or []) or "لا"))
    b = row.get("bot") or {}
    L.append(f"## سجل البوت على السهم: {b.get('count', 0)} توصية، أُغلقت {b.get('closed', 0)}، رابحة {b.get('wins', 0)}، صافي {b.get('pnl', 0)}$")
    return "\n".join(L)


def read(tk, now=None, force=False, snap=None, ask=None):
    now = now or datetime.now(timezone.utc)
    tk = (tk or "").upper().strip()
    if tk not in se.watchlist():
        return {"error": "السهم ليس في قائمة بوت الشركات"}
    if not force:
        c = cached(tk, now)
        if c:
            return c
    if snap is None:
        try:
            snap = json.load(open(se.OUT, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {"error": "لا لقطة شركات بعد"}
    row = next((r for r in snap.get("stocks") or [] if r["ticker"] == tk), None)
    if not row or not row.get("price"):
        return {"error": "لا بيانات للسهم الآن"}
    if ask is None:
        import ai_trader as at
        ask = lambda p: at.ask_claude(p, now.astimezone(at.NY), SCHEMA, SYSTEM, None, "stock_reading")  # noqa: E731
    d = ask(prompt(row))
    if not d:
        return {"error": "تعذرت القراءة الآن"}
    out = dict(d, ticker=tk, price=row.get("price"), generated=now.isoformat(timespec="seconds"),
               note="قراءة للمراقبة والتعلم، ليست توصية.")
    try:
        os.makedirs(DIR, exist_ok=True)
        json.dump(out, open(path(tk), "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:  # noqa: BLE001
        pass
    return out


def main(argv):
    try:
        args = [a for a in argv if not a.startswith("--")]
        print(json.dumps(read(args[0] if args else "", force="--force" in argv), ensure_ascii=False))
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": f"{type(e).__name__}"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
