import pandas as pd, random
d=pd.read_csv("research/matar_spx5.csv",index_col=0,parse_dates=True)
d.index=pd.to_datetime(d.index,utc=True).tz_convert("America/New_York")
L={"2026-12-07":[(7345,7352),(7297,7300),(7269,7269),(7249,7249),(7181,7201)],
"2026-12-08":[(7345,7352),(7297,7304),(7263,7269),(7249,7249),(7181,7201)],
"2026-12-09":[(7345,7351),(7297,7304),(7263,7270),(7249,7249),(7201,7210),(7163,7181),(7112,7117)]}
# scenario: (base target, alt target)
S={"2026-12-07":(7201,7345),"2026-12-08":(7201,7297),"2026-12-09":(7210,7297)}
R=10
def react(g,lo,hi):
    """per first touch: from above (support) or below (resistance); 1=held (moved R away), 0=broke (R through), None"""
    out=[];prev=None
    o=g.Open.iloc[0]
    side= "above" if o>hi else ("below" if o<lo else None)
    for i,(t,b) in enumerate(g.iterrows()):
        if side is None: 
            side="above" if b.Close>hi else ("below" if b.Close<lo else None); continue
        touched=(b.Low<=hi+1) if side=="above" else (b.High>=lo-1)
        if not touched: continue
        rest=g.iloc[i:]
        for _,c in rest.iterrows():
            if side=="above":
                if c.Low<lo-R: out.append(0);break
                if c.High>hi+R and c.name>t: out.append(1);break
            else:
                if c.High>hi+R: out.append(0);break
                if c.Low<lo-R and c.name>t: out.append(1);break
        break
    return out
def score(levels):
    h=n=0
    for day,lv in levels.items():
        g=d[d.index.date==pd.Timestamp(day).date()]
        for lo,hi in lv:
            r=react(g,lo,hi)
            if r: n+=1;h+=r[0]
    return h,n
h,n=score(L);print(f"Matar levels: held {h}/{n} = {h/n:.0%}")
random.seed(1);rs=[]
for k in range(300):
    RL={day:[(lo+o,hi+o) for (lo,hi) in lv for o in [random.choice([-1,1])*random.uniform(8,30)]] for day,lv in L.items()}
    a,b=score(RL); rs.append(a/b if b else 0)
rs.sort();print(f"random shifted levels: mean {sum(rs)/len(rs):.0%}, 90th pct {rs[270]:.0%}, share>=matar {sum(x>=h/n for x in rs)/len(rs):.0%}")
for day,(bt,at) in S.items():
    g=d[d.index.date==pd.Timestamp(day).date()];o=g.Open.iloc[0]
    def first(x):
        m=g[(g.Low<=x)&(g.High>=x)]
        return m.index[0].strftime("%H:%M") if len(m) else "-"
    print(day,f"open {o:.0f} hi {g.High.max():.0f} lo {g.Low.min():.0f} | base {bt}: {first(bt)} | alt {at}: {first(at)}")
