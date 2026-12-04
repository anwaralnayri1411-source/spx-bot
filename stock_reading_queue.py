#!/usr/bin/env python3
"""منفّذ طلبات قراءة الشركات من المنصة (H-STOCKSDESK، 5/12/2026).

المنصة (مستخدم desk المعزول) لا تشغّل كود spxbot: تضع ملفاً فارغاً باسم السهم في REQ_DIR،
وهذا المنفّذ (يعمل كـ spxbot عبر spxbot-stock-reading.path) يقرأ الطلبات واحداً واحداً بالتسلسل،
ويشغّل stock_reading.read الذي يكتب القراءة 15 دقيقة، ثم يحذف الطلب. أي اسم ليس سهماً من القائمة يُحذف ويُتجاهل.
إن فشلت القراءة يكتب {"error": ...} في ملف القراءة بتاريخ قديم فينتهي بعد 3 دقائق ليُسمح بطلب جديد.
"""
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
REQ_DIR = os.getenv("STOCK_READING_REQ_DIR", "/var/lib/spxbot-platform/reading_requests")
MAX_PER_RUN = 10          # سقف لكل دورة حتى لا تتراكم الطلبات المتكررة
ERROR_LIFE_MIN = 3        # عمر ملف الخطأ قبل السماح بطلب جديد
_OK = re.compile(r"^[A-Z][A-Z.]{0,5}$")


def _rm(p):
    try:
        os.remove(p)
    except OSError:
        pass


def run(req_dir=REQ_DIR, read=None, wl=None):
    import stock_reading as sr
    read = read or sr.read
    wl = wl if wl is not None else sr.se.watchlist()
    try:
        names = sorted(os.listdir(req_dir), key=lambda n: os.path.getmtime(os.path.join(req_dir, n)))
    except OSError:
        return []
    done = []
    for n in names:
        p = os.path.join(req_dir, n)
        if not (_OK.match(n) and n in wl and os.path.isfile(p)):
            _rm(p)
            continue
        if len(done) >= MAX_PER_RUN:
            break  # الباقي للدورة التالية
        _rm(p)  # يُحذف قبل التشغيل حتى لا يتكرر لو تعطل
        try:
            r = read(n)
        except Exception as e:  # noqa: BLE001
            r = {"error": f"تعذرت القراءة ({type(e).__name__})"}
        if not isinstance(r, dict):
            r = {"error": "تعذرت القراءة الآن"}
        if r.get("error"):
            try:
                os.makedirs(sr.DIR, exist_ok=True)
                out = sr.path(n)
                json.dump({"error": r["error"]}, open(out, "w", encoding="utf-8"), ensure_ascii=False)
                old = time.time() - (sr.CACHE_MIN - ERROR_LIFE_MIN) * 60
                os.utime(out, (old, old))
            except OSError:
                pass
        done.append((n, "error" if not isinstance(r, dict) or r.get("error") else "ok"))
    return done


def main():
    try:
        for n, s in run():
            print("stock_reading", n, s)
    except Exception as e:  # noqa: BLE001
        print("stock_reading_queue failed:", type(e).__name__, e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
