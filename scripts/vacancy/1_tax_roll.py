# Cedar Key vacancy / condition check, see eval/vacancy_check.md. Run with a scratch folder as the first argument.
import csv, json, sys, requests
from concurrent.futures import ThreadPoolExecutor
U="https://services9.arcgis.com/Gh9awoU677aKree0/arcgis/rest/services/Florida_Statewide_Cadastral/FeatureServer/0/query"
F="PARCEL_ID,DOR_UC,JV_HMSTD,OWN_CITY,OWN_STATE,OWN_ZIPCD,PHY_ADDR1,PHY_CITY,IMP_QUAL,SALE_YR1,ACT_YR_BLT,JV,LND_VAL,ASMNT_YR,PREV_HMSTD"
rows=list(csv.DictReader(open('eval/field/cedar_key_buildings.csv')))
def q(r):
    for a in range(3):
        try:
            j=requests.get(U,params=dict(geometry=f"{r['x']},{r['y']}",geometryType="esriGeometryPoint",inSR=4326,spatialRel="esriSpatialRelIntersects",outFields=F,returnGeometry="false",f="json"),timeout=20).json()
            fs=j.get("features",[]); return r['FID'], (fs[0]['attributes'] if fs else None)
        except Exception as e: err=e
    return r['FID'], None
with ThreadPoolExecutor(8) as ex: out=dict(ex.map(q,rows))
json.dump(out,open(sys.argv[1],'w'))
print(sum(v is not None for v in out.values()), len(out))
