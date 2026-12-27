#!/usr/bin/env python3
"""مختبر التطوّر (H-MGTLAB، مسجّل في CLAUDE.md 5/11/2026 بطلب المستخدم: «يطور نفسه ويصنع أهدافه… فأر تجارب»).

12 نسخة ورقية من ظل MGT، لكل نسخة معاييرها (عتبة القرار، ADX، سعر العقد، الوقف، الهدف، السلّم، الجلسات، الزناد) ودفترها.
تعمل كل دقيقة على البيانات اللحظية نفسها التي يجمعها ظل MGT (عيّنات ES والفرق الأساسي)، وتخرج بقواعدها هي.
بعد 16:05 كل يوم تداول: ترتيب بالدولار المحقق (آخر 5 أيام عقود)، تبقى الأفضل، وتُستبدل الأسوأ بطفرات منها ونسخة عشوائية.
النسخة v0 = ظل MGT الأصلي ضابطة لا تتغير. ورق فقط، لا Claude، لا رسائل توصية. الملفات: SPXBOT_DATA/mgt_lab/
تشغيل كل دقيقة بعد ظل MGT: python mgt_lab.py [--force] [--no-send]
"""
import json
import math
import os
import random
import sys
from datetime import date, datetime, timedelta

import pandas as pd

import gamma_gate as gg
import market_calendar as mc
import mgt_shadow as ms
import smc
import vpflow as vf

NY = ms.NY
DIR = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "mgt_lab")
STATE, TRADES, GENS, AFTER = (os.path.join(DIR, f) for f in ("state.json", "trades.csv", "generations.md", "after_exit.csv"))
GRID = {"score": [2, 3, 4], "adx": [10, 15, 20, 25], "price": [1.5, 2.5, 3.5, 5.0, 7.0], "stop": [0.3, 0.4, 0.5, 0.6],
        "exit": ["tp30", "tp50", "tp100", "tp200", "half", "late", "late_half"], "ladder": [5, 10, 15], "cap": [3, 6, 12],
        "sess": ["both", "rth"], "trig": ["mml", "any"]}
CONTROL = {"score": 3, "adx": 15, "price": 3.5, "stop": 0.5, "exit": "tp50", "ladder": 5, "cap": 12, "sess": "both", "trig": "mml"}
N_VAR, KEEP, WINDOW, MIN_TRADES = 12, 6, 5, 3
CLOSE_AT = ms.dtime(15, 55)


# ====================== النسخ والتطور (دوال صافية) ======================
def random_params(rng):
    return {k: rng.choice(v) for k, v in GRID.items()}


def mutate(p, rng, n=None):
    q = dict(p)
    for k in rng.sample(list(GRID), n or rng.choice([1, 2])):
        opts = [v for v in GRID[k] if v != q[k]]
        q[k] = rng.choice(opts)
    return q


def ensure_exits(st, exits=("late", "late_half")):
    """تبقى نسخة لكل خيار خروج مراقَب: يُخصَّص من أحدث نسخة بلا صفقات، والضابطة لا تتغير."""
    for x in exits:
        if any(v["params"]["exit"] == x for v in st["variants"]):
            continue
        free = [v for v in st["variants"] if not v.get("control") and not v["open"] and not v["closed"]
                and v["params"]["exit"] not in exits]
        if free:
            free[-1]["params"]["exit"] = x


def initial_variants(day, seed=7):
    rng = random.Random(seed)
    vs = [{"vid": "v0", "born": day, "params": dict(CONTROL), "open": [], "closed": [], "control": True}]
    for i in range(1, N_VAR):
        p = mutate(CONTROL, rng, 2) if i <= 6 else random_params(rng)
        vs.append({"vid": f"v{i}", "born": day, "params": p, "open": [], "closed": []})
    return vs


def score(v, days):
    cl = [c for c in v["closed"] if c["tdate"] in days]
    return sum(c["usd"] for c in cl), len(cl)


def _span(e):
    """(وقت الدخول، وقت الخروج) لعقد؛ المفتوح خروجه لا نهائي."""
    a = datetime.fromisoformat(e["t"])
    if not e.get("exit_t"):
        return a, datetime.max.replace(tzinfo=a.tzinfo)
    h, m = map(int, e["exit_t"].split(":"))
    b = a.replace(hour=h, minute=m)
    return a, (b if b >= a else b + timedelta(days=1))


def day_capital(v, day):
    """أعلى رأس مال كان مدفوعاً في عقود مفتوحة معاً في اليوم (سعر الشراء × 100)."""
    ev = []
    for e in v["open"] + v["closed"]:
        if e.get("tdate") != day or not e.get("t") or e.get("entry") is None:
            continue
        a, b = _span(e)
        ev += [(a, 0, e["entry"] * 100), (b, -1, -e["entry"] * 100)]
    cur = peak = 0.0
    for _, _, x in sorted(ev, key=lambda z: (z[0], z[1])):
        cur += x
        peak = max(peak, cur)
    return peak


def day_line(v, day):
    """نتيجة اليوم وحده: الصافي وعدد الصفقات ورأس المال المطلوب."""
    s, n = score(v, [day])
    cap = day_capital(v, day)
    if not n and not cap:
        return "لا صفقات اليوم"
    return f"اليوم {s:+,.0f}$ في {n} صفقة · رأس المال المطلوب {cap:,.0f}$"


def evolve(st, day, rng):
    """يرتّب ويستبدل الأسوأ. يرجع نص ما حدث."""
    tds = sorted({c["tdate"] for v in st["variants"] for c in v["closed"]})[-WINDOW:]
    ranked = sorted(st["variants"], key=lambda v: score(v, tds)[0], reverse=True)
    repl = [v for v in ranked if not v.get("control") and score(v, tds)[1] >= MIN_TRADES]
    n_out = max(0, min(len(repl) - KEEP, N_VAR - KEEP)) if len(repl) > KEEP else len(repl) // 2
    losers = repl[::-1][:n_out]
    parents = [v for v in ranked if v not in losers and not v.get("control")][:3] or [ranked[0]]
    st["gen"] = st.get("gen", 1) + 1
    changes = []
    lines = [f"## الجيل {st['gen']} ({day})", "الترتيب (آخر 5 أيام عقود):"]
    for v in ranked:
        s, n = score(v, tds)
        lines.append(f"- {v['vid']}{' (ضابطة)' if v.get('control') else ''}: {s:+,.0f}$ في {n} صفقة | {fmt(v['params'])}")
    for i, lo in enumerate(losers):
        par = parents[i % len(parents)]
        newp = random_params(rng) if i == len(losers) - 1 else mutate(par["params"], rng)
        lines.append(f"- استُبدلت {lo['vid']} ({score(lo, tds)[0]:+,.0f}$) ← {'عشوائية' if i == len(losers) - 1 else 'طفرة من ' + par['vid']}: {fmt(newp)}")
        changes.append({"old": lo["vid"], "parent": None if i == len(losers) - 1 else par["vid"]})
        lo.update(params=newp, born=day, open=[], closed=[], vid=f"{lo['vid'].split('g')[0]}g{st['gen']}")
    st["last_changes"] = changes
    if not losers:
        lines.append("- لا استبدال بعد (النسخ لم تبلغ 3 صفقات).")
    return "\n".join(lines)


def fmt(p):
    return (f"عتبة {p['score']} · ADX≥{p['adx']} · عقد {p['price']}$ · وقف {int(p['stop'] * 100)}% · خروج {p['exit']} · "
            f"سلّم {p['ladder']}ن×{p['cap']} · {'ليلي+رسمي' if p['sess'] == 'both' else 'رسمي'} · زناد {p['trig']}")


def plain(p):
    """إعدادات النسخة بكلمات مفهومة لرسالة تيليجرام."""
    out = {"half": "بيع نصف العقد عند +100% والباقي بوقف متحرك", "late": "رفع الوقف بمراحل متأخرة",
           "late_half": "بيع النصف عند +100% ورفع الوقف بمراحل متأخرة"}.get(p["exit"]) or f"هدف +{p['exit'][2:]}%"
    return (f"عقد بسعر {p['price']:g}$ · {out} · وقف {int(p['stop'] * 100)}%\n"
            f"   {'الجلسة الرسمية فقط' if p['sess'] != 'both' else 'ليلاً ونهاراً'} · تدخل بـ{p['score']} أصوات · "
            f"{'عند خطوط Murrey' if p['trig'] == 'mml' else 'دون انتظار خط'} · تضيف عقداً كل {p['ladder']} نقاط حتى {p['cap']}")


def side_for(p, total, adx_v):
    if adx_v != adx_v or adx_v < p["adx"]:
        return None
    return "CALL" if total >= p["score"] else ("PUT" if total <= -p["score"] else None)


def pick(chain, side, S, price):
    ok = [r for r in chain if r["side"] == side and 0.8 * price <= r["ask"] <= 1.2 * price and
          ((side == "CALL" and r["strike"] > S) or (side == "PUT" and r["strike"] < S))]
    return min(ok, key=lambda r: abs(r["ask"] - price)) if ok else None


def can_add(v, side, S, tdate):
    p = v["params"]
    if p.get("sit") and not p.get("copy") and any(e["tdate"] == tdate and e.get("usd", 0) < 0 for e in v["closed"]):
        return False                               # V9.2 (H-V9SIT): لا دخول بعد أول خسارة في اليوم
    mine = [e for e in v["open"] + v["closed"] if e["side"] == side and e["tdate"] == tdate]
    if len(mine) >= min(p["cap"], p.get("side_cap") or p["cap"]):     # V9.2 (H-V9CAP): سقف الجهة يومياً
        return False
    if not mine:
        return True
    last = max(mine, key=lambda e: e["t"])
    return (S - last["S"]) * (1 if side == "CALL" else -1) >= p["ladder"]


def trail_level(p, E, peak):
    """V9.1 (15/12/2026، قرار المستخدم؛ صيغة أ من H-V9TRAIL): الوقف المرفوع كنسبة من الدخول، أو None.
    +30% ← سعر الدخول؛ +50% ← +20%؛ ثم كل +25% إضافية يرتفع الوقف 25%. الوقف لا ينزل لأن peak لا ينزل."""
    if p.get("trail") != "A" or not E:
        return None
    g = peak / E - 1
    if g >= 0.5:
        return 1.2 + 0.25 * math.floor((g - 0.5) / 0.25 + 1e-9)
    return 1.0 if g >= 0.3 else None


def manage(e, p, bid, now):
    """قواعد خروج النسخة على مركز واحد (وحدة = عقد). يرجع (مغلق؟، سبب)."""
    E = e["entry"]
    e["peak"] = max(e.get("peak", E), bid)
    expiry = now.date().isoformat() >= e["tdate"] and now.time() >= CLOSE_AT
    if p["exit"] == "half" and e.get("half"):
        e["trail"] = max(e.get("trail", bid), bid)
        if bid <= e["trail"] * 0.5 or expiry:
            e["usd"] = round(e["half_usd"] + 0.5 * (bid - E) * 100, 2)
            return True, "متحرك" if not expiry else "انتهاء"
        return False, ""
    if p["exit"] in ("late", "late_half"):
        return manage_late(e, p, bid, expiry)
    if bid <= E * (1 - p["stop"]):
        e["usd"] = round((bid - E) * 100, 2)
        return True, "وقف"
    if p.get("be") and bid <= E and e["peak"] >= E * (1 + p["be"]):      # H-V9BE: الوقف المرفوع إلى الدخول
        e["usd"] = round((bid - E) * 100, 2)
        return True, "وقف مرفوع"
    lvl = trail_level(p, E, e["peak"])
    if lvl is not None:
        e["sl_px"] = round(E * lvl, 2)
        if bid <= E * lvl:                                               # V9.1: الوقف المتحرك بدرجات
            e["usd"] = round((bid - E) * 100, 2)
            return True, "وقف مرفوع"
    if p["exit"] == "half" and bid >= 2 * E:
        e["half"], e["half_usd"], e["trail"] = True, 0.5 * (bid - E) * 100, bid
        return False, ""
    if p["exit"].startswith("tp") and bid >= E * (1 + int(p["exit"][2:]) / 100):
        e["usd"] = round((bid - E) * 100, 2)
        return True, "هدف"
    if expiry:
        e["usd"] = round((bid - E) * 100, 2)
        return True, "انتهاء"
    return False, ""


LV_GAP, LV_TOUCH, LV_BREAK = 5.0, 1.0, 2.0      # H-V93 حياً (s0G)


def lq_spot_spx():
    import live_quotes as lq
    return lq.spot("SPX")[0]


def gamma_levels(lv):
    """مستويات خريطة الجاما مرتبة: الدعوم والمقاومات والجداران والمحور وخط التحول."""
    if not lv:
        return []
    xs = list(lv.get("res") or []) + list(lv.get("sup") or []) + [lv.get(k) for k in ("call_wall", "put_wall", "pivot", "flip")]
    return sorted({float(x) for x in xs if x})


def level_step(e, S, levels, bucket):
    """H-V93 (s0G): إدارة بمستويات الخريطة. يُستدعى كل تشغيل بسعر SPX؛ القرار عند تغيّر شمعة 5د (bucket).
    عند لمس المستوى التالي: إغلاق متجاوز له بنقطتين = اختراق (أرضية وهدف تالٍ)، وإلا رفض فيخرج. بعد الاختراق: عودة خلف الأرضية = خروج.
    يرجع (أغلق؟، السبب). منطق صافٍ."""
    if S is None:
        return False, ""
    k = 1 if e["side"] == "CALL" else -1
    if "lv" not in e:
        ahead = [x for x in levels if k * (x - S) >= LV_GAP]
        e["lv"] = (min(ahead) if k > 0 else max(ahead)) if ahead else None
        e["lv_bar"] = bucket
    lv, fl = e.get("lv"), e.get("lv_floor")
    if lv is not None and k * (S - lv) >= -LV_TOUCH:
        e["lv_touch"] = True
    if bucket == e.get("lv_bar"):
        return False, ""
    e["lv_bar"] = bucket
    if fl is not None and k * (S - fl) < 0:
        return True, "عودة خلف المستوى"
    if lv is not None and e.get("lv_touch"):
        if k * (S - lv) >= LV_BREAK:
            ahead = [x for x in levels if k * (x - lv) >= LV_GAP]
            e["lv_floor"], e["lv"], e["lv_touch"] = lv, ((min(ahead) if k > 0 else max(ahead)) if ahead else None), False
        else:
            return True, "رفض عند المستوى"
    return False, ""


def manage_late(e, p, bid, expiry):
    """المراحل المتأخرة (H-STOPSTAGES): +100% ← الدخول، +200% ← +50%، +300% ← 60% من القمة؛ ويرتفع الوقف بعد فحصه."""
    E = e["entry"]
    held = 0.5 if e.get("half") else 1.0
    sl = e.get("sl", E * (1 - p["stop"]))
    if bid <= sl or expiry:
        e["usd"] = round(e.get("half_usd", 0) + held * (bid - E) * 100, 2)
        return True, "انتهاء" if bid > sl else "وقف مرحلي"
    if p["exit"] == "late_half" and not e.get("half") and bid >= 2 * E:
        e["half"], e["half_usd"] = True, 0.5 * (bid - E) * 100
    g = e["peak"] / E - 1
    if g >= 1:
        sl = max(sl, E)
    if g >= 2:
        sl = max(sl, 1.5 * E)
    if g >= 3:
        sl = max(sl, 0.6 * e["peak"])
    e["sl"] = sl
    return False, ""


def track_after(st, qs, now):
    """أعلى عرض بلغه عقد كل صفقة مغلقة بعد خروجها. قياس فقط."""
    for v in all_variants(st):
        for c in v["closed"]:
            q = qs.get(c.get("symbol"))
            if q and "exit_px" in c and q["bid"] > c.get("after_hi", 0):
                c["after_hi"], c["after_hi_t"] = q["bid"], now.strftime("%H:%M")


def tracked_symbols(st, day):
    return {c["symbol"] for v in all_variants(st) for c in v["closed"] if "exit_px" in c and c["tdate"] >= day}


def after_rows(st, day):
    return [{"vid": v["vid"], "tdate": c["tdate"], "t": c["t"], "side": c["side"], "strike": c["strike"], "entry": c["entry"],
             "exit": c["exit_px"], "exit_t": c.get("exit_t"), "after_hi": c.get("after_hi"), "after_hi_t": c.get("after_hi_t"), "usd": c["usd"]}
            for v in all_variants(st) for c in v["closed"] if c["tdate"] == day and "exit_px" in c]


def left_text(v, day):
    """متوسط ما بلغه العقد فوق سعر البيع بعد الخروج، لعقد واحد."""
    x = [(c["after_hi"] - c["exit_px"]) * 100 for c in v["closed"] if c["tdate"] == day and "exit_px" in c and c.get("after_hi")]
    return f"\n   بعد الخروج بلغت عقودها أعلى من سعر بيعها بمتوسط {sum(x) / len(x):+,.0f}$ للعقد" if x else ""


# ====================== استراتيجية «استمرار الترند بعد التصحيح» (H-TRENDPB) ======================
# نسخ ثابتة لا تدخل التطور: كل نسخة تضيف شيئاً واحداً على سابقتها (التسجيل في CLAUDE.md 13/11/2026).
V9 = {"score": 4, "adx": 15, "price": 5.0, "stop": 0.6, "exit": "tp100", "ladder": 10, "cap": 12, "sess": "rth", "trig": "any"}
STRAT = [("s0", 0), ("s1", 1), ("s2", 2), ("s3", 3), ("s0b", 0), ("s0f", 0), ("s0v", 0), ("s0q", 0), ("s0j", 0), ("s0x", 0), ("s0h", 0), ("s0d", 0), ("s0r", 0), ("s0k", 0), ("s0p", 0), ("s0w", 0), ("s0i", 0), ("s0e", 0), ("s0o", 0), ("s0L", 0), ("s0G", 0), ("s0N", 0)]   # المستوى: 1 خروج الهيكل، 2 فلتر اليوم، 3 دخول الهيكل
STRAT_NAMES = {"s0": "v9 مجمّدة", "s1": "+ خروج يتبع الهيكل", "s2": "+ فلتر نوع اليوم", "s3": "+ دخول الهيكل (MSS ثم FVG)",
               "s0b": "v7g7 مجمّدة (سلّم 5ن×6)", "s0f": "v9 + الانقلاب (إغلاق ثم عكس)",
               "s0v": "v9 + VWAP مُصلَح + الارتداد السريع", "s0q": "v9 على فريمي الدقيقة و5د",
               "s0j": "v9 + ADX صاعد + 3 وقوف لليوم",
               "s0x": "v9 + حماية J + خروج نصفي متحرك", "s0h": "v9 + خروج نصفي متحرك", "s0d": "v9 + ميل اليوم + لا دخول قبل 09:45", "s0r": "داخل النطاق (أطراف الصندوق)", "s0k": "كسر النطاق ثم إعادة الاختبار",
               "s0p": "v9 + دخول الارتداد ولا إضافات في أيام الضيق",
               "s0w": "الصندوق الصغير — مع جهة الكسر",
               "s0i": "عكس v9 في أيام الضيق",
               "s0e": "v9 + رفع الوقف إلى الدخول عند +30%",
               "s0o": "v9 القديمة: وقف ثابت −60% (مرجع V9.1)",
               "s0L": "V9.1 تتوقف بعد أول خسارة في اليوم", "s0G": "V9.2 تخرج عند رفض مستوى خريطة الجاما",
               "s0N": "V9.2 بلا بوابة الجاما (مرجع V9.4)"}
STRAT_PARAMS = {"s0b": {"ladder": 5, "cap": 6},                    # s0b (24/11/2026): v7g7 بالقيد الشرعي، CLAUDE.md
                "s0f": {"flip": True},                             # s0f (25/11/2026): H-FLIP، CLAUDE.md
                "s0v": {"vwap": True, "fastrev": True},            # s0v (30/11/2026): H-FASTREV، CLAUDE.md
                "s0q": {"fast": True, "score": 3},                 # s0q (1/12/2026): H-FASTTF، CLAUDE.md
                "s0j": {"adx": 20, "adx_up": True, "day_stops": 3},   # s0j (1/12/2026): حماية J، CLAUDE.md
                "s0x": {"adx": 20, "adx_up": True, "day_stops": 3, "exit": "half"},   # s0x (1/12/2026)، CLAUDE.md
                "s0h": {"exit": "half"},                           # s0h (1/12/2026): خروج v4g14 وحده، CLAUDE.md
                "s0d": {"daybias": 3, "not_before": "09:45"},      # s0d (4/12/2026): H-DAYBIAS9، CLAUDE.md
                "s0r": {"box": "inside"},                          # s0r (4/12/2026): H-RANGEBOX، CLAUDE.md
                "s0k": {"box": "break"},                           # s0k (4/12/2026): H-RANGEBOX، CLAUDE.md
                "s0p": {"pull": True},                             # s0p (8/12/2026): H-V9PULL، CLAUDE.md
                "s0w": {"box": "inside_dir", "box_min_w": 12.0},   # s0w (8/12/2026): H-BOXDIR، CLAUDE.md
                "s0i": {"invert": True},                           # s0i (10/12/2026): H-V9FLIP، CLAUDE.md
                "s0e": {"copy": True, "be": 0.3},                  # s0e (10/12/2026): H-V9BE، CLAUDE.md
                "s0o": {"copy": True, "trail": None},              # s0o (15/12/2026): V9 قبل V9.1 مرجعاً، CLAUDE.md
                "s0L": {"copy": True, "sit": True, "trail": "A"},
                "s0G": {"copy": True, "trail": "A", "levels": "gamma"},
                "s0N": {"trail": "A", "side_cap": 3, "sit": True}}   # s0N (27/12/2026): V9.2 مستقلة بلا بوابة الجاما، مرجع V9.4 (H-GGATE)  # s0G (15/12/2026): H-V93 حياً، CLAUDE.md  # s0L (15/12/2026): H-V9SIT، CLAUDE.md
V92 = {"side_cap": 3, "sit": True}   # V9.2 (15/12/2026، قرار المستخدم «طبّق V9.2 الآن»): 3 صفقات لكل جهة يومياً، ولا دخول بعد أول خسارة
V94 = {"ggate": True}   # V9.4 (27/12/2026، قرار المستخدم «ابدأ»): بوابة الجاما H-GGATE على s0 (والمرآتان تتبعان دخوله). اسم V9.3 محجوز لظل s0G
V91_TRAIL = "A"      # V9.1 (15/12/2026، قرار المستخدم): الوقف المتحرك بدرجات على s0 ومرآتيها
RETIRED = {"s0c"}   # H-CHOP أُلغي قبل أن يتداول (1/12/2026)
S_FIRST, S_LAST, S_FORCE = ms.dtime(10, 0), ms.dtime(14, 30), ms.dtime(15, 45)
S3_CAP, SMC_N = 3, 3


def strat_variants(day):
    return [{"vid": vid, "born": day, "level": lvl, "pinned": True, "open": [], "closed": [],
             "params": {**V9, "exit": "struct" if lvl >= 1 else "tp100", **STRAT_PARAMS.get(vid, {})}} for vid, lvl in STRAT]


def ensure_strat(st, day):
    """يضيف النسخ الثابتة الجديدة إلى حالة قديمة دون لمس الموجودة."""
    st["strat"] = [v for v in st["strat"] if v["vid"] not in RETIRED or v["closed"] or v["open"]]
    have = {v["vid"] for v in st["strat"]}
    st["strat"] += [v for v in strat_variants(day) if v["vid"] not in have]
    for v in st["strat"]:                          # V9.1: يُضاف للحالة المحفوظة مرة واحدة، دون تصفير العدّ
        if v["vid"] == "s0" and "params" in v and "trail" not in v["params"]:
            v["params"]["trail"], v["params"]["v91_from"] = V91_TRAIL, day
        if v["vid"] == "s0" and "params" in v and "side_cap" not in v["params"]:
            v["params"].update(V92, v92_from=day)
        if v["vid"] == "s0" and "params" in v and "ggate" not in v["params"]:
            v["params"].update(V94, v94_from=day)
    st.pop("chop_hist", None)


# ====================== مرآة s0 على SPY وNDXP (H-V9LIVE، CLAUDE.md 24/11/2026) ======================
MIRROR = [("m_spy", "SPY", "SPY", "SPY"), ("m_ndx", "NDX", "NDXP", "NDX")]   # (vid، الأصل للسلسلة، الجذر، رمز السعر)


def mirror_variants(day):
    return [{"vid": vid, "born": day, "under": u, "root": r, "spot": sp, "pinned": True, "open": [], "closed": [],
             "params": {**V9, "trail": V91_TRAIL, **V92}} for vid, u, r, sp in MIRROR]


def pick_delta(chain, side, S, delta):
    """عقد خارج المال في الجهة بدلتا أقرب إلى delta، وعرضه > 0."""
    ok = [r for r in chain if r.get("side") == side and r["bid"] > 0 and r["ask"] > 0 and
          ((side == "CALL" and r["strike"] > S) or (side == "PUT" and r["strike"] < S))]
    return min(ok, key=lambda r: abs(abs(r["delta"]) - abs(delta))) if ok and delta else None


def open_mirrors(st, e0, now, chain_fn=None, spot_fn=None):
    """تفتح المرآتان عقداً في جهة دخول s0 ولحظته. ترجع عدد ما فُتح."""
    if chain_fn is None:
        chain_fn = lambda d, S, u, r: ms.chain(d, S, u, r)  # noqa: E731
    if spot_fn is None:
        import live_quotes as lq
        spot_fn = lambda s: lq.spot(s)[0]  # noqa: E731
    n = 0
    for v in st.get("mirror", []):
        try:
            S = spot_fn(v["spot"])
            k = pick_delta(chain_fn(date.fromisoformat(e0["tdate"]), S, v["under"], v["root"]), e0["side"], S,
                           e0.get("delta")) if S else None
        except Exception as ex:  # noqa: BLE001
            print("مرآة", v["vid"], ex)
            k = None
        if not k:
            continue
        v["open"].append({"t": e0["t"], "sess": e0["sess"], "tdate": e0["tdate"], "side": e0["side"], "strike": k["strike"],
                          "symbol": k["symbol"], "entry": k["ask"], "S": round(S, 2), "score": e0["score"], "adx": e0["adx"],
                          "trigger": e0["trigger"], "peak": k["ask"], "delta": k["delta"], "parent": e0["t"]})
        print("دخول", v["vid"], e0["side"], k["strike"], k["ask"])
        n += 1
    return n


def mirror_text(st, day):
    L = ["", "🪞 **مرآة v9 (SPY وNDXP):**"]
    for v in st.get("mirror", []):
        L.append(f"- {v['root']}: {day_line(v, day)}")
    return "\n".join(L)


def all_variants(st):
    return st["variants"] + st.get("strat", []) + st.get("vp", []) + st.get("mirror", [])


def manage_struct(e, p, bid, now, broken=False):
    """خروج s1–s3: وقف كامل قبل +100%؛ عنده بيع النصف ووقف الباقي على الدخول ثم مراحل؛ والباقي يخرج بكسر الهيكل أو 15:45."""
    E = e["entry"]
    e["peak"] = max(e.get("peak", E), bid)
    force = now.date().isoformat() >= e["tdate"] and now.time() >= S_FORCE
    if not e.get("half"):
        if bid <= E * (1 - p["stop"]):
            e["usd"] = round((bid - E) * 100, 2)
            return True, "وقف"
        if bid >= 2 * E:
            e["half"], e["half_usd"], e["sl"] = True, 0.5 * (bid - E) * 100, E
            return False, ""
        if force:
            e["usd"] = round((bid - E) * 100, 2)
            return True, "وقت"
        return False, ""
    sl = e.get("sl", E)
    why = "وقف مرحلي" if bid <= sl else ("كسر الهيكل" if broken else ("وقت" if force else ""))
    if why:
        e["usd"] = round(e["half_usd"] + 0.5 * (bid - E) * 100, 2)
        return True, why
    g = e["peak"] / E - 1
    sl = max(sl, E)
    if g >= 2:
        sl = max(sl, 1.5 * E)
    if g >= 3:
        sl = max(sl, 0.6 * e["peak"])
    e["sl"] = sl
    return False, ""


def _ohlc(df):
    return df.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close"})


def strat_ctx(m1, now):
    """هيكل 5د للجلسة الرسمية وهيكل الساعة ونطاق الافتتاح، من شموع مكتملة فقط."""
    m5 = ms.resample(m1, "5min")
    m5 = m5[m5.index + pd.Timedelta(minutes=5) <= now]
    rth = m5[(m5.index >= datetime.combine(now.date(), ms.RTH_START, NY)) & (m5.index.date == now.date())]
    h1 = ms.resample(m1, "60min")
    h1 = h1[h1.index + pd.Timedelta(minutes=60) <= now]
    st5 = smc.analyze(_ohlc(rth), n=SMC_N) if len(rth) >= 2 * SMC_N + 1 else None
    sth = smc.analyze(_ohlc(h1), n=SMC_N) if len(h1) >= 2 * SMC_N + 1 else None
    orng = rth[rth.index < datetime.combine(now.date(), S_FIRST, NY)]
    return {"m5": rth, "st5": st5, "h1_trend": sth["trend"] if sth else None,
            "or": (float(orng["h"].max()), float(orng["l"].min())) if len(orng) == 6 else None}


def structure_broken(ctx, side, since):
    """هل أغلقت شمعة 5د بعد `since` خلف المستوى المحمي ضد الجهة (MSS أو BOS معاكس)؟"""
    st5 = ctx and ctx.get("st5")
    if not st5:
        return False
    against = "down" if side == "CALL" else "up"
    t0 = pd.Timestamp(since)
    return any(ev["dir"] == against and pd.Timestamp(ev["t"]) + pd.Timedelta(minutes=5) > t0 for ev in st5["events"])


def chop_day(ctx):
    """يوم تذبذب: إغلاقات 5د بعد 10:00 تجاوزت قمة نطاق الافتتاح وقاعه كليهما."""
    if not ctx.get("or"):
        return False
    hi, lo = ctx["or"]
    after = ctx["m5"][[t >= S_FIRST for t in ctx["m5"].index.time]]["c"]
    return bool((after > hi).any() and (after < lo).any())


def near_event(now):
    import macro_events as me
    name = me.EVENTS.get(now.date().isoformat())
    if not name:
        return False
    hh, mm = map(int, me.time_of(name).split(":"))
    at = datetime.combine(now.date(), ms.dtime(hh, mm), NY)
    return at - timedelta(hours=1) <= now <= at + timedelta(minutes=15)


def day_ok(ctx, now):
    """فلتر نوع اليوم (s2، s3): النافذة الزمنية، لا تذبذب، بعيداً عن الأخبار."""
    return S_FIRST <= now.time() <= S_LAST and not chop_day(ctx) and not near_event(now)


def smc_setup(ctx, side, total, adx_v, p):
    """إعداد s3 على آخر شمعة 5د مكتملة، أو None: الساعة مع الجهة، آخر كسر معها ترك FVG، لمسة قوية الآن، خصم/غلاء، أصوات ≥4."""
    st5, d = ctx.get("st5"), ("up" if side == "CALL" else "down")
    if not st5 or ctx.get("h1_trend") != d or side_for(p, total, adx_v) != side or not st5["events"]:
        return None
    ev = st5["events"][-1]
    if ev["dir"] != d or not ev["fvg"]:
        return None
    last = st5["N"] - 1
    f = next((f for f in st5["fvgs"] if f["dir"] == d and ev["origin"] < f["i"] <= ev["i"]
              and f.get("touch_i") == last and f["touch"] == "strong"), None)
    zone = (st5.get("pd") or {}).get("zone")
    if not f or zone != ("discount" if d == "up" else "premium"):
        return None
    return {"key": f"{ctx['m5'].index[ev['i']].isoformat()}|{f['i']}", "kind": ev["kind"], "ce": round(f["ce"], 2)}


FLOW_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spx_flow_log.csv")
_gate_seen = set()


def gate_block(side, now, path=None):
    """H-GGATE (V9.4): سبب منع الدخول من قراءة الجاما الحالية أو None؛ يطبع السبب مرة لكل (دقيقة، جهة)."""
    why = gg.blocked_now(side, now, path or FLOW_LOG)
    k = (now.strftime("%Y-%m-%d %H:%M"), side)
    if why and k not in _gate_seen:
        _gate_seen.add(k)
        print("بوابة الجاما تمنع", side, why)
    return why


def strat_wants(v, ctx, now, side, total, adx_v, S, tdate, new_bar):
    """هل تدخل النسخة الثابتة الآن في هذه الجهة؟ يرجع (نعم/لا، الزناد، الإعداد)."""
    p, lvl = v["params"], v["level"]
    if any(e["side"] != side for e in v["open"]):                  # اتجاه واحد (الشرط الشرعي)
        return False, None, None
    if p.get("ggate") and gate_block(side, now):                  # V9.4: بوابة الجاما
        return False, None, None
    if lvl >= 2 and not day_ok(ctx, now):
        return False, None, None
    if lvl == 3:
        today = [e for e in v["open"] + v["closed"] if e["tdate"] == tdate]
        if not new_bar or len(today) >= S3_CAP:
            return False, None, None
        su = smc_setup(ctx, side, total, adx_v, p)
        if not su or any(e.get("setup") == su["key"] for e in today):
            return False, None, None
        return True, su["kind"], su
    if side_for(p, total, adx_v) != side or not can_add(v, side, S, tdate):
        return False, None, None
    has = any(e["side"] == side and e["tdate"] == tdate for e in v["open"] + v["closed"])
    return bool(new_bar or has), ("ladder" if has else "any"), None


def flip_close(v, total, adx_v, new_bar, qs, now):
    """H-FLIP: عند شمعة جديدة وشرط v9 للجهة المعاكسة تُغلق كل العقود المفتوحة بسعر العرض. يرجع عدد ما أُغلق."""
    if not v["params"].get("flip") or not new_bar or not v["open"]:
        return 0
    sd = side_for(v["params"], total, adx_v)
    if not sd or all(e["side"] == sd for e in v["open"]) or any(not qs.get(e["symbol"]) for e in v["open"]):
        return 0
    n = 0
    for e in v["open"]:
        bid = qs[e["symbol"]]["bid"]
        e["peak"] = max(e.get("peak", e["entry"]), bid)
        e["usd"] = round((bid - e["entry"]) * 100, 2)
        e["exit_px"], e["exit_t"], e["flip"] = bid, now.strftime("%H:%M"), True
        v["closed"].append(e)
        log_trade(v, e, "انقلاب")
        n += 1
    v["open"] = []
    print("انقلاب", v["vid"], "أُغلق", n, "←", sd)
    return n


def _sgn(x):
    return (x > 0) - (x < 0)


def spy_vwap(now):
    """H-FASTREV: VWAP جلسة SPY من شموع دقيقة Alpaca IEX: (vwap، آخر إغلاق) أو None إن تعذّر."""
    try:
        import urllib.parse
        from zoneinfo import ZoneInfo
        import live_quotes as lq
        start = datetime.combine(now.date(), ms.RTH_START, NY).astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z")
        q = urllib.parse.urlencode({"timeframe": "1Min", "start": start, "feed": "iex", "limit": 1000, "adjustment": "raw"})
        rows = lq._get(f"{lq.DATA}/v2/stocks/SPY/bars?{q}").get("bars") or []
        vol = sum(float(r["v"]) for r in rows)
        if not rows or vol <= 0:
            return None
        return sum(float(r.get("vw") or r["c"]) * float(r["v"]) for r in rows) / vol, float(rows[-1]["c"])
    except Exception as e:  # noqa: BLE001
        print("VWAP SPY:", type(e).__name__)
        return None


def vwap_total(total, det, S, so, vw_spy):
    """مجموع الأصوات بصوت جلسة مُصلَح: الافتتاح + VWAP SPY محوّلاً إلى SPX بنسبة السعرين الآن."""
    if not vw_spy or not so or not vw_spy[1]:
        return total
    vw = vw_spy[0] * S / vw_spy[1]
    return total - det.get("session", 0) + _sgn(_sgn(S - so) + _sgn(S - vw))


def fast_total(det):
    """H-FASTTF: مجموع الأصوات بلا الفريمات البطيئة: M1 + M5 + الجلسة + ضغط الحجم + التدفق (من 5)."""
    return sum(int(det.get(k) or 0) for k in ("M1", "M5", "session", "pressure", "flow"))


def fast_agree(det, side):
    """H-FASTTF: فريما الدقيقة و5د كلاهما في جهة الدخول."""
    d = 1 if side == "CALL" else -1
    return det.get("M1") == d and det.get("M5") == d


NOCHASE_VIDS, NOCHASE_PTS, NOCHASE_MIN = {"s0", "s0p", "s0N"}, 25.0, 20   # H-NOCHASE9 (2/12/2026، قرار المستخدم): على V9 الحية


def chase_block(v, m1, now, side):
    """H-NOCHASE9: لا دخول ولا إضافة في جهة تحرك فيها السعر ≥ 25 نقطة في آخر 20 دقيقة. يرجع الحركة إن مُنع، وإلا None."""
    if v["vid"] not in NOCHASE_VIDS or m1 is None or len(m1) < 2:
        return None
    c = m1["c"]
    past = c[c.index <= now - pd.Timedelta(minutes=NOCHASE_MIN)]
    if past.empty:
        return None
    mv = (float(c.iloc[-1]) - float(past.iloc[-1])) * (1 if side == "CALL" else -1)
    return round(mv, 1) if mv >= NOCHASE_PTS else None


def fastrev_block(v, det, side):
    """H-FASTREV: لا إضافة ولا دخول في جهة مفتوحة إذا كان M1 وM5 كلاهما ضدها."""
    if not v["params"].get("fastrev"):
        return False
    d = 1 if side == "CALL" else -1
    return any(e["side"] == side for e in v["open"]) and det.get("M1") == -d and det.get("M5") == -d


# ====================== H-V9PULL (s0p) ======================
PULL_LATE, PULL_PTS, PULL_WAIT = 0.8, 10.0, 30


def narrow_day(st, tdate, ranges=None):
    """«وضع تذبذب» لليوم: متوسط مدى آخر 3 جلسات < وسيط آخر 20 (يومي ^GSPC). يُحسب مرة لليوم ويُحفظ؛ عند التعذر False (s0 كما هي)."""
    cache = st.setdefault("narrow", {})
    if tdate in cache:
        return cache[tdate]
    try:
        if ranges is None:
            import yfinance as yf
            d = yf.Ticker("^GSPC").history(period="3mo", interval="1d")
            d.index = [x.date().isoformat() for x in d.index]
            ranges = (d.High - d.Low)
        r = ranges[ranges.index < tdate]
        val = bool(len(r) >= 20 and r.iloc[-3:].mean() < r.iloc[-20:].median())
    except Exception as e:  # noqa: BLE001
        print("علامة الضيق:", e)
        return False
    st["narrow"] = {k: v for k, v in cache.items() if k >= tdate[:7]} | {tdate: val}
    return val


INVERT_START = "2026-12-10"      # بقرار المستخدم: من اليوم


def open_inverted(st, e0, chain, S):
    """H-V9FLIP (s0i): في يوم الضيق يفتح عكس دخول s0 ولحظته بسعر الطلب. يرجع الدخول أو None. لا يرمي: v9 الحية لا تتأثر."""
    try:
        v = next((x for x in st.get("strat", []) if x["params"].get("invert")), None)
        if v is None or e0["tdate"] < INVERT_START or not narrow_day(st, e0["tdate"]):
            return None
        sd = "PUT" if e0["side"] == "CALL" else "CALL"
        if any(e["side"] != sd for e in v["open"]):      # الشرعي: لا جهتان معاً
            return None
        k = pick(chain, sd, S, v["params"]["price"])
        if not k:
            return None
        e = {**{x: e0[x] for x in ("t", "sess", "tdate", "S", "score", "adx")}, "side": sd, "strike": k["strike"], "symbol": k["symbol"],
             "entry": k["ask"], "trigger": "invert", "peak": k["ask"], "delta": k.get("delta")}
        v["open"].append(e)
        print("دخول", v["vid"], sd, k["strike"], k["ask"], "عكس s0")
        return e
    except Exception as x:  # noqa: BLE001
        print("s0i:", type(x).__name__, x)
        return None


def open_copies(st, e0):
    """H-V9BE (s0e): نسخة من دخول s0 بالعقد والسعر نفسيهما؛ الخروج وحده يختلف. خروجها لا يتأخر عن s0، فلا تجتمع جهتان."""
    for v in st.get("strat", []):
        if v["params"].get("copy"):
            if v["params"].get("sit") and any(e["tdate"] == e0["tdate"] and e.get("usd", 0) < 0 for e in v["closed"]):
                continue                           # H-V9SIT: لا نسخ بعد أول خسارة في اليوم
            v["open"].append(dict(e0))


def late_pos(m1, now, S, side):
    """موقع السعر من مدى آخر 60 دقيقة في جهة الإشارة (1 = عند الطرف). None بلا بيانات."""
    if m1 is None or not len(m1):
        return None
    b = m1[(m1.index <= now) & (m1.index > now - pd.Timedelta(minutes=60))]
    if b.empty:
        return None
    lo, hi = float(b["l"].min()), float(b["h"].max())
    p = (S - lo) / (hi - lo) if hi > lo else 0.5
    return p if side == "CALL" else 1 - p


def pull_step(v, now, S, side, wants, pos, tdate):
    """s0p في يوم الضيق. يرجع (ادخل الآن؟، سبب). wants: هل تريد v9 الدخول الآن.
    أول دخول للجهة: إن كان متأخراً تُسجَّل إشارة منتظرة (سعر الإشارة ∓ 10) 30 دقيقة، ويُدخل عند بلوغها. لا إضافات."""
    pend = v.setdefault("pend", {})
    pe = pend.get(side)
    if pe and (pe["tdate"] != tdate or now > datetime.fromisoformat(pe["t"]) + timedelta(minutes=PULL_WAIT)):
        pend.pop(side, None)
        pe = None
    if any(e["side"] == side and e["tdate"] == tdate for e in v["open"] + v["closed"]):
        pend.pop(side, None)
        return False, "إضافة ممنوعة"
    if any(e["side"] != side for e in v["open"]):                       # اتجاه واحد (الشرط الشرعي)
        return False, None
    if pe:
        hit = S <= pe["lim"] if side == "CALL" else S >= pe["lim"]
        if hit:
            pend.pop(side, None)
            return True, "ارتداد"
        return False, None
    if not wants:
        return False, None
    if pos is not None and pos >= PULL_LATE:
        d = 1 if side == "CALL" else -1
        pend[side] = {"t": now.isoformat(timespec="minutes"), "tdate": tdate, "S": round(S, 2), "lim": round(S - d * PULL_PTS, 2)}
        return False, "انتظار ارتداد"
    return True, "any"


def note_adx(st, now, adx_v):
    """يحفظ ADX كل دقيقة (آخر 20 دقيقة) لشرط «ADX صاعد» في s0j."""
    h = [x for x in st.get("adx_hist", []) if datetime.fromisoformat(x[0]) > now - timedelta(minutes=20)]
    if isinstance(adx_v, (int, float)) and adx_v == adx_v and (not h or h[-1][0] != now.isoformat(timespec="minutes")):
        h.append([now.isoformat(timespec="minutes"), round(float(adx_v), 2)])
    st["adx_hist"] = h


def adx_rising(st, now, adx_v, mins=5):
    """ADX الآن أعلى من آخر قيمة محفوظة قبل mins دقائق أو أكثر؛ بلا تاريخ = لا."""
    prev = [a for t, a in st.get("adx_hist", []) if datetime.fromisoformat(t) <= now - timedelta(minutes=mins)]
    return bool(prev) and isinstance(adx_v, (int, float)) and adx_v == adx_v and adx_v > prev[-1]


def j_block(v, st, now, adx_v, tdate):
    """حماية J (s0j): لا دخول إن لم يكن ADX صاعداً، أو بلغت وقوف اليوم الحد."""
    p = v["params"]
    if p.get("adx_up") and not adx_rising(st, now, adx_v):
        return True
    n = p.get("day_stops")
    return bool(n) and sum(1 for e in v["closed"] if e["tdate"] == tdate and e.get("why") == "وقف") >= n


def day_bias(tdate, now, path=None):
    """H-DAYBIAS9: (صعود، هبوط) من آخر صف ok لليوم في live_bars_log وقته ≤ الآن؛ None إن لم يوجد."""
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "live_bars_log.csv")
    try:
        d = pd.read_csv(path, dtype=str, keep_default_na=False)
    except Exception:  # noqa: BLE001
        return None
    if not len(d) or "time" not in d:
        return None
    d = d[d["time"].str.startswith(tdate) & (d.get("status", "ok") == "ok")]
    best = None
    for _, r in d.iterrows():
        try:
            t = datetime.fromisoformat(r["time"])
        except ValueError:
            continue
        if t > now:
            continue
        for b, e in (("bull_live", "bear_live"), ("bull_yahoo", "bear_yahoo")):
            try:
                best = (float(r[b]), float(r[e]))
                break
            except (KeyError, ValueError, TypeError):
                continue
    return best


def bias_block(v, now, side, tdate, bias=None):
    """H-DAYBIAS9 (s0d): لا دخول قبل 09:45، ولا دخول عكس ميل اليوم الواضح (فارق ≥3)، وبلا ميل لا دخول."""
    p = v["params"]
    if not p.get("daybias"):
        return False
    if p.get("not_before") and now.strftime("%H:%M") < p["not_before"]:
        return True
    b = day_bias(tdate, now) if bias is None else bias
    if not b:
        return True
    bull, bear = b
    return (bear - bull >= p["daybias"]) if side == "CALL" else (bull - bear >= p["daybias"])


REGIME_SKIP = {"s0", "s0N", "s0r", "s0k", "s0p", "s0w", "s0i", "s0e"}   # H-REGIME (4/12/2026): v9 الحية مرجع؛ s0r/s0k بمنطق الصندوق (H-RANGEBOX)
BOX_MAX_W, BOX_MIN_W, BOX_MIN_N, BOX_TOUCH, BOX_LOOK, BOX_DAY_CAP = 40.0, 20.0, 8, 4.0, 6, 4


def range_box(m1, now, min_w=BOX_MIN_W):
    """H-RANGEBOX: dict(lo, hi, w, n, status, end) أو None. status: inside / break_up / break_down."""
    sb = m1[m1.index >= datetime.combine(now.date(), ms.RTH_START, NY)]
    if sb.empty:
        return None
    m5 = ms.resample(sb, "5min")
    d5 = m5[m5.index + pd.Timedelta(minutes=5) <= now]
    N = len(d5)
    for m in range(0, BOX_LOOK + 1):
        end = N - m
        if end < BOX_MIN_N:
            break
        lo, hi, k = float(d5["l"].iloc[end - 1]), float(d5["h"].iloc[end - 1]), 1
        for i in range(end - 2, -1, -1):
            nlo, nhi = min(lo, float(d5["l"].iloc[i])), max(hi, float(d5["h"].iloc[i]))
            if nhi - nlo > BOX_MAX_W:
                break
            lo, hi, k = nlo, nhi, k + 1
        found = None
        for s0 in range(end - k, end - BOX_MIN_N + 1):      # أطول صندوق صالح (يقصّ ذيل الاتجاه الداخل إليه)
            seg = d5.iloc[s0:end]
            lo, hi = float(seg["l"].min()), float(seg["h"].max())
            if hi - lo >= min_w and int((seg["l"] <= lo + BOX_TOUCH).sum()) >= 2 and int((seg["h"] >= hi - BOX_TOUCH).sum()) >= 2:
                found = (lo, hi, end - s0)
                break
        if not found:
            continue
        lo, hi, k = found
        w = hi - lo
        box = dict(lo=round(lo, 2), hi=round(hi, 2), w=round(w, 2), n=k, end=d5.index[end - 1].isoformat(), status="inside")
        if m == 0:
            return box
        after = d5["c"].iloc[end:]
        last = float(after.iloc[-1])
        if (after > hi + 1).any() and last >= hi - 2:
            box["status"] = "break_up"
        elif (after < lo - 1).any() and last <= lo + 2:
            box["status"] = "break_down"
        return box
    return None


def note_box_break(v, box, tdate):
    """H-BOXDIR: يحفظ جهة آخر صندوق انكسر اليوم (up/down) وحدّه المكسور."""
    if box and box["status"] in ("break_up", "break_down"):
        up = box["status"] == "break_up"
        v["last_break"] = {"tdate": tdate, "dir": "up" if up else "down", "edge": box["hi"] if up else box["lo"], "end": box["end"]}


def box_wants(v, box, S, side, tdate=None):
    """H-RANGEBOX: هل تدخل s0r/s0k/s0w الآن في الجهة side؟"""
    if not box:
        return False
    lo, hi, w, stt = box["lo"], box["hi"], box["w"], box["status"]
    if v["params"].get("box") == "inside_dir":
        lb = v.get("last_break")
        if not lb or lb["tdate"] != tdate or stt != "inside" or lb["end"] >= box["end"]:
            return False
        if lb["dir"] == "down":
            return side == "PUT" and S >= hi - w / 4
        return side == "CALL" and S <= lo + w / 4
    if v["params"].get("box") == "inside":
        return stt == "inside" and ((side == "CALL" and S <= lo + w / 4) or (side == "PUT" and S >= hi - w / 4))
    if v["params"].get("box") == "break":
        return (stt == "break_up" and side == "CALL" and hi - 2 <= S <= hi + 5) or \
               (stt == "break_down" and side == "PUT" and lo - 5 <= S <= lo + 2)
    return False


def box_close_side(v, box, c5):
    """H-RANGEBOX: الجهة التي تُغلق الآن (كسر ضدها أو فشل الكسر)، أو None."""
    mode = v["params"].get("box")
    if not box or not mode:
        return None
    if mode in ("inside", "inside_dir"):
        return {"break_up": "PUT", "break_down": "CALL"}.get(box["status"])
    if c5 is not None and box["status"] == "inside":
        if c5 < box["hi"] - 3:
            return "CALL"
        if c5 > box["lo"] + 3:
            return "PUT"
    return None


def flow_walls(tdate, path=None):
    """H-REGIME: ([جدران سفلية]، [جدران علوية]) من آخر صف لليوم في spx_flow_log."""
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "spx_flow_log.csv")
    try:
        d = pd.read_csv(path, dtype={"time": str})
    except Exception:  # noqa: BLE001
        return [], []
    d = d[d["date"] == tdate]
    if not len(d):
        return [], []
    r = d.iloc[-1]

    def nums(*ks):
        out = []
        for k in ks:
            try:
                x = float(r[k])
            except (KeyError, TypeError, ValueError):
                continue
            if x == x and x > 0 and x not in out:
                out.append(x)
        return out
    return nums("put_wall", "vol_put_wall"), nums("call_wall", "vol_call_wall")


def market_regime(m1, now, vw, bias, walls):
    """H-REGIME: حالة المؤشر الآن وما تسمح به: dict(state, allow{CALL,PUT}, close, why, S, hi, lo, R)."""
    sb = m1[m1.index >= datetime.combine(now.date(), ms.RTH_START, NY)]
    if sb.empty:
        return dict(state="لا بيانات", allow={"CALL": False, "PUT": False}, close=None, why="")
    S = float(sb["c"].iloc[-1])
    hi, lo = float(sb["h"].max()), float(sb["l"].min())
    hi_t, lo_t = sb["h"].idxmax(), sb["l"].idxmin()
    R = hi - lo
    m5 = ms.resample(sb, "5min")
    d5 = m5[m5.index + pd.Timedelta(minutes=5) <= now]
    c5 = float(d5["c"].iloc[-1]) if len(d5) else S
    bull, bear = bias or (0.0, 0.0)

    def out(state, c, p, close=None, why=""):
        return dict(state=state, allow={"CALL": bool(c), "PUT": bool(p)}, close=close, why=why,
                    S=round(S, 1), hi=round(hi, 1), lo=round(lo, 1), R=round(R, 1))
    q = pd.Timedelta(minutes=15)
    if R >= 30:
        if lo_t > hi_t and now - lo_t >= q and c5 >= lo + 0.33 * R and bear - bull < 3:
            return out("انقلاب صاعد", True, False, "PUT", f"إغلاق 5د {c5:,.1f} ≥ القاع {lo:,.1f} + ثلث المدى، والميل الهابط ضعف")
        if hi_t > lo_t and now - hi_t >= q and c5 <= hi - 0.33 * R and bull - bear < 3:
            return out("انقلاب هابط", False, True, "CALL", f"إغلاق 5د {c5:,.1f} ≤ القمة {hi:,.1f} − ثلث المدى، والميل الصاعد ضعف")
    lows, highs = walls or ([], [])
    for w in lows:
        if abs(lo - w) <= 6 and int((d5["l"] <= w + 6).sum()) >= 2 and not bool((d5["c"] < w - 3).any()) and S <= w + 20:
            return out(f"صمود عند جدار {w:,.0f}", True, False, None, "لمسات متكررة بلا إغلاق تحته")
    for w in highs:
        if abs(hi - w) <= 6 and int((d5["h"] >= w - 6).sum()) >= 2 and not bool((d5["c"] > w + 3).any()) and S >= w - 20:
            return out(f"صمود عند جدار {w:,.0f}", False, True, None, "لمسات متكررة بلا إغلاق فوقه")
    past = sb["c"][sb.index <= now - q]
    mv = S - float(past.iloc[-1]) if len(past) else 0.0
    if bias and bear - bull >= 3 and vw and S < vw:
        return out("اتجاه هابط", False, mv > -15, None, f"آخر 15د {mv:+.1f}")
    if bias and bull - bear >= 3 and vw and S > vw:
        return out("اتجاه صاعد", mv < 15, False, None, f"آخر 15د {mv:+.1f}")
    if R < 15:
        return out("نطاق ضيق", False, False)
    return out("تذبذب", S <= lo + 0.3 * R, S >= hi - 0.3 * R, None, "الدخول عند الأطراف فقط")


def regime_close(v, side, qs, now, why="انقلاب الحالة"):
    """H-REGIME: يغلق عقود الجهة side المفتوحة بسعر العرض عند انقلاب الحالة. يرجع عدد ما أُغلق."""
    if not side or (v["vid"] in REGIME_SKIP and why == "انقلاب الحالة"):
        return 0
    keep, n = [], 0
    for e in v["open"]:
        q = qs.get(e["symbol"])
        if e["side"] != side or not q:
            keep.append(e)
            continue
        bid = q["bid"]
        e["peak"] = max(e.get("peak", e["entry"]), bid)
        e["usd"] = round((bid - e["entry"]) * 100, 2)
        e["exit_px"], e["exit_t"] = bid, now.strftime("%H:%M")
        v["closed"].append(e)
        log_trade(v, e, why)
        n += 1
    v["open"] = keep
    return n


def strat_text(st, day):
    L = ["", "📐 **الاستراتيجية (s0←s3، ثابتة):**"]
    rg = st.get("regime") or {}
    if rg.get("t", "").startswith(day):
        L.append(f"🧭 حالة المؤشر آخر قراءة ({rg['t'][11:16]}): {rg.get('state')} — تُطبَّق على كل النسخ عدا s0")
    for v in st.get("strat", []):
        L.append(f"- {v['vid']} {STRAT_NAMES[v['vid']]}: {day_line(v, day)}")
    return "\n".join(L)


# ====================== البروفايل والتدفق (H-VPFLOW) ======================
# نسختان ثابتتان (التسجيل في CLAUDE.md 14/11/2026): الشكل والمناطق من بروفايل SPY أمس، والدخول بعقد SPXW نحو 6$.
VP = [("p0", "p0"), ("p1", "p1")]
VP_NAMES = {"p0": "الشكل + الامتصاص", "p1": "الشكل بلا امتصاص"}
VP_PRICE, VP_CAP, VP_STOP = 6.0, 3, 0.6
VP_FIRST, VP_LAST, VP_FRESH = ms.dtime(9, 45), ms.dtime(15, 0), timedelta(minutes=15)


def vp_variants(day):
    return [{"vid": vid, "born": day, "mode": mode, "pinned": True, "open": [], "closed": [],
             "params": {**V9, "price": VP_PRICE, "exit": "levels"}} for vid, mode in VP]


def spy_m1():
    """شموع SPY بالدقيقة (5 أيام) من ياهو بالحجم، بأعمدة o,h,l,c,v وتوقيت نيويورك."""
    import yfinance as yf
    h = yf.Ticker("SPY").history(period="5d", interval="1m", auto_adjust=False)
    h.index = h.index.tz_convert(NY)
    return vf.lower(h)


def vp_manage(e, bid, spy, now):
    """إدارة مركز p0/p1 بمستويات SPY. يرجع (مغلق؟، سبب) ويضع e['usd'] عند الإغلاق."""
    b5 = vf.completed5(spy, now, "5min")
    px = float(spy["c"].iloc[-1])
    if e.get("trend"):
        closed, why = vf.manage_trend(e, bid, vf.struct_broken(b5, e["side"], e["t"]), now, S_FORCE, VP_STOP)
    else:
        after = b5[b5.index + pd.Timedelta(minutes=5) > pd.Timestamp(e["t"])]
        c5 = float(after["c"].iloc[-1]) if len(after) else None
        closed, why = vf.manage_levels(e, bid, px, c5, now, S_FORCE, VP_STOP)
    if closed:
        e["usd"] = round(e["ret"] * e["entry"] * 100, 2)
    return closed, why


def vp_signals(v, zs, b5, now, tdate):
    """إشارات النسخة الآن: [(المنطقة، الإشارة)] بالترتيب، مع السقف والمنطقة مرة واحدة والاتجاه الواحد."""
    today = [e for e in v["open"] + v["closed"] if e["tdate"] == tdate]
    if len(today) >= VP_CAP:
        return []
    fresh = now - VP_FRESH - timedelta(minutes=5)
    first = datetime.combine(now.date(), VP_FIRST, NY) - timedelta(minutes=5)
    out = []
    for z in zs:
        if any(e.get("zone") == z["key"] for e in today) or any(e["side"] != z["side"] for e in v["open"]):
            continue
        sig = vf.scan(b5, z, v["mode"], fresh, first)
        if sig:
            out.append((z, sig))
    return out


def vp_morning(spy, day):
    """رسالة الصباح: شكل أمس ومناطقه لـSPY (مستويات SPY) والأسهم الست."""
    import stocks_lab as sl
    pf, shp, zs = vf.plan(spy, day)
    L = [f"📊 **البروفايل والتدفق · خطة اليوم** · {day.isoformat()}", "شكل جلسة أمس يحدد أين نبحث، والامتصاص يحدد متى (p0).", "",
         vf.plan_line("SPY (لعقود SPX)", pf, shp, zs)]
    try:
        data = sl.bars(sl.TICKERS)
        for tk in sl.TICKERS:
            if tk in data:
                L.append(vf.plan_line(tk, *vf.plan(vf.lower(data[tk]), day)))
    except Exception as e:  # noqa: BLE001
        L.append(f"- الشركات: تعذّرت الشموع ({e})")
    return "\n".join(L)


def vp_text(st, day):
    L = ["", "📊 **البروفايل والتدفق (p0/p1، ثابتة):**"]
    for v in st.get("vp", []):
        L.append(f"- {v['vid']} {VP_NAMES[v['vid']]}: {day_line(v, day)}")
    return "\n".join(L)


# ====================== التشغيل ======================
def load_state(day):
    try:
        st = json.load(open(STATE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        st = {"gen": 1, "variants": initial_variants(day), "last_bar": None, "evolve_day": ""}
    st.setdefault("strat", strat_variants(day))
    ensure_strat(st, day)
    st.setdefault("mirror", mirror_variants(day))
    for v in st["mirror"]:                         # V9.1 على المرآتين أيضاً (حالة محفوظة)
        v["params"].setdefault("trail", V91_TRAIL)
        if "side_cap" not in v["params"]:          # V9.2 على المرآتين
            v["params"].update(V92, v92_from=day)
    st.setdefault("vp", vp_variants(day))
    ensure_exits(st)
    return st


def save(st):
    os.makedirs(DIR, exist_ok=True)
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)


def log_trade(v, e, why):
    e["why"] = why
    os.makedirs(DIR, exist_ok=True)
    row = {"vid": v["vid"], "params": fmt(v["params"]), **{k: e.get(k) for k in
           ("t", "sess", "tdate", "side", "strike", "entry", "S", "trigger", "score", "adx", "peak", "usd")}, "why": why,
           "closed_at": datetime.now(NY).isoformat(timespec="minutes")}
    pd.DataFrame([row]).to_csv(TRADES, mode="a", header=not os.path.exists(TRADES), index=False)


def leaderboard(st, day):
    tds = sorted({c["tdate"] for v in st["variants"] for c in v["closed"]})[-WINDOW:]
    ranked = sorted(st["variants"], key=lambda v: score(v, tds)[0], reverse=True)
    today = [score(v, [day]) for v in st["variants"]]
    L = [f"🧬 **مختبر التطور (ورقي)** · {day}", "",
         f"{len(ranked)} نسخة تتنافس: اليوم {sum(s > 0 for s, n in today)} رابحة · {sum(s < 0 for s, n in today)} خاسرة · "
         f"{sum(n == 0 for s, n in today)} بلا صفقات", "", "**أفضل 3 نسخ (الترتيب بآخر 5 أيام، والأرقام لليوم فقط):**"]
    top = [v for v in ranked if not v.get("control")][:3]
    for medal, v in zip("🥇🥈🥉", top):
        L.append(f"{medal} **{v['vid']}**: {day_line(v, day)}\n   {plain(v['params'])}{left_text(v, day)}")
    ctl = next((v for v in ranked if v.get("control")), None)
    if ctl:
        L += ["", f"🧪 **الضابطة (إعدادات MGT الأصلية)**: {day_line(ctl, day)}"]
    return "\n".join(L)


def totals_text(st, day):
    """الإجمالي منفصلاً عن نتيجة اليوم: آخر 5 أيام للمتطورة، وكل الأيام للثابتة."""
    tds = sorted({c["tdate"] for v in st["variants"] for c in v["closed"]})[-WINDOW:]
    ranked = sorted(st["variants"], key=lambda v: score(v, tds)[0], reverse=True)
    L = ["", "📈 **الإجمالي (منفصل عن نتيجة اليوم):**", f"آخر {len(tds)} أيام:"]
    for v in [v for v in ranked if not v.get("control")][:3] + [v for v in ranked if v.get("control")]:
        s, n = score(v, tds)
        L.append(f"- {v['vid']}{' (الضابطة)' if v.get('control') else ''}: {s:+,.0f}$ في {n} صفقة")
    fixed = st.get("strat", []) + st.get("mirror", []) + st.get("vp", [])
    if fixed:
        L.append("كل الأيام (النسخ الثابتة):")
        for v in fixed:
            L.append(f"- {v.get('root') or v['vid']}: {sum(c['usd'] for c in v['closed']):+,.0f}$ في {len(v['closed'])} صفقة")
    return "\n".join(L)


def changes_text(st):
    ch = st.get("last_changes") or []
    if not ch:
        return "**التغيير:** لا استبدال اليوم."
    muts = [c["parent"] for c in ch if c["parent"]]
    L = [f"**التغيير:** خرجت {len(ch)} نسخ من الأضعف ({'، '.join(c['old'] for c in ch)})"]
    if muts:
        L.append(f"دخلت {len(muts)} نسخ معدّلة من {'، '.join(dict.fromkeys(muts))}")
    if len(muts) < len(ch):
        L.append("ونسخة عشوائية للاستكشاف")
    return "\n".join(L) + "\nالجدد يبدأون من الصفر. الترتيب الكامل في generations.md على الخادم."


def spx_m1():
    """(شموع SPX المكافئ بالدقيقة من ES اللحظي، السعر الآن)."""
    sh = json.load(open(ms.STATE, encoding="utf-8"))
    basis = float(sh.get("basis") or 0)
    es, _ = ms.es_mark()
    m1 = ms.live_m1(ms.es_bars(), ms.load_ticks()).copy()
    m1[["o", "h", "l", "c"]] -= basis
    S = es - basis
    m1.loc[m1.index[-1], "c"] = S
    return m1, S


def read_engine(now, sess, last_bar):
    """قراءة المحرك الآن: السعر والتصويت والشمعة الجديدة وخطوط Murrey المعبورة، أو None إن لم تكتمل الشموع."""
    m1, S = spx_m1()
    start = datetime.combine(now.date() if now.time() >= ms.GTH_START or sess == "rth" else now.date() - timedelta(days=1),
                             ms.RTH_START if sess == "rth" else ms.GTH_START, NY)
    sb = m1[m1.index >= start]
    so = float(sb["o"].iloc[0]) if len(sb) else None
    vw = float((sb["c"] * sb["v"]).sum() / sb["v"].sum()) if len(sb) and sb["v"].sum() > 0 else None
    _side, total, det = ms.decide(m1, so, vw, ms.spy_pressure(now) if sess == "rth" else 0,
                                  (ms.flow_now(now).get("flow_lean_30m") or 0) if sess == "rth" else 0)
    m5 = ms.resample(m1, "5min")
    done5 = m5[m5.index + pd.Timedelta(minutes=5) <= now]
    if len(done5) < 3:
        return None
    bar = done5.index[-1].isoformat()
    new_bar = last_bar != bar
    lines = ms.mml_lines(S, ms.octave(float(m1["h"].max() - m1["l"].min())))
    hit = {sd: ms.crossed_line(float(done5["c"].iloc[-2]), float(done5["c"].iloc[-1]), lines, sd) if new_bar else None
           for sd in ("CALL", "PUT")}
    return {"S": S, "total": total, "det": det, "new_bar": new_bar, "bar": bar, "hit": hit, "m1": m1, "so": so, "vw": vw}


def early_close_adjust(now):
    """H-MKTCAL: يوم الإغلاق المبكر تتقدم مواعيد الإغلاق القسري وآخر الدخول 3 ساعات (هنا وفي ms وvf)."""
    ms.early_close_adjust(now)
    mc.shift_close_times(vars(vf), ("RTH_END",), now)
    return mc.shift_close_times(globals(), ("CLOSE_AT", "S_LAST", "S_FORCE", "VP_LAST"), now)


def main(argv):
    now = datetime.now(NY)
    force, no_send = "--force" in argv, "--no-send" in argv
    early_close_adjust(now)
    day = now.date().isoformat()
    st = load_state(day)
    # 1) إدارة المفتوح لكل النسخ
    syms = sorted({e["symbol"] for v in all_variants(st) for e in v["open"]} | (tracked_symbols(st, day) if now.time() <= ms.RTH_END else set()))
    qs = {}
    if syms:
        try:
            qs = {q["symbol"]: q for q in ms.quotes(syms)}
        except Exception as e:  # noqa: BLE001
            print("أسعار:", e)
            qs = {}
        ctx = None
        if any(e.get("half") for v in st.get("strat", []) for e in v["open"]):
            try:
                ctx = strat_ctx(spx_m1()[0], now)
            except Exception as e:  # noqa: BLE001
                print("هيكل:", e)
        spy = None
        if any(v["open"] for v in st.get("vp", [])):
            try:
                spy = spy_m1()
            except Exception as e:  # noqa: BLE001
                print("SPY:", e)
        for v in all_variants(st):
            keep = []
            for e in v["open"]:
                q = qs.get(e["symbol"])
                if not q:
                    closed, why = False, ""
                elif v.get("mode"):
                    closed, why = vp_manage(e, q["bid"], spy, now) if spy is not None and len(spy) else (False, "")
                elif v["params"]["exit"] == "struct":
                    closed, why = manage_struct(e, v["params"], q["bid"], now, structure_broken(ctx, e["side"], e["t"]))
                else:
                    closed, why = manage(e, v["params"], q["bid"], now)
                    if not closed and v["params"].get("levels") == "gamma":
                        if "spx_lv" not in locals():
                            try:
                                import gamma_map as gm
                                spx_lv = (lq_spot_spx(), gamma_levels(gm.read_latest(day)))
                            except Exception as x:  # noqa: BLE001
                                print("s0G:", type(x).__name__, x)
                                spx_lv = (None, [])
                        closed, why = level_step(e, spx_lv[0], spx_lv[1], now.strftime("%H:") + f"{now.minute // 5 * 5:02d}")
                        if closed:
                            e["usd"] = round((q["bid"] - e["entry"]) * 100, 2)
                if closed:
                    e["exit_px"], e["exit_t"] = q["bid"], now.strftime("%H:%M")
                    v["closed"].append(e)
                    log_trade(v, e, why)
                else:
                    keep.append(e)
            v["open"] = keep
        track_after(st, qs, now)
    # 2) التطور والتقرير بعد الجلسة
    if mc.market_day(now) and now.time() >= ms.REPORT_AT and st.get("evolve_day") != day and \
            any(c["tdate"] == day for v in all_variants(st) for c in v["closed"]):
        board = leaderboard(st, day)
        os.makedirs(DIR, exist_ok=True)
        rows = after_rows(st, day)
        if rows:
            pd.DataFrame(rows).to_csv(AFTER, mode="a", header=not os.path.exists(AFTER), index=False)
        gen_txt = evolve(st, day, random.Random(day))
        ensure_exits(st)
        with open(GENS, "a", encoding="utf-8") as f:
            f.write(gen_txt + "\n\n")
        msg = (board + "\n" + strat_text(st, day) + mirror_text(st, day) + "\n" + vp_text(st, day) + "\n" + totals_text(st, day)
               + "\n\n" + changes_text(st))
        print(msg)
        if not no_send:
            import analyst as an
            an.send(msg + "\n\n⚠️ ورقي للدراسة؛ يتداول الاتجاهين، فليس توصية.", "mgt_lab")
        st["evolve_day"] = day
    # 3) دخولات النسخ
    sess = ms.session(now)
    if not (sess == "gth" or (sess == "rth" and now.time() <= ms.RTH_LAST_ENTRY) or force):
        save(st)
        return
    try:
        eng = read_engine(now, sess, st.get("last_bar"))
    except Exception as e:  # noqa: BLE001
        print("بيانات:", e)
        save(st)
        return
    if eng is None:
        save(st)
        return
    S, total, det, new_bar, hit = eng["S"], eng["total"], eng["det"], eng["new_bar"], eng["hit"]
    st["last_bar"] = eng["bar"]
    note_adx(st, now, det.get("adx"))
    tdate = ms.trade_date(now).isoformat()
    chain = None
    for v in st["variants"]:
        p = v["params"]
        if p["sess"] == "rth" and sess != "rth":
            continue
        sd = side_for(p, total, det["adx"])
        if not sd or not can_add(v, sd, S, tdate):
            continue
        has = any(e["side"] == sd and e["tdate"] == tdate for e in v["open"] + v["closed"])
        trig = hit[sd] if p["trig"] == "mml" else new_bar
        if not (trig or has):
            continue
        if chain is None:
            try:
                chain = ms.chain(date.fromisoformat(tdate), S)
            except Exception as e:  # noqa: BLE001
                print("السلسلة:", e)
                chain = []
        k = pick(chain, sd, S, p["price"])
        if not k:
            continue
        v["open"].append({"t": now.isoformat(timespec="minutes"), "sess": sess, "tdate": tdate, "side": sd, "strike": k["strike"],
                          "symbol": k["symbol"], "entry": k["ask"], "S": round(S, 2), "score": total, "adx": round(det["adx"], 1),
                          "trigger": "mml" if hit[sd] else ("ladder" if has else "any"), "peak": k["ask"]})
        print("دخول", v["vid"], sd, k["strike"], k["ask"])
    # 4) النسخ الثابتة للاستراتيجية (H-TRENDPB): الجلسة الرسمية فقط
    if sess == "rth" and (now.time() <= ms.RTH_LAST_ENTRY or force):
        try:
            sctx = strat_ctx(eng["m1"], now)
        except Exception as e:  # noqa: BLE001
            print("هيكل:", e)
            sctx = None
        vw_spy = spy_vwap(now) if any(v["params"].get("vwap") for v in st.get("strat", [])) else None
        try:   # H-REGIME: حالة المؤشر لكل النسخ الثابتة عدا s0
            reg = market_regime(eng["m1"], now, eng.get("vw"), day_bias(tdate, now), flow_walls(tdate))
            st["regime"] = dict(reg, t=now.isoformat(timespec="minutes"))
            print("حالة المؤشر:", reg["state"], reg.get("why", ""), reg["allow"])
        except Exception as e:  # noqa: BLE001
            print("حالة المؤشر:", e)
            reg = None
        if reg and reg.get("close") and new_bar:
            for v in st.get("strat", []):
                n = regime_close(v, reg["close"], qs, now)
                if n:
                    print("انقلاب الحالة", v["vid"], "أُغلق", n, reg["close"])
        try:   # H-RANGEBOX: نسختا الصندوق بمنطقهما الخاص
            box = range_box(eng["m1"], now)
            st["box"] = dict(box, t=now.isoformat(timespec="minutes")) if box else None
            if box:
                print("الصندوق:", box)
        except Exception as e:  # noqa: BLE001
            print("الصندوق:", e)
            box = None
        m5b = ms.resample(eng["m1"], "5min")
        d5b = m5b[m5b.index + pd.Timedelta(minutes=5) <= now]
        c5 = float(d5b["c"].iloc[-1]) if len(d5b) else None
        boxes = {}
        for v in st.get("strat", []):
            if not v["params"].get("box"):
                continue
            mw = v["params"].get("box_min_w", BOX_MIN_W)
            if mw not in boxes:
                try:
                    boxes[mw] = box if mw == BOX_MIN_W else range_box(eng["m1"], now, mw)
                except Exception as e:  # noqa: BLE001
                    print("الصندوق:", e)
                    boxes[mw] = None
            vbox = boxes[mw]
            if v["params"]["box"] == "inside_dir":
                note_box_break(v, vbox, tdate)
            cs = box_close_side(v, vbox, c5)
            if cs and new_bar:
                n = regime_close(v, cs, qs, now, "صندوق")
                if n:
                    print("إغلاق الصندوق", v["vid"], cs, n)
            if v["open"] or now.strftime("%H:%M") > "15:15" or \
                    sum(1 for e in v["closed"] if e["tdate"] == tdate) >= BOX_DAY_CAP:
                continue
            for sd in ("CALL", "PUT"):
                if not box_wants(v, vbox, S, sd, tdate):
                    continue
                if chain is None:
                    try:
                        chain = ms.chain(date.fromisoformat(tdate), S)
                    except Exception as e:  # noqa: BLE001
                        print("السلسلة:", e)
                        chain = []
                k = pick(chain, sd, S, v["params"]["price"])
                if not k:
                    continue
                v["open"].append({"t": now.isoformat(timespec="minutes"), "sess": sess, "tdate": tdate, "side": sd,
                                  "strike": k["strike"], "symbol": k["symbol"], "entry": k["ask"], "S": round(S, 2),
                                  "score": total, "adx": round(det["adx"], 1), "trigger": "box", "peak": k["ask"],
                                  "box": f"{vbox['lo']:.1f}-{vbox['hi']:.1f}/{vbox['status']}"})
                print("دخول", v["vid"], sd, k["strike"], k["ask"], vbox["status"])
                break
        for v in st.get("strat", []):
            if v["params"].get("box") or v["params"].get("invert") or v["params"].get("copy"):      # s0i وs0e تدخلان مع s0 فقط
                continue
            if sctx is None and v["level"] >= 2:
                continue
            if j_block(v, st, now, det["adx"], tdate):
                continue
            tv = vwap_total(total, det, S, eng.get("so"), vw_spy) if v["params"].get("vwap") else total
            if v["params"].get("fast"):
                tv = fast_total(det)
            flip_close(v, tv, det["adx"], new_bar, qs, now)
            for sd in ("CALL", "PUT"):
                if fastrev_block(v, det, sd) or bias_block(v, now, sd, tdate):
                    continue
                if v["vid"] not in REGIME_SKIP and not (reg and reg["allow"][sd]):
                    continue
                if v["params"].get("pull") and narrow_day(st, tdate):
                    wants = strat_wants(v, sctx, now, sd, tv, det["adx"], S, tdate, new_bar)[0]
                    go, why = pull_step(v, now, S, sd, wants, late_pos(eng.get("m1"), now, S, sd), tdate)
                    if why and why != "any":
                        print("s0p", sd, why)
                    if not go:
                        continue
                    ok, trig, su = True, ("pull" if why == "ارتداد" else "any"), None
                else:
                    ok = None
                mv = None if ok else chase_block(v, eng.get("m1"), now, sd)
                if mv is not None:
                    if strat_wants(v, sctx, now, sd, tv, det["adx"], S, tdate, new_bar)[0]:
                        print("منع المطاردة", v["vid"], sd, f"تحرك {mv:+.1f} نقطة في {NOCHASE_MIN}د")
                    continue
                if v["params"].get("fast") and not fast_agree(det, sd):
                    continue
                if not ok:
                    ok, trig, su = strat_wants(v, sctx, now, sd, tv, det["adx"], S, tdate, new_bar)
                if not ok:
                    continue
                if chain is None:
                    try:
                        chain = ms.chain(date.fromisoformat(tdate), S)
                    except Exception as e:  # noqa: BLE001
                        print("السلسلة:", e)
                        chain = []
                k = pick(chain, sd, S, v["params"]["price"])
                if not k:
                    continue
                v["open"].append({"t": now.isoformat(timespec="minutes"), "sess": sess, "tdate": tdate, "side": sd,
                                  "strike": k["strike"], "symbol": k["symbol"], "entry": k["ask"], "S": round(S, 2),
                                  "score": tv, "adx": round(det["adx"], 1), "trigger": trig, "peak": k["ask"],
                                  "delta": k.get("delta"), **({"setup": su["key"], "ce": su["ce"]} if su else {})})
                print("دخول", v["vid"], sd, k["strike"], k["ask"], trig)
                if v["vid"] == "s0":
                    open_copies(st, v["open"][-1])
                    open_inverted(st, v["open"][-1], chain, S)
                    open_mirrors(st, v["open"][-1], now)
                break
    # 5) البروفايل والتدفق (H-VPFLOW): الجلسة الرسمية فقط
    if sess == "rth" and (now.time() <= VP_LAST or force):
        try:
            spy = spy_m1()
            _pf, _shp, zs = vf.plan(spy, now.date())
            b5 = vf.completed5(spy, now, "5min")
        except Exception as e:  # noqa: BLE001
            print("بروفايل:", e)
            spy, zs, b5 = None, [], None
        if spy is not None and st.get("vp_msg") != day:
            st["vp_msg"] = day
            try:
                txt = vp_morning(spy, now.date())
                print(txt)
                if not no_send:
                    import analyst as an
                    an.send(txt + "\n\n⚠️ ورقي للدراسة، وليس توصية.", "mgt_lab")
            except Exception as e:  # noqa: BLE001
                print("رسالة الصباح:", e)
        if zs and b5 is not None and (now.time() >= VP_FIRST or force):
            for v in st.get("vp", []):
                for z, sig in vp_signals(v, zs, b5, now, tdate):
                    if chain is None:
                        try:
                            chain = ms.chain(date.fromisoformat(tdate), S)
                        except Exception as e:  # noqa: BLE001
                            print("السلسلة:", e)
                            chain = []
                    k = pick(chain, z["side"], S, VP_PRICE)
                    if not k:
                        continue
                    v["open"].append({"t": now.isoformat(timespec="minutes"), "sess": sess, "tdate": tdate, "side": z["side"],
                                      "strike": k["strike"], "symbol": k["symbol"], "entry": k["ask"], "S": round(S, 2),
                                      "score": total, "adx": round(det["adx"], 1), "trigger": v["mode"], "peak": k["ask"],
                                      "zone": z["key"], "stop_px": sig["stop"], "t1": z["t1"], "t2": z["t2"], "trend": z["trend"],
                                      "spy": round(float(spy["c"].iloc[-1]), 2), "sig_t": sig["t"].isoformat(),
                                      "lag": round((now - sig["t"]).total_seconds() / 60 - 5, 1)})
                    print("دخول", v["vid"], z["key"], k["strike"], k["ask"])
                    break
    save(st)


if __name__ == "__main__":
    main(sys.argv[1:])
