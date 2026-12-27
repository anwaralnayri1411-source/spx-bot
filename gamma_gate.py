"""بوابة الجاما (H-GGATE، V9.3؛ قرار المستخدم 27/12/2026 «ابدأ» بعد خريطة الجاما 22/12 وظلها H-GSHADOW).
تمنع الدخول في منطقتين خسرتا على 836 صفقة ورقية حقيقية (research/gamma_shadow_plan.md):
  1) الجاما الصافية بين 0 و+5,000 مليون (−31%، فوز 16%).
  2) الصفقة ضد نقطة التحول بأكثر من 30 نقطة: كول والسعر تحتها بـ30+، أو بوت والسعر فوقها بـ30+ (−17%، فوز 23%).
القراءة: آخر صف لليوم في spx_flow_log.csv خلال 15 دقيقة قبل الآن. بلا قراءة حديثة لا منع (البوابة تفتح عند غياب البيانات)."""
import os
from datetime import timedelta

import pandas as pd

ZONE_LO, ZONE_HI = 0.0, 5000.0
FLIP_AGAINST = 30.0
FRESH = timedelta(minutes=15)
_cache = {}


def block_reason(side, gex, flip_d):
    """سبب المنع بالعربية أو None. flip_d = السعر − نقطة التحول (قد تكون None)."""
    if gex is None:
        return None
    if ZONE_LO <= gex <= ZONE_HI:
        return f"الجاما {gex:+,.0f} بين 0 و+5,000"
    d = 1 if side == "CALL" else -1
    if flip_d is not None and flip_d * d < -FLIP_AGAINST:
        return f"ضد نقطة التحول بـ{abs(flip_d):.0f} نقطة"
    return None


def _log(path):
    try:
        st = os.stat(path)
        m = (st.st_mtime_ns, st.st_size)          # الوقت والحجم: كتابتان في اللحظة نفسها لا تُخلطان
    except OSError:
        return None
    if _cache.get(path, (None,))[0] != m:
        d = pd.read_csv(path, dtype={"time": str}, usecols=lambda c: c in ("date", "time", "spot", "flip", "net_gex_m"))
        _cache[path] = (m, d)
    return _cache[path][1]


def reading(now, path):
    """(gex، flip_d) من آخر صف حديث لليوم، أو (None، None)."""
    try:
        d = _log(path)
    except Exception:  # noqa: BLE001
        return None, None
    if d is None:
        return None, None
    d = d[d["date"] == now.date().isoformat()]
    if not len(d):
        return None, None
    r = d.iloc[-1]
    try:
        ts = pd.Timestamp(f"{r['date']} {r['time']}").tz_localize(now.tzinfo)
        if not (now - FRESH <= ts <= now + timedelta(minutes=1)):
            return None, None
        gex = float(r["net_gex_m"])
    except (TypeError, ValueError):
        return None, None
    flip = pd.to_numeric(r.get("flip"), errors="coerce")
    spot = pd.to_numeric(r.get("spot"), errors="coerce")
    return gex, (float(spot - flip) if pd.notna(flip) and pd.notna(spot) else None)


def blocked_now(side, now, path):
    return block_reason(side, *reading(now, path))
