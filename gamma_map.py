#!/usr/bin/env python3
"""خريطة مناطق الجاما لـSPX (GEXMAP v1، قرار المستخدم 14/12/2026 «ج، ب، نعم، الآن»؛ التصميم في CLAUDE.md تحت H-GEXLIVE).

من لقطة سلسلة SPXW 0DTE (±1.5%، OI من Tastytrade، حساب spx_flow_watch نفسه): GEX الكول والبوت لكل سترايك، والمحور،
والمقاومات والدعوم، والجداران، وخط التحول. ترسل بطاقة مصوّرة لقناة SPX قبل الافتتاح ثم عند تغيّر مستوى مهم فقط،
وتكتب المستويات في SPXBOT_DATA/gamma_map/latest.json لـA وB والصقر (معلومة موسومة «غير مختبرة»، لا أمر).

  python gamma_map.py [--no-send] [--force]
"""
import json
import os
import sys
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

import pandas as pd

import spx_flow_watch as fw

NY = ZoneInfo("America/New_York")
ROOT = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(os.getenv("SPXBOT_DATA", "/opt/spxbot/data"), "gamma_map")
LATEST = os.path.join(DIR, "latest.json")
SENT = os.path.join(DIR, "sent.json")
MORNING = os.path.join(DIR, "morning.json")   # مستويات أول خريطة في اليوم: ما بقي منها = «ثابت منذ الصباح»
PRE_FROM, OPEN, LAST_SEND, CLOSE = dtime(9, 15), dtime(9, 30), dtime(15, 45), dtime(16, 0)
PIVOT_BAND = 0.003           # المحور: أكبر مجموع GEX ضمن ±0.3% من السعر
FLIP_MOVE = 10.0             # تحرك خط التحول بهذا القدر = تغيّر مهم
MIN_GAP_MIN = 15             # أقل فاصل بين بطاقتين
VIEW = 60                    # نقاط حول السعر في الرسم
TAG = "غير مختبرة"


# ====================== الحساب (بلا شبكة) ======================
def strike_gex(df, S, T):
    """جدول: strike، call، put (ملايين، موجبة)، total."""
    rows = {}
    for r in df.itertuples():
        g = fw.gamma(S, r.strike, T, r.iv) * r.oi * 100 * S * S * 0.01 / 1e6
        c, p = rows.get(r.strike, (0.0, 0.0))
        rows[r.strike] = (c + g, p) if r.side == "C" else (c, p + g)
    out = pd.DataFrame([(k, c, p) for k, (c, p) in rows.items()], columns=["strike", "call", "put"]).sort_values("strike")
    out["total"] = out.call + out.put
    return out.reset_index(drop=True)


def levels(df, S, T):
    """المستويات من لقطة السلسلة عند سعر S. منطق صافٍ."""
    g = strike_gex(df, S, T)
    near = g[(g.strike - S).abs() <= S * PIVOT_BAND]
    pool = near if len(near) and near.total.max() > 0 else g
    pivot = float(pool.loc[pool.total.idxmax(), "strike"]) if len(pool) else None
    above = g[(g.strike > S) & (g.strike != pivot) & (g.call > 0)]
    below = g[(g.strike < S) & (g.strike != pivot) & (g.put > 0)]
    res = sorted(float(x) for x in above.nlargest(2, "call").strike)
    sup = sorted((float(x) for x in below.nlargest(2, "put").strike), reverse=True)
    w = fw.walls(df, S)
    fp = fw.flip_point(df, S, T)
    net = fw.gex_at(df, S, T)
    return {"spot": round(S, 2), "pivot": pivot, "res": res, "sup": sup, "call_wall": w["call_wall"],
            "put_wall": w["put_wall"], "flip": round(fp, 1) if fp else None, "net_gex_m": round(net, 1),
            "regime": "موجبة" if net > 0 else "سالبة"}


def scenario(lv):
    """(مسار الثبات فوق المحور، مسار الكسر تحته)."""
    up = [x for x in lv["res"] if lv["pivot"] is None or x > lv["pivot"]]
    for x in (lv["call_wall"], lv["flip"]):
        if x and (not up or x > up[-1]) and (lv["pivot"] is None or x > lv["pivot"]):
            up.append(x)
    dn = [x for x in lv["sup"] if lv["pivot"] is None or x < lv["pivot"]]
    if lv["put_wall"] and (not dn or lv["put_wall"] < dn[-1]):
        dn.append(lv["put_wall"])
    return up, dn


def changed(prev, lv):
    """سبب الإرسال أو None: المحور أو أحد الجدارين تغيّر، أو تحرك التحول ≥ FLIP_MOVE أو ظهر/اختفى."""
    if not prev:
        return "أول خريطة اليوم"
    for k, name in (("pivot", "المحور"), ("call_wall", "جدار الكول"), ("put_wall", "جدار البوت")):
        if prev.get(k) != lv.get(k):
            return f"تغيّر {name}: {prev.get(k)} ← {lv.get(k)}"
    a, b = prev.get("flip"), lv.get("flip")
    if (a is None) != (b is None) or (a is not None and abs(a - b) >= FLIP_MOVE):
        return f"تحرّك خط التحول: {a} ← {b}"
    return None


def due(sent, lv, now):
    """(أرسل؟، السبب). sent: آخر بطاقة اليوم {"day","t","lv"}."""
    if now.time() > LAST_SEND:
        return False, "بعد 15:45"
    prev = sent.get("lv") if sent.get("day") == now.date().isoformat() else None
    why = changed(prev, lv)
    if why is None:
        return False, "لا تغيّر مهم"
    if prev and sent.get("t"):
        mins = (now - datetime.fromisoformat(sent["t"])).total_seconds() / 60
        if mins < MIN_GAP_MIN:
            return False, f"أقل من {MIN_GAP_MIN} دقيقة منذ آخر بطاقة"
    return True, why


def level_set(lv):
    """كل مستويات الخريطة (خط التحول مقرّباً لأقرب 5)."""
    xs = [lv.get("pivot"), lv.get("call_wall"), lv.get("put_wall"), *lv.get("res", []), *lv.get("sup", [])]
    if lv.get("flip"):
        xs.append(round(lv["flip"] / 5) * 5)
    return sorted({float(x) for x in xs if x})


def morning(day, lv=None):
    """مجموعة مستويات الصباح لليوم. إن لم تُسجَّل بعد وأُعطيت lv صارت هي مستويات الصباح."""
    try:
        d = json.load(open(MORNING, encoding="utf-8"))
        if d.get("day") == day:
            return set(d["set"])
    except Exception:  # noqa: BLE001
        pass
    if lv is None:
        return None
    os.makedirs(DIR, exist_ok=True)
    json.dump({"day": day, "set": level_set(lv)}, open(MORNING, "w", encoding="utf-8"))
    return set(level_set(lv))


def stable(x, mset):
    """ثابت منذ الصباح؟ (None إن لم تتوفر مستويات الصباح)."""
    if mset is None or not x:
        return None
    return float(round(x / 5) * 5) in mset or float(x) in mset


def split_stable(lv, mset):
    """(الثابتة منذ الصباح، الجديدة) من مستويات الخريطة الحالية."""
    if mset is None:
        return [], []
    xs = level_set(lv)
    return [x for x in xs if x in mset], [x for x in xs if x not in mset]


def agent_line(lv, t="", mset=None):
    """سطر معلوماتي للوكلاء (A وB والصقر)."""
    if not lv:
        return ""
    f = lambda xs: "، ".join(f"{x:,.0f}" for x in xs) or "–"
    n = lambda x: f"{x:,.0f}" if x else "–"
    return (f"خريطة الجاما {t} ({TAG}، معلومة لا أمر): المحور {n(lv['pivot'])}؛ مقاومات {f(lv['res'])}؛ دعوم {f(lv['sup'])}؛ "
            f"جدار الكول {n(lv['call_wall'])}؛ جدار البوت {n(lv['put_wall'])}؛ خط التحول {n(lv['flip'])}؛ "
            f"الجاما {lv['regime']} ({lv['net_gex_m']:+,.0f}م)."
            + (lambda a, b: f" ثابتة منذ الصباح: {f(a)}؛ جديدة: {f(b)}." if mset is not None else "")(*split_stable(lv, mset)))


def read_latest(day=None):
    try:
        d = json.load(open(LATEST, encoding="utf-8"))
        return d if day is None or d.get("day") == day else None
    except Exception:  # noqa: BLE001
        return None


# ====================== البطاقة ======================
def card_html(lv, g, now, pre=False, mset=None):
    """بطاقة GEXMAP v1: أعمدة الجاما لكل سترايك (البوت يساراً والكول يميناً) وبطاقات المستويات بجانبها والسيناريوهان."""
    from cards import esc, ltr, logo_svg
    S = lv["spot"]
    lvls = [x for x in [lv["pivot"], lv["call_wall"], lv["put_wall"], lv["flip"], *lv["res"], *lv["sup"]] if x]
    lo = max(min([S - VIEW] + lvls), S - 2 * VIEW)        # يتسع الرسم ليشمل المستويات، بحد ±120 نقطة
    hi = min(max([S + VIEW] + lvls), S + 2 * VIEW)
    view = g[(g.strike >= lo - 2) & (g.strike <= hi + 2)].sort_values("strike", ascending=False)
    mx = max(view.call.max(), view.put.max(), 1e-9) if len(view) else 1
    # (الاسم، الوصف اللاتيني، اللون)
    marks = {lv["pivot"]: ("نقطة الحسم", "PIVOT · MAGNET", "#f5c542")}
    marks.setdefault(lv["call_wall"], ("جدار الكول", "CALL WALL", "#ff5c7a"))
    marks.setdefault(lv["put_wall"], ("جدار البوت", "PUT WALL", "#2fd39a"))
    if lv["flip"]:
        marks.setdefault(float(round(lv["flip"] / 5) * 5), ("خط التحوّل", f"ZERO GAMMA {lv['flip']:,.0f}", "#5aa9ff"))
    for n, x in enumerate(lv["res"]):
        marks.setdefault(x, ("مقاومة أولى" if n == 0 else "مقاومة", "CALL GEX", "#ff8a9c"))
    for n, x in enumerate(lv["sup"]):
        marks.setdefault(x, ("دعم أول" if n == 0 else "دعم", "PUT GEX", "#57e0b0"))
    spot_row = (f'<div class="r spotr"><div class="bars"><div class="sline"></div>'
                f'<div class="pill">{ltr(f"SPX {S:,.2f}")}</div></div><div class="chip-slot"></div></div>')
    rows, done = "", False
    for r in view.itertuples():
        if not done and r.strike < S:
            rows += spot_row
            done = True
        m = marks.get(r.strike)
        band = f' style="--c:{m[2]}" data-on="1"' if m else ""
        st = stable(r.strike, mset) if m else None
        tag = "" if st is None else ('<em class="st">● ثابت</em>' if st else '<em class="nw">✦ جديد</em>')
        chip = (f'<div class="chip" style="--c:{m[2]}"><div class="cv">{ltr(f"{r.strike:,.0f}")}</div>'
                f'<div class="cn"><b>{esc(m[0])} {tag}</b><i>{esc(m[1])}</i></div></div>') if m else ""
        rows += (f'<div class="r"{band}><div class="bars">'
                 f'<div class="pb"><span style="width:{max(100 * r.put / mx, 0.8):.1f}%"></span></div>'
                 f'<div class="k">{r.strike:,.0f}</div>'
                 f'<div class="cb"><span style="width:{max(100 * r.call / mx, 0.8):.1f}%"></span></div>'
                 f'</div><div class="chip-slot">{chip}</div></div>')
    if not done:
        rows += spot_row
    up, dn = scenario(lv)
    arrow = lambda xs: " → ".join(f"{x:,.0f}" for x in xs) or "–"
    pv = f"{lv['pivot']:,.0f}" if lv["pivot"] else "–"
    when = "قبل الافتتاح · على إغلاق أمس" if pre else "تحديث " + now.strftime("%H:%M") + " نيويورك"
    neg = lv["regime"] == "سالبة"
    up_note = "المقاومات ثم جدار الكول" + (" ثم خط التحوّل" if lv["flip"] and up and up[-1] == lv["flip"] else "")
    dn_note = "الجاما سالبة · النزول قد يتسارع" if neg else "الجاما موجبة · حركة أهدأ"
    return f"""<!doctype html><html dir="rtl" lang="ar"><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:1024px;background:radial-gradient(1200px 600px at 50% -10%,#1b2342 0%,#0a0e1a 55%,#070a13 100%);color:#eef1f8;
font-family:'Noto Sans Arabic','DejaVu Sans',Tahoma,sans-serif;padding:26px 30px 22px}}
.hd{{display:flex;align-items:center;justify-content:space-between}}
.ttl{{text-align:center;flex:1}}
.ttl h1{{font-size:38px;font-weight:800;letter-spacing:.5px}} .ttl h1 em{{font-style:normal;color:#f5c542}}
.ttl p{{margin-top:6px;color:#9aa6c4;font-size:17px}}
.badge{{display:inline-block;margin-top:10px;padding:4px 14px;border-radius:999px;border:1px solid #6b5516;background:#2a2208;color:#f5c542;font-size:14px}}
.lg{{width:84px;height:84px}} .mk{{margin-top:8px!important;font-size:14px!important;color:#9fb3d9!important}}
.legend{{direction:ltr;display:grid;grid-template-columns:1fr 280px;margin:18px 0 6px}}
.legend .l{{display:flex;justify-content:center;gap:28px;font-size:15px;color:#9aa6c4}}
.legend b.p{{color:#ff5c9a}} .legend b.c{{color:#2fd39a}}
.panel{{border:1px solid #20283f;border-radius:18px;background:linear-gradient(180deg,#0e1322,#0b0f1b);padding:10px 0}}
.r{{direction:ltr;display:grid;grid-template-columns:1fr 280px;align-items:center;height:36px;position:relative}}
.r[data-on]{{background:linear-gradient(90deg,transparent,color-mix(in srgb,var(--c) 14%,transparent) 30%,color-mix(in srgb,var(--c) 14%,transparent) 70%,transparent)}}
.bars{{display:grid;grid-template-columns:1fr 74px 1fr;align-items:center;height:100%;padding:0 14px;position:relative}}
.pb,.cb{{height:14px;position:relative}}
.pb span{{position:absolute;right:0;height:14px;border-radius:7px;background:linear-gradient(90deg,#9b3cff,#ff4f8b)}}
.cb span{{position:absolute;left:0;height:14px;border-radius:7px;background:linear-gradient(90deg,#1fc58e,#40f0c0)}}
.k{{text-align:center;font-size:14px;color:#c3cbe0;font-variant-numeric:tabular-nums}}
.r[data-on] .k{{color:#fff;font-weight:700}}
.chip-slot{{padding:0 14px 0 6px}}
.chip{{direction:rtl;display:flex;align-items:center;justify-content:space-between;height:32px;padding:0 12px;border-radius:9px;
border:1.5px solid var(--c);background:color-mix(in srgb,var(--c) 10%,#0b0f1b);box-shadow:0 0 14px color-mix(in srgb,var(--c) 30%,transparent)}}
.cn{{display:flex;flex-direction:column;justify-content:center;text-align:right}} .cn b{{font-size:14px;line-height:16px}} .cn i{{font-style:normal;font-size:9px;line-height:11px;color:#8f9ab8;letter-spacing:.6px}}
.cv{{font-size:18px;font-weight:800;color:var(--c)}}
.cn b{{white-space:nowrap}} .cn em{{font-style:normal;font-size:11px;font-weight:600;margin-right:4px}} .cn em.st{{color:#9fb3d9}} .cn em.nw{{color:#ffb340}}
.spotr{{height:34px}}
.sline{{position:absolute;left:14px;right:14px;top:50%;border-top:2px solid #f5c542;box-shadow:0 0 12px #f5c54288}}
.pill{{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);padding:3px 16px;border-radius:999px;background:#fff;color:#0a0e1a;font-weight:800;font-size:16px;box-shadow:0 0 18px #f5c54299}}
.sc{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:18px}}
.s{{border-radius:18px;padding:16px 20px;border:2px solid}}
.s h3{{font-size:20px}} .s p{{margin-top:8px;font-size:30px;font-weight:800}} .s small{{display:block;margin-top:6px;color:#9aa6c4;font-size:14px}}
.s.up{{border-color:#2fd39a;background:linear-gradient(160deg,#0f2b25,#0b0f1b)}} .s.up h3{{color:#2fd39a}}
.s.dn{{border-color:#ff5c7a;background:linear-gradient(160deg,#2e1220,#0b0f1b)}} .s.dn h3{{color:#ff5c7a}}
.ft{{margin-top:16px;text-align:center}} .ft b{{color:#f5c542;font-size:18px}} .ft p{{margin-top:4px;color:#6f7a96;font-size:13px}}
</style><body>
<div class="hd"><div class="lg">{logo_svg(84)}</div>
<div class="ttl"><h1>خريطة <em>الجاما</em> · {ltr("SPX")}</h1><p>عقود اليوم 0DTE · {esc(when)} · الجاما {esc(lv['regime'])} {ltr(f"({lv['net_gex_m']:+,.0f}M)")}</p>
<span class="badge">{TAG}: نقيس صمود هذه المستويات قبل الاعتماد عليها</span>{'<p class="mk">● ثابت = موجود منذ أول خريطة اليوم · ✦ جديد = ظهر بعدها</p>' if mset is not None else ''}</div><div class="lg"></div></div>
<div class="legend"><div class="l"><b class="p">◀ Put GEX</b><span>التعرّض لكل سترايك</span><b class="c">Call GEX ▶</b></div><div></div></div>
<div class="panel">{rows}</div>
<div class="sc">
<div class="s dn"><h3>▼ كسر {ltr(pv)}</h3><p>{ltr(arrow(dn))}</p><small>{esc(dn_note)}</small></div>
<div class="s up"><h3>▲ ثبات فوق {ltr(pv)}</h3><p>{ltr(arrow(up))}</p><small>{esc(up_note)}</small></div>
</div>
<div class="ft"><b>عين السوق | Market Eye</b><p>من بيانات عقود SPXW (OI وتسعيرات Tastytrade) · المستويات تتغير أثناء اليوم · محتوى تعليمي وليس توصية</p></div>
</body></html>"""


def caption(lv, why, pre=False, mset=None):
    up, dn = scenario(lv)
    a = lambda xs: " ← ".join(f"{x:,.0f}" for x in xs) or "–"
    st, nw = split_stable(lv, mset)
    c = lambda xs: "، ".join(f"{x:,.0f}" for x in xs) or "–"
    extra = [f"● ثابتة منذ الصباح: {c(st)}", f"✦ جديدة: {c(nw)}"] if mset is not None and not pre else []
    pv = f"{lv['pivot']:,.0f}" if lv["pivot"] else "–"
    head = "🗺️ <b>خريطة الجاما SPX</b>" + (" · قبل الافتتاح" if pre else "") + " #جاما"
    return "\n".join([head, f"📌 {why}", f"🔑 المحور {pv} · الجاما {lv['regime']}",
                      f"🟢 ثبات فوقه: {a(up)}", f"🔴 كسره: {a(dn)}", *extra,
                      f"⚠️ {TAG}: معلومة للمتابعة لا توصية."])


# ====================== التشغيل ======================
def prev_close():
    try:
        fl = pd.read_csv(os.path.join(ROOT, "spx_flow_log.csv"))
        return float(fl.spot.iloc[-1])
    except Exception:  # noqa: BLE001
        return None


def build(now):
    """خريطة الآن عند الطلب (أمر «جاما» في بوت الأوامر): (المستويات، PNG، التعليق) أو None. لا يكتب حالة الإرسال."""
    pre = now.time() < OPEN
    import cards
    import live_quotes as lq
    S = lq.spot("SPX")[0] or prev_close()
    S, df = fw.fetch(now, S)
    if df is None or not len(df):
        return None
    T = fw.years_left(now)
    lv = levels(df, S, T)
    mset = morning(now.date().isoformat(), lv)
    png = cards.render_png(card_html(lv, strike_gex(df, S, T), now, pre, mset))
    return lv, png, caption(lv, "بطلبك الآن", pre, mset)


def run(now, send=True, force=False):
    day = now.date().isoformat()
    if not force and (now.weekday() >= 5 or not PRE_FROM <= now.time() <= CLOSE):
        print("خارج النافذة.")
        return None
    pre = now.time() < OPEN
    import live_quotes as lq
    S = lq.spot("SPX")[0] or (prev_close() if pre else None)
    S, df = fw.fetch(now, S)
    if df is None or not len(df):
        print("لا بيانات سلسلة.")
        return None
    T = fw.years_left(now)
    lv = levels(df, S, T)
    os.makedirs(DIR, exist_ok=True)
    mset = morning(day, lv)
    json.dump({"day": day, "t": now.isoformat(timespec="minutes"), "pre": pre, "lv": lv, "morning": sorted(mset),
               "line": agent_line(lv, now.strftime("%H:%M"), mset)},
              open(LATEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        sent = json.load(open(SENT, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        sent = {}
    ok, why = due(sent, lv, now)
    print(lv, "|", why)
    if not ok:
        return lv
    import cards
    png = cards.render_png(card_html(lv, strike_gex(df, S, T), now, pre, mset))
    if send:
        import options_bot as ob
        ob.send_photo(png, caption(lv, why, pre, mset))
    else:
        open(os.path.join(DIR, "preview.png"), "wb").write(png)
        print(caption(lv, why, pre, mset))
        return lv                          # المعاينة لا تُحسب إرسالاً
    json.dump({"day": day, "t": now.isoformat(timespec="seconds"), "lv": lv}, open(SENT, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return lv


if __name__ == "__main__":
    a = sys.argv[1:]
    run(datetime.now(NY), send="--no-send" not in a, force="--force" in a)
