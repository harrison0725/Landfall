# Cedar Key vacancy / condition check, see eval/vacancy_check.md. Run with a scratch folder as the first argument.
"""Rate each building's upkeep from pre-storm street photos (AI)."""
import base64, json, sys
sys.path.insert(0,'.')
from concurrent.futures import ThreadPoolExecutor
from landfall import agent
S=sys.argv[1]
PROMPT="""You look at street photos of one building, taken about a year before a hurricane. Judge how well it is kept up and whether anyone seems to live in or use it. Judge only the building closest to the middle of the photos; if the photos don't show a building clearly, say so.

Rate each sign 0 (none) to 3 (severe):
- "overgrowth": weeds, vines on the walls, uncut lawn, trees or brush grown over the house or driveway
- "openings": boarded, broken or missing windows or doors
- "roof": tarp, missing or curling shingles, holes, sagging roofline, moss
- "walls": peeling paint, rotted or missing siding, cracks, stains
- "structure": sagging porch or deck, leaning walls or stairs, damaged pilings
- "debris": junk, trash, abandoned cars or furniture in the yard

Signs someone lives in or uses it: cars parked, curtains or blinds, plants in pots, mowed lawn, lights, furniture on the porch, mailbox, open business. List what you see. An empty driveway or parking lot alone does not make a building look vacant (many are second homes or closed for the day): say "yes" only with clear neglect (boarded or broken openings, heavy overgrowth, a roof or walls left in disrepair), "maybe" for some neglect with no signs of use, else "no".

Answer only with JSON:
{"visible": true or false, "overgrowth": 0-3, "openings": 0-3, "roof": 0-3, "walls": 0-3, "structure": 0-3, "debris": 0-3,
 "lived_in_signs": [short strings], "condition": "good" | "fair" | "poor" | "derelict",
 "looks_vacant": "yes" | "maybe" | "no", "evidence": "one sentence"}"""
pre=json.load(open(f'{S}/pre.json'))
def one(item):
    fid,photos=item
    if not photos: return fid,None
    parts=[{"type":"text","text":PROMPT}]
    for i,p in enumerate(photos,1):
        parts.append({"type":"text","text":f"Photo {i}: taken {p['captured'][:10]}, {p['distance_m']:.0f} m away."})
        parts.append({"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+base64.b64encode(open(p['file'],'rb').read()).decode()}})
    for a in range(3):
        try:
            txt,model=agent.muse_chat("muse-spark",[{"role":"user","content":parts}],max_tokens=3000)
            s=txt[txt.find('{'):txt.rfind('}')+1]
            return fid,json.loads(s)|{"model":model}
        except Exception as e: err=str(e)[:200]
    return fid,{"error":err}
items=list(pre.items())
if len(sys.argv)>2: items=items[:int(sys.argv[2])]
with ThreadPoolExecutor(12) as ex: out=dict(ex.map(one,items))
json.dump(out,open(f'{S}/cond.json','w'),indent=0)
ok=[v for v in out.values() if v and 'error' not in v]
print('scored',len(ok),'errors',sum(1 for v in out.values() if v and 'error' in v))
