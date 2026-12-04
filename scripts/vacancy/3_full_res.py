# Cedar Key vacancy / condition check, see eval/vacancy_check.md. Run with a scratch folder as the first argument.
import sys,json,io,requests;sys.path.insert(0,'.')
from concurrent.futures import ThreadPoolExecutor
from landfall import street
from PIL import Image
S=sys.argv[1];d=json.load(open(f'{S}/pre.json'));tok=street.token()
def one(p):
    try:
        j=street._get(p['image_id'],{'fields':'thumb_original_url'},tok)
        img=Image.open(io.BytesIO(requests.get(j['thumb_original_url'],timeout=90).content)).convert('RGB')
        v=street.view_toward(img,p['heading'],p['bearing'],True,fov=70)
        w,h=v.size; v=v.crop((0,int(h*0.2),w,h)); v.thumbnail((1280,1280)); v.save(p['file'],quality=85); return 1
    except Exception as e: return 0
ps=[p for v in d.values() for p in v]
with ThreadPoolExecutor(10) as ex: r=list(ex.map(one,ps))
print('hires',sum(r),len(ps))
