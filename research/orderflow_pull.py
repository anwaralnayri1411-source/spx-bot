#!/usr/bin/env python3
"""سحب صفقات ES لساعات الجلسة من Databento (H-ORDERFLOW، مسجّلة في CLAUDE.md قبل السحب).

لكل يوم عمل: صفقات GLBX.MDP3 `trades` للرمز ES.v.0 من 09:30 إلى 16:00 نيويورك، تُحفظ خاماً (dbn.zst)،
ثم تُلخَّص إلى شموع 5د بحجم الشراء والبيع العدواني (bars_5m.csv). يُحسب السعر الكامل أولاً ويتوقف إن تجاوز السقف.
لا يعيد سحب يوم موجود (لا يُدفع مرتين). تشغيل: python research/orderflow_pull.py [أيام=150] [آخر يوم=2026-12-11] [سقف$=70]
"""
import os
import sys

import databento as db
import pandas as pd

OUT = os.environ.get("ORDERFLOW_DIR", "/opt/spxbot/data/research/orderflow")
RAW = os.path.join(OUT, "raw")
SYM, DS, SCH = "ES.v.0", "GLBX.MDP3", "trades"


def windows(n, last):
    days = pd.bdate_range(end=last, periods=n)
    out = []
    for d in days:
        a = pd.Timestamp(f"{d.date()} 09:30", tz="America/New_York")
        out.append((str(d.date()), a, a + pd.Timedelta(minutes=390)))
    return out


def bars(path, day):
    df = db.DBNStore.from_file(path).to_df()
    if df.empty:
        return pd.DataFrame()
    df = df.reset_index()
    t = pd.to_datetime(df["ts_event"], utc=True).dt.tz_convert("America/New_York")
    df["bar"] = t.dt.floor("5min")
    # side=B مشترٍ عدواني وside=A بائع عدواني (وثائق Databento، وتأكد بالكسح 13/12: أسعار B داخل اللحظة نفسها ترتفع 100%).
    # الحجم uint في DBN: يُحوَّل إلى int64 وإلا انقلب الطرح بالتجاوز (overflow) فخدع فحص السلامة.
    sz = df["size"].astype("int64")
    df["size"] = sz
    df["buy"] = sz.where(df["side"] == "B", 0)
    df["sell"] = sz.where(df["side"] == "A", 0)
    g = df.groupby("bar")
    b = pd.DataFrame({"o": g["price"].first(), "h": g["price"].max(), "l": g["price"].min(), "c": g["price"].last(),
                      "v": g["size"].sum(), "buy": g["buy"].sum(), "sell": g["sell"].sum(), "n": g.size()})
    b["day"] = day
    return b.reset_index().rename(columns={"bar": "t"})


def main():
    a = sys.argv[1:]
    n, last, cap = int(a[0]) if a else 150, a[1] if len(a) > 1 else "2026-12-11", float(a[2]) if len(a) > 2 else 70.0
    os.makedirs(RAW, exist_ok=True)
    c = db.Historical(os.environ["DATABENTO_API_KEY"])
    todo = [w for w in windows(n, last) if not os.path.exists(os.path.join(RAW, f"{w[0]}.dbn.zst"))]
    cost = 0.0
    for d, s, e in todo:
        cost += c.metadata.get_cost(dataset=DS, symbols=[SYM], stype_in="continuous", schema=SCH, start=s.isoformat(), end=e.isoformat())
    print(f"أيام للسحب: {len(todo)} | التكلفة المحسوبة: ${cost:.2f} | السقف: ${cap:.2f}", flush=True)
    if cost > cap:
        print("توقف: التكلفة فوق السقف. لم يُسحب شيء.")
        return 2
    for i, (d, s, e) in enumerate(todo, 1):
        p = os.path.join(RAW, f"{d}.dbn.zst")
        c.timeseries.get_range(dataset=DS, symbols=[SYM], stype_in="continuous", schema=SCH,
                               start=s.isoformat(), end=e.isoformat(), path=p + ".part")
        os.replace(p + ".part", p)
        if i % 10 == 0:
            print(f"{i}/{len(todo)} {d}", flush=True)
    allb = [bars(os.path.join(RAW, f"{d}.dbn.zst"), d) for d, _, _ in windows(n, last)
            if os.path.exists(os.path.join(RAW, f"{d}.dbn.zst"))]
    out = pd.concat([b for b in allb if len(b)], ignore_index=True)
    out.to_csv(os.path.join(OUT, "bars_5m.csv"), index=False)
    print(f"تم: {out['day'].nunique()} يوماً، {len(out)} شمعة → bars_5m.csv", flush=True)
    chk = ((out["buy"].astype("int64") - out["sell"].astype("int64")).corr(out["c"] - out["o"]))
    print(f"فحص سلامة: ارتباط الدلتا بحركة الشمعة = {chk:+.2f} (يجب أن يكون موجباً بوضوح)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
