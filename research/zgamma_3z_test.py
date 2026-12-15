"""H-3ZGAMMA (CLAUDE.md 14/12/2026): مستويات 3z/MMEC الصباحية بمنطق سكربت مطر نفسه (react وscore). وصفي ليوم واحد."""
import random
import sys

import pandas as pd
import yfinance as yf

DAY = sys.argv[1] if len(sys.argv) > 1 else "2026-12-14"
LV = {"2026-12-14": [7150, 7125, 7100, 7050, 7030, 7000, 6950],
      "2026-12-15": [7125, 7075, 7050, 7025, 7000, 6950, 6900]}      # صورة 3z تحديث 8:10 ص، سُجّلت 8:50
OURS = {"2026-12-15": [7100, 7050, 7000, 6950, 6900]}            # gamma_map 8:40 ص: المحور، م1–2، د1–2 (الجداران 7100/6900)
ZG = {"2026-12-14": (7138, 7100, (7075, 7173)), "2026-12-15": (7100, 7000, ())}  # (Zero Gamma، المغناطيس، وصفي)
R = 10
x = yf.Ticker("^GSPC").history(start=DAY, end=str((pd.Timestamp(DAY) + pd.Timedelta(days=1)).date()), interval="5m")
x.index = x.index.tz_convert("America/New_York")
g = x.between_time("09:30", "15:55")


def react(g, lo, hi):          # منسوخ حرفياً من research/matar_levels_test.py
    out = []
    o = g.Open.iloc[0]
    side = "above" if o > hi else ("below" if o < lo else None)
    for i, (t, b) in enumerate(g.iterrows()):
        if side is None:
            side = "above" if b.Close > hi else ("below" if b.Close < lo else None); continue
        touched = (b.Low <= hi + 1) if side == "above" else (b.High >= lo - 1)
        if not touched:
            continue
        for _, c in g.iloc[i:].iterrows():
            if side == "above":
                if c.Low < lo - R: out.append(0); break
                if c.High > hi + R and c.name > t: out.append(1); break
            else:
                if c.High > hi + R: out.append(0); break
                if c.Low < lo - R and c.name > t: out.append(1); break
        break
    return out


def score(levels):
    h = n = 0
    for lv in levels:
        r = react(g, lv, lv)
        if r:
            n += 1; h += r[0]
    return h, n


print(f"{DAY}: افتتاح {g.Open.iloc[0]:.2f} أعلى {g.High.max():.2f} أدنى {g.Low.min():.2f} إغلاق {g.Close.iloc[-1]:.2f}")
for lv in sorted(set(LV[DAY]) | set(OURS.get(DAY, [])), reverse=True):
    r = react(g, lv, lv)
    m = g[(g.Low <= lv + 1) & (g.High >= lv - 1)]
    who = "+".join(k for k, v in (("3z", LV[DAY]), ("نحن", OURS.get(DAY, []))) if lv in v)
    print(f"  {lv} [{who}]: {'صمد' if r == [1] else 'اختُرق' if r == [0] else 'لم يُلمس/لم يُحسم'} | أول لمس {m.index[0].strftime('%H:%M') if len(m) else '-'}")
for name, L in (("3z", LV[DAY]), ("خريطتنا", OURS.get(DAY))):
    if not L:
        continue
    h, n = score(L)
    random.seed(1); rs = []
    for k in range(300):
        a, b = score([lv + random.choice([-1, 1]) * random.uniform(8, 30) for lv in L])
        rs.append(a / b if b else 0)
    rs.sort()
    print(f"{name}: صمد {h}/{n} = {h / n:.0%}" if n else f"{name}: لا مستويات محسومة")
    print(f"  العشوائي: متوسط {sum(rs) / len(rs):.0%}، المئين 90 {rs[270]:.0%}، المئين 95 {rs[285]:.0%}")
# وصفي: عبور 7100، والسرعة تحت/فوق 7138
c = g.Close
zg, mag, desc = ZG[DAY]
print(f"عبورات {mag} (إغلاق 5د):", int(((c > mag) != (c.shift() > mag)).iloc[1:].sum()))
rng = (g.High - g.Low)
print(f"متوسط مدى الشمعة: تحت {zg} {rng[c < zg].mean():.2f} ({(c < zg).sum()} شمعة)، فوقها {rng[c >= zg].mean() if (c >= zg).any() else float('nan'):.2f} ({(c >= zg).sum()})")
for lv in desc:
    m = g[(g.Low <= lv + 1) & (g.High >= lv - 1)]
    print(f"وصفي {lv}: أول لمس {m.index[0].strftime('%H:%M') if len(m) else '-'}")
