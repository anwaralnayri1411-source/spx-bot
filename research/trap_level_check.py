import json,sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))  # فحص صلاحية H-TRAP على صفقات s0 الحقيقية؛ يقرأ trap_rows.csv
from datetime import date,datetime
import pandas as pd
from v9_be_probe import DATA,LAST,MIN1,NY,START,at,spx_minutes
from v9_fail_level import holds
from trap_level_study import touch,OFFS
st=json.load(open(os.path.join(DATA,"mgt_lab","state.json"),encoding="utf-8"))
T=[e for e in next(v for v in st["strat"] if v["vid"]=="s0")["closed"] if START<=e["tdate"]<=LAST and e["usd"]<0]
X=spx_minutes(); q={}
agree=[0,0]
for e in T:
    d=date.fromisoformat(e["tdate"]); s=X[X.index.date==d]
    g=s.resample("5min").agg({"Open":"first","High":"max","Low":"min","Close":"last"}).dropna(); g.columns=list("ohlc")
    t,ex,sg=datetime.fromisoformat(e["t"]).astimezone(NY),at(e["tdate"],e["exit_t"]),1 if e["side"]=="CALL" else -1
    j=int((g.index<=ex).sum())-1
    p=s[(s.index>=t)&(s.index+MIN1<=ex)]
    far=(float(p.High.max()) if sg==1 else float(p.Low.min())) if len(p) else e["S"]
    for n,L in(("A",e["S"]),("B",(max if sg==1 else min)(far,e["S"]))):
        x=touch(g,L,sg,j); y=holds(L,sg,s,ex)
        if x and x[1] is not None: q.setdefault((n,"5m real"),[]).append((e["tdate"],x[1]))
        if y is not None: q.setdefault((n,"1m close"),[]).append((e["tdate"],y))
        if x and x[1] is not None and y is not None: agree[0]+=x[1]==y; agree[1]+=1
        for o in OFFS:
            x=touch(g,L*(1+o),sg,j)
            if x and x[1] is not None: q.setdefault((n,"5m control"),[]).append((e["tdate"],x[1]))
for k,v in sorted(q.items()): print(k,len(v),f"{sum(a for _,a in v)/len(v):.0%}")
print("agree",agree)
D=pd.read_csv("/opt/spxbot/data/research/v9be/trap_rows.csv")
D["m"]=D.day.str[:7]
for n in "AB":
    z=D[(D.lv==n)&(D.day>="2026-11-13")]; print("approx since 13/11",n,len(z),z.ok.mean())
    z=D[D.lv==n]; y=z.groupby(z.day.str[:4]).ok.agg(["mean","size"]); print(n,y.round(3).T.to_string())
    # توزيع نوافذ 18 يوماً متتالية
    days=sorted(z.day.unique()); w=[z[z.day.isin(days[i:i+17])].ok for i in range(0,len(days)-17,5)]
    r=[x.mean() for x in w if len(x)>=25]; print(n,"windows",len(r),"share>=70%",sum(a>=.70 for a in r)/len(r),"max",max(r))
# نسخة الدقيقة على الوهمية الملاصقة
