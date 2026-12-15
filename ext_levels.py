"""مستويات خارجية لـSPX (H-3ZGAMMA، 15/12/2026): مستويات محللين كـ3z/MMEC تُسجَّل صباحاً وتصل لكل وكيل (A وB والصقر وبوت الأوامر)
كمعلومة موسومة «غير مختبرة، لا أمر» مع سجلّها المقيس حتى الآن. لا تغيّر قرار أي بوت آلي.

التسجيل:  python ext_levels.py 2026-12-15 3z "7125:مقاومة,7100:Zero Gamma,..." ["ملاحظة"]
السجل:    python ext_levels.py --record 3z "صمد 1/5 (14/12)؛ العشوائي 40%"
الملف: SPXBOT_DATA/ext_levels/<اليوم>.json و record.json
"""
import json
import os
import sys

DIR = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "ext_levels")
RECORD = os.path.join(DIR, "record.json")


def _load(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def parse(text):
    out = []
    for part in text.split(","):
        if ":" in part:
            px, lab = part.split(":", 1)
            out.append([float(px.strip()), lab.strip()])
    return sorted(out, key=lambda x: -x[0])


def save(day, source, levels, note=""):
    os.makedirs(DIR, exist_ok=True)
    p = os.path.join(DIR, f"{day}.json")
    d = _load(p, {})
    d[source] = {"levels": levels, "note": note}
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return d


def set_record(source, text):
    os.makedirs(DIR, exist_ok=True)
    r = _load(RECORD, {})
    r[source] = text
    json.dump(r, open(RECORD, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def lines(day):
    """سطر لكل مصدر لليوم؛ [] إن لم يُسجَّل شيء."""
    d = _load(os.path.join(DIR, f"{day}.json"), {})
    rec = _load(RECORD, {})
    out = []
    for src, v in d.items():
        lv = "، ".join(f"{px:,.0f} {lab}" for px, lab in v.get("levels", []))
        extra = f" — {v['note']}" if v.get("note") else ""
        r = f" سجلّها المقيس: {rec[src]}." if rec.get(src) else ""
        out.append(f"مستويات {src} الصباحية (مرجع خارجي، معلومة لا أمر): {lv}{extra}. منطقها: لمس المستوى = ارتداد محتمل، "
                   f"كسره بإغلاق شمعة = الحركة إلى المستوى التالي.{r}")
    return out


def text(day):
    return "\n".join(lines(day))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "--record":
        set_record(a[1], a[2])
    elif len(a) >= 3:
        save(a[0], a[1], parse(a[2]), a[3] if len(a) > 3 else "")
    for ln in lines(a[0] if a and a[0] != "--record" else __import__("datetime").date.today().isoformat()):
        print(ln)
