# فحص تأخر دخول v9 (s0) وارتداد السعر بعده: 8/12/2026 بطلب المستخدم. وصفي على صفقات المختبر الحقيقية وشموع ^GSPC 5د من ياهو. تشغيل على الخادم.
import csv, json, sys
import pandas as pd, yfinance as yf
rows=[r for r in csv.DictReader(open("/opt/spxbot/data/mgt_lab/trades.csv",encoding="utf-8")) if r["vid"]=="s0" and r["sess"]=="rth"]
st=json.load(open("/opt/spxbot/data/mgt_lab/state.json",encoding="utf-8"))
h=yf.Ticker("^GSPC").history(period="40d",interval="5m")
h.index=h.index.tz_convert("America/New_York")
h=h[(h.index.time>=pd.Timestamp("09:30").time())&(h.index.time<pd.Timestamp("16:00").time())]
days=sorted(set(h.index.date))
rng={d:(h[h.index.date==d].High.max()-h[h.index.date==d].Low.min()) for d in days}
o_c={d:(h[h.index.date==d].Open.iloc[0],h[h.index.date==d].Close.iloc[-1]) for d in days}
out=[]
cnt={}
for r in sorted(rows,key=lambda r:r["t"]):
    t=pd.Timestamp(r["t"]); d=t.date()
    if d not in rng: continue
    g=h[h.index.date==d]; s=1 if r["side"]=="CALL" else -1
    k=(d,r["side"]); cnt[k]=cnt.get(k,0)+1
    before=g[(g.index<t)&(g.index>=t-pd.Timedelta(minutes=60))]
    after=g[(g.index>=t-pd.Timedelta(minutes=4))&(g.index<t+pd.Timedelta(minutes=30))]
    S=float(r["S"])
    if before.empty or after.empty: continue
    run60=s*(S-before.Open.iloc[0])                       # كم تحرك السعر في جهة الصفقة خلال الساعة قبل الدخول
    lo,hi=before.Low.min(),before.High.max()
    pos=(S-lo)/(hi-lo) if hi>lo else .5
    pos=pos if s==1 else 1-pos                           # 1 = عند طرف الحركة (أعلى للكول، أدنى للبوت)
    mfe=max(s*(after.High.max()-S), s*(after.Low.min()-S))
    mae=-min(s*(after.High.max()-S), s*(after.Low.min()-S))
    # هل ارتد 10 نقاط ضده قبل 10 لصالحه
    rev=None
    for _,b in after.iterrows():
        fav=(b.High-S) if s==1 else (S-b.Low); adv=(S-b.Low) if s==1 else (b.High-S)
        if adv>=10: rev=True; break
        if fav>=10: rev=False; break
    i=days.index(d)
    narrow = i>=20 and pd.Series([rng[x] for x in days[i-3:i]]).mean() < pd.Series([rng[x] for x in days[i-20:i]]).median()
    oc=o_c[d]; trend_ratio=abs(oc[1]-oc[0])/rng[d]
    out.append(dict(day=str(d),t=t.strftime("%H:%M"),side=r["side"],n=cnt[k],S=round(S,1),run60=round(run60,1),pos=round(pos,2),
                    mfe30=round(mfe,1),mae30=round(mae,1),rev=rev,usd=float(r["usd"]),why=r["why"],chop=trend_ratio<0.35,narrow=bool(narrow),trend_ratio=round(trend_ratio,2)))
df=pd.DataFrame(out)
df.to_csv("/tmp/late_entry_rows.csv",index=False)
def summ(x,name):
    if x.empty: return
    late=x.pos>=0.8
    print(f"{name}: صفقات {len(x)} | صافي {x.usd.sum():+.0f}$ | رابحة {(x.usd>0).mean():.0%} | ارتد ضدها 10ن أولاً {(x.rev==True).mean():.0%} | متأخرة(طرف الساعة) {late.mean():.0%}")
    for lab,y in (("  متأخرة",x[late]),("  غير متأخرة",x[~late])):
        if len(y): print(f"{lab}: {len(y)} | صافي {y.usd.sum():+.0f}$ | رابحة {(y.usd>0).mean():.0%} | ارتد ضدها أولاً {(y.rev==True).mean():.0%} | متوسط ما سبق الدخول {y.run60.mean():+.1f}ن")
print("الأيام:",df.day.nunique(),df.day.min(),df.day.max())
summ(df,"الكل")
summ(df[df.chop],"أيام تذبذب (إغلاق قريب من الافتتاح نسبة لمدى اليوم <0.35)")
summ(df[~df.chop],"أيام اتجاه")
print("--- حسب رقم الإضافة في أيام التذبذب")
c=df[df.chop]
for n,y in c.groupby(c.n.clip(upper=3)):
    print(f"  #{n}{'+' if n==3 else ''}: {len(y)} | صافي {y.usd.sum():+.0f}$ | رابحة {(y.usd>0).mean():.0%} | ارتد أولاً {(y.rev==True).mean():.0%}")
print("--- حسب علامة الافتتاح (آخر 3 جلسات أضيق من المعتاد)")
summ(df[df.narrow],"علامة ضيق عند الافتتاح"); summ(df[~df.narrow],"بلا علامة ضيق"); print(df.groupby("day").narrow.first().to_dict())
print("--- الأيام")
for d,y in df.groupby("day"):
    print(d, "تذبذب" if y.chop.iloc[0] else "اتجاه", y.trend_ratio.iloc[0], f"{len(y)} صفقة", f"{y.usd.sum():+.0f}$", "متأخرة", int((y.pos>=.8).sum()), "ارتدت أولاً", int((y.rev==True).sum()))
print("--- الصفقات المفتوحة الآن (state)")
print(json.dumps({k:v for k,v in st.items() if "s0" in k}, ensure_ascii=False)[:800])
