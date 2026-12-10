import pandas as pd, random
d=pd.read_csv("research/matar_spx5.csv",index_col=0,parse_dates=True)
d.index=pd.to_datetime(d.index,utc=True).tz_convert("America/New_York")
L={"2026-11-19":[(7464,7467),(7431,7431),(7402,7416),(7368,7377),(7340,7340),(7277,7288)],
"2026-11-20":[(7277,7288),(7176,7182),(7155,7155),(7087,7103),(7031,7031)],
"2026-11-24":[(7298,7307),(7237,7237),(7210,7210),(7176,7176),(7109,7115),(7055,7055)],
"2026-11-27":[(7361,7361),(7296,7307),(7272,7272),(7183,7210),(7094,7094)],
"2026-11-30":[(7415,7421),(7356,7368),(7296,7307),(7239,7239),(7155,7180)],
"2026-12-01":[(7421,7424),(7384,7384),(7344,7350),(7296,7307),(7266,7266)],
"2026-12-02":[(7470,7470),(7437,7437),(7417,7424),(7404,7404),(7384,7390),(7338,7345)],
"2026-12-03":[(7421,7432),(7401,7401),(7370,7370),(7339,7345),(7297,7308),(7276,7276)],
"2026-12-04":[(7476,7476),(7441,7441),(7421,7432),(7406,7406),(7370,7370),(7335,7345),(7297,7300)]}
# scenario: (base target, alt target)
S={"2026-11-19":(7377,7464),"2026-11-20":(7103,7176),"2026-11-24":(7115,7237),"2026-11-27":(7272,7361),
"2026-11-30":(7356,7239),"2026-12-01":(7384,7307),"2026-12-02":(7437,7370),"2026-12-03":(7308,7370),"2026-12-04":(7345,7421)}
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
