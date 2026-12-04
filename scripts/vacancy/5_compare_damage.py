# Cedar Key vacancy / condition check, see eval/vacancy_check.md. Run with a scratch folder as the first argument.
import csv,json,sys,math
import numpy as np
S=sys.argv[1]
rows={r['FID']:r for r in csv.DictReader(open('eval/field/cedar_key_buildings.csv'))}
roll=json.load(open(f'{S}/roll.json')); cond=json.load(open(f'{S}/cond.json'))
def f(x):
    try: return float(x)
    except: return math.nan
recs=[]
for fid,r in rows.items():
    c=cond.get(fid); a=roll.get(fid)
    if not c or 'error' in c or not c.get('visible'): continue
    ds=f(r['DS_overall'])
    if math.isnan(ds): continue
    neg=sum(int(c.get(k) or 0) for k in ['overgrowth','roof','walls','structure','debris'])
    recs.append(dict(fid=fid,ds=ds,dmg=ds>=2,bad=ds>=4,res=r['occ_type']=='RES',zone=r['firmzone'],
        ffe=f(r['first_floor_ft']),yb=f(r['year_built']),neg=neg,cond=c['condition'],vac=c['looks_vacant'],
        hmst=bool(a and (a['JV_HMSTD'] or 0)>0), local=bool(a and (a['OWN_CITY'] or '').strip()=='CEDAR KEY'),
        outst=bool(a and (a['OWN_STATE'] or '').strip() not in ('FL','')), roofs=int(c.get('roof') or 0),opn=int(c.get('openings') or 0)))
print('n',len(recs))
def tab(name,key):
    print(f'\n{name}')
    g={}
    for r in recs: g.setdefault(key(r),[]).append(r)
    for k in sorted(g,key=str):
        v=g[k]; n=len(v)
        print(f'  {str(k):28s} n={n:4d}  damaged(DS2+)={sum(x["dmg"] for x in v)/n:5.1%}  bad(DS4+)={sum(x["bad"] for x in v)/n:5.1%}')
tab('AI condition',lambda r:r['cond'])
tab('AI looks vacant',lambda r:r['vac'])
tab('Neglect points (sum of 6 signs, 0-18)',lambda r:'0' if r['neg']==0 else '1-2' if r['neg']<=2 else '3+')
tab('Roof wear seen before storm',lambda r:r['roofs']>0)
tab('Boarded or broken openings (Idalia shuttering?)',lambda r:r['opn']>0)
tab('Vacant yes, excluding boarded-only',lambda r:r['vac']=='yes' and r['neg']>=2)
R=[r for r in recs if r['res']]
print('\nHOMES ONLY (RES)',len(R))
recs_all=recs; recs=R
tab('Homestead (owner lives there, 2026 roll)',lambda r:r['hmst'])
tab('Owner mails to',lambda r:'Cedar Key' if r['local'] else 'other state' if r['outst'] else 'elsewhere in FL')
tab('Flood zone',lambda r:r['zone'])
tab('Neglect points',lambda r:'0' if r['neg']==0 else '1-2' if r['neg']<=2 else '3+')
# logistic regression: dmg ~ neglect + VE + AE + ffe + pre1975 + homestead
import statsmodels.api as sm
X=[];y=[]
for r in recs:
    if math.isnan(r['ffe']): continue
    X.append([min(r['neg'],4),r['zone']=='VE',r['zone'].startswith('A'),r['ffe'],(not math.isnan(r['yb'])) and r['yb']<1975, math.isnan(r['yb']),r['hmst']]); y.append(r['dmg'])
X=sm.add_constant(np.array(X,float)); m=sm.Logit(np.array(y,float),X).fit(disp=0)
names=['const','neglect pts (cap 4)','VE','A zone','first floor ft','built pre-1975','year unknown','homestead']
print('\nLogit DS2+ (homes), n=',len(y))
for n_,b,p,ci in zip(names,m.params,m.pvalues,m.conf_int()): print(f'  {n_:22s} OR={math.exp(b):5.2f} ({math.exp(ci[0]):.2f}-{math.exp(ci[1]):.2f}) p={p:.3f}')
