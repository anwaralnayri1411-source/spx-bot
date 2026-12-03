#!/usr/bin/env python3
"""مراقبة «التقويم الصاعد» للأمام (H-SYS1FWD، مسجّل في CLAUDE.md 3/12/2026). تنبيه فقط، بلا مال ولا أوامر.

يعمل قرب 15:40 نيويورك (المؤقت 19:40 و20:40 UTC؛ يتصرف فقط بين 15:30 و15:58 نيويورك، فيغطي التوقيت الصيفي والشتوي).
يقرر هل يُمتلك SPY في يوم التداول التالي T1 (عائده إغلاق اليوم ← إغلاق T1):
  C1 بداية الشهر: T1 آخر يوم تداول في شهره أو من أول 3 أيام تداول فيه.
  C2 قبل العطلة: بعد T1 انقطاع يوم عمل.
  C3 بعد 3 إغلاقات هابطة: إغلاق اليوم (السعر الحالي تقريباً) < أمس < قبله < قبله.
  C4 يوم الفيدرالي: T1 يوم قرار.
يرسل رسالة عند الدخول (اليوم خارج النافذة وT1 داخلها) أو الخروج (العكس) فقط، ويسجّل كل يوم في calendar_watch_log.csv.
تشغيل: python calendar_watch.py [--no-send] [--force]
"""
import csv
import os
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.abspath(__file__))
NY = ZoneInfo("America/New_York")
LOG = os.path.join(ROOT, "calendar_watch_log.csv")
HOLIDAYS = {"2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
            "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}
FOMC = {"2026-12-09"}          # قرارات الفيدرالي المعروفة؛ تُحدَّث عند نشر جدول 2027
FOMC_KNOWN_UNTIL = "2026-12-31"
NAMES = {"C1": "بداية الشهر", "C2": "قبل العطلة", "C3": "بعد 3 إغلاقات هابطة", "C4": "يوم الفيدرالي"}
COLS = ["day", "t1", "px", "c1", "c2", "c3", "c4", "hold_today", "hold_t1", "action", "sent"]


def is_trading(d):
    return d.weekday() < 5 and d.isoformat() not in HOLIDAYS


def next_trading(d):
    d += timedelta(days=1)
    while not is_trading(d):
        d += timedelta(days=1)
    return d


def prev_trading(d):
    d -= timedelta(days=1)
    while not is_trading(d):
        d -= timedelta(days=1)
    return d


def is_pre_holiday(d):
    """بعد d يوم عمل (اثنين–جمعة) عطلة."""
    n = d + timedelta(days=1)
    while n.weekday() >= 5:
        n += timedelta(days=1)
    return n.isoformat() in HOLIDAYS


def is_tom(d):
    """آخر يوم تداول في الشهر أو من أول 3 أيام تداول فيه."""
    if next_trading(d).month != d.month:
        return True
    k, x = 0, d
    while True:
        x = prev_trading(x)
        if x.month != d.month:
            return k < 3
        k += 1
        if k >= 3:
            return False


def window(d, closes3=None):
    """closes3 = آخر 4 إغلاقات حتى اليوم السابق لـd (قديم ← حديث)، لـC3."""
    c3 = bool(closes3 and len(closes3) == 4 and all(closes3[i + 1] < closes3[i] for i in range(3)))
    return {"C1": is_tom(d), "C2": is_pre_holiday(d), "C3": c3, "C4": d.isoformat() in FOMC}


def closes_now():
    """إغلاقات SPY اليومية الأخيرة مع سعر اليوم الحالي كإغلاق تقريبي: [(تاريخ، سعر)]."""
    import yfinance as yf
    d = yf.download("SPY", period="20d", interval="1d", auto_adjust=False, progress=False)
    c = d["Close"]
    c = c["SPY"] if hasattr(c, "columns") else c
    return [(i.date(), float(v)) for i, v in c.dropna().items()]


def send(text):
    import requests
    tok, chat = os.getenv("TELEGRAM_TOKEN", "").strip(), os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not chat:
        print("لا مفاتيح تيليجرام؛ لن يُرسل.")
        return False
    try:
        return requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                             data={"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}, timeout=20).ok
    except Exception as e:  # noqa: BLE001
        print("فشل الإرسال:", type(e).__name__)
        return False


def exit_day(t1, closes_today):
    """أول يوم بعد كتلة الامتلاك المعروفة مسبقاً (C1/C2/C4؛ C3 لا يُعرف مسبقاً)."""
    d = t1
    while any(v for k, v in window(next_trading(d)).items() if k != "C3"):
        d = next_trading(d)
    return d


def message(action, today, t1, w_t1, px, end):
    why = "، ".join(NAMES[k] for k, v in w_t1.items() if v)
    if action == "enter":
        return (f"🗓 <b>التقويم الصاعد — نافذة تُفتح</b>\n"
                f"شراء SPY عند إغلاق اليوم {today.isoformat()} (الآن ≈ {px:.2f}).\n"
                f"السبب: {why}.\nالخروج المتوقع: إغلاق {end.isoformat()} (يُمدَّد إن ظهرت نافذة جديدة).\n"
                "مراقبة فقط بلا مال — H-SYS1FWD.")
    return (f"🗓 <b>التقويم الصاعد — نافذة تُغلق</b>\n"
            f"بيع SPY عند إغلاق اليوم {today.isoformat()} (الآن ≈ {px:.2f}).\nمراقبة فقط بلا مال — H-SYS1FWD.")


def already_logged(day):
    if not os.path.exists(LOG):
        return False
    with open(LOG, encoding="utf-8") as f:
        return any(r["day"] == day for r in csv.DictReader(f))


def main(argv):
    no_send, force = "--no-send" in argv, "--force" in argv
    now = datetime.now(NY)
    today = now.date()
    if not force and (not is_trading(today) or not (15 * 60 + 30 <= now.hour * 60 + now.minute <= 15 * 60 + 58)):
        print("خارج وقت التنبيه.")
        return 0
    if not force and already_logged(today.isoformat()):
        print("سُجّل اليوم مسبقاً.")
        return 0
    try:
        cl = closes_now()
    except Exception as e:  # noqa: BLE001
        print("فشل جلب الأسعار:", type(e).__name__)
        return 1
    if not cl or cl[-1][0] != today:
        print("لا سعر لليوم بعد.")
        return 1
    px = cl[-1][1]
    vals = [v for _, v in cl]
    t1 = next_trading(today)
    w_today = window(today, vals[-5:-1])
    w_t1 = window(t1, vals[-4:])
    hold_today, hold_t1 = any(w_today.values()), any(w_t1.values())
    action = "enter" if hold_t1 and not hold_today else "exit" if hold_today and not hold_t1 else "hold" if hold_t1 else "none"
    if action == "exit" and not os.path.exists(LOG):
        action = "start"  # أول تشغيل: لا «خروج» من نافذة لم يُنبَّه بدخولها
    sent = False
    if action in ("enter", "exit"):
        text = message(action, today, t1, w_t1, px, exit_day(t1, None))
        if today.isoformat() > FOMC_KNOWN_UNTIL:
            text += "\n⚠️ قائمة قرارات الفيدرالي تحتاج تحديث."
        print(text)
        sent = False if no_send else send(text)
    row = {"day": today.isoformat(), "t1": t1.isoformat(), "px": round(px, 2), "c1": int(w_t1["C1"]), "c2": int(w_t1["C2"]),
           "c3": int(w_t1["C3"]), "c4": int(w_t1["C4"]), "hold_today": int(hold_today), "hold_t1": int(hold_t1),
           "action": action, "sent": int(sent)}
    new = not os.path.exists(LOG)
    with open(LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        if new:
            w.writeheader()
        w.writerow(row)
    print(row)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
