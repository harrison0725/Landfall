# Cedar Key vacancy / condition check, see eval/vacancy_check.md. Run with a scratch folder as the first argument.
import csv, io, json, sys, requests
sys.path.insert(0,'.')
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
from landfall import street
S=sys.argv[1]
rows=list(csv.DictReader(open('eval/field/cedar_key_buildings.csv')))
xs=[float(r['x']) for r in rows]; ys=[float(r['y']) for r in rows]
pad=0.0006
T=0.004
tiles=set()
for x,y in zip(xs,ys):
    for dx in (-pad,pad):
        for dy in (-pad,pad):
            tiles.add((int((x+dx)//T),int((y+dy)//T)))
print('tiles',len(tiles),flush=True)
def srch(t):
    return street.search((t[0]*T,t[1]*T,(t[0]+1)*T,(t[1]+1)*T),date(2023,1,1),date(2024,9,25),street.token())
with ThreadPoolExecutor(8) as ex: shots=[s for l in ex.map(srch,tiles) for s in l]
print('shots',len(shots),flush=True)
def one(r):
    picks=street.pick(shots,float(r['x']),float(r['y']),radius_m=35,per_building=2)
    kept=[]
    for k,p in enumerate(picks):
        f=f"{S}/pre/{r['FID']}_{k}.jpg"
        try:
            b=requests.get(p['url'],timeout=60).content
            img=street.view_toward(Image.open(io.BytesIO(b)).convert('RGB'),p['heading'],p['bearing'],p['is_pano'],fov=70)
            img.thumbnail((1024,1024)); img.save(f,'JPEG',quality=85)
            kept.append({k2:v for k2,v in p.items() if k2!='url'}|{'file':f})
        except Exception as e: print('fail',r['FID'],e)
    return r['FID'],kept
with ThreadPoolExecutor(8) as ex: out=dict(ex.map(one,rows))
json.dump(out,open(f'{S}/pre.json','w'),indent=0)
print('with photos',sum(bool(v) for v in out.values()),len(out))
