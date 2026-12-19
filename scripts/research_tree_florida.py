"""Refit the fallen-tree odds on Florida: insurance claims paid and FEMA-verified homes, four storms.

The fallen-tree odds (hazards.tree_chance) were fit in Lowndes County GA after Idalia, counting only homes near a
rated home, and their level ran high in Florida (scripts/research_low_wind_count.py). Here they are fit on Florida
itself. For each county in the top-20 tables of Florida OIR's storm pages, the homes really damaged are taken as:
residential claims paid (county claims closed or open with payment, x the storm's statewide residential share of
claims) plus homeowners without insurance whose damage FEMA verified (OpenFEMA IHP, repair amount > 0, no flood).
Paid claims include damage only a little over the deductible, and uninsured owners who never applied to FEMA are
missing, so this is a rough count of homes damaged, not a floor or a ceiling.

Landfall's count per county: the NSI sample of research_wind_dollars.py (scaled to Census county counts), the
storm's gust from Landfall's model (cached by research_low_wind_count.py), damage without trees from hazards.wind,
and the tree odds with each home's own tree cover (USFS/NLCD tree canopy 2022; trees.cover_at). Fitted: the tree
odds' level (log-odds shift) and tree-cover slope, minimizing the squared log ratio of Landfall's count to the real
one over counties whose median gust is 45-80 mph (where trees matter). The mobile-home term and gust weights stay.

Test: each storm left out in turn (fit on the other three). Bar, set before running: the held-out storm's miss
(median absolute log ratio over its counties) is smaller than with the shipped tree odds, in every storm.
Then FEMA's Idalia floor (scripts/research_tree_risk.py) is rerun at the fitted values and reported.

Writes eval/research/tree_florida.json and tree_florida.md.

  PYTHONPATH=. python scripts/research_tree_florida.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "eval" / "research"
RAW = ROOT / "data" / "research_raw"

GUST_BAND = (45, 80)
NOTE = """ the same gust gives very different claims from storm to storm. Orange County at about 60 mph:
Helene about 300 homes paid, Ian about 16,000 (Landfall: 3,300 and 2,800). Ian crawled across the state with a day of
rain, Milton spun up tornadoes, and Pinellas claims follow the surge; county claims mix all of these with wind and
trees. Fit on three storms, the odds come out higher than now (level +0.25 to +0.75) with no clear tree-cover slope,
and do worse than the shipped odds on Helene and Ian. So the tree odds stay as they are: Florida's county claims
can't separate fallen trees from rain, tornadoes and surge. Telling them apart needs house-level records (FEMA
inspections with a cause, or claims by cause), which are not public."""


def load():
    import build_idalia_check as bic
    import research_wind_dollars as rw
    from research_low_wind_count import FL_COUNTIES

    d = rw.sample()
    d["w"] = rw.weights(d)
    d["county"] = d["cbfips"].astype(str).str[2:5].map(FL_COUNTIES)
    d["mobile"] = d["occtype"].astype(str).str.startswith("RES2")
    p = RAW / "fl_nsi_sample_cover2022.npy"
    if not p.exists():
        from landfall import trees
        pts = list(zip(d["x"].round(5), d["y"].round(5)))
        cov = []
        for i in range(0, len(pts), 8000):
            cov += [np.nan if v is None else v for v in trees.cover_at(pts[i:i + 8000], 2022)]
            trees._CACHE.clear()
        np.save(p, np.array(cov, dtype=float))
    d["cover"] = np.load(p)
    claims = pd.read_csv(OUT / "oir_county_claims.csv")
    storms = []
    for name, st in rw.STORMS.items():
        z = np.load(RAW / f"low_wind_{st['id']}.npz")  # g, dm, nt from research_low_wind_count.py
        reg = pd.read_csv(RAW / f"ihp_owners_{st['dr']}.csv", dtype={"censusGeoid": str})
        m = (reg["residenceType"].isin(bic.HOMES) & (reg["homeOwnersInsurance"] == False) & (reg["rpfvl"] > 0)  # noqa: E712
             & (reg["floodDamage"] != True) & (reg["waterLevel"].fillna(0) == 0))  # noqa: E712
        reg = reg[m]
        fema = reg["censusGeoid"].astype(str).str.zfill(12).str[2:5].map(FL_COUNTIES).value_counts()
        share = st["residential_claims"] / st["claims"]
        c = claims[(claims["storm"] == name) & (claims["county"] != "All Other Counties")].set_index("county")
        real = (c["open_paid"] + c["closed_paid"]) * share + fema.reindex(c.index).fillna(0)
        storms.append({"storm": name, "g": z["g"], "nt": z["nt"], "real": real})
    return d, storms


def main() -> None:
    from landfall import hazards

    d, storms = load()
    t = hazards._table("tree_risk.json")
    gw = t["gust_weight"]
    w, cty, mob = d["w"].to_numpy(), d["county"].to_numpy(), d["mobile"].to_numpy().astype(float)
    cover = np.where(np.isfinite(d["cover"].to_numpy()), d["cover"].to_numpy(), t["typical_cover_pct"])

    def counties(st, shift, slope):
        g, nt = st["g"], st["nt"]
        ww = np.clip((g - gw["from_mph"]) / (gw["full_mph"] - gw["from_mph"]), 0, 1) * np.clip((gw["gone_mph"] - g) / (gw["gone_mph"] - gw["fade_from_mph"]), 0, 1)
        p = 1 / (1 + np.exp(-(t["a"] + shift + slope * cover / 100 + t["c"] * mob)))
        dm = 1 - (1 - nt) * (1 - ww * p)
        rows = []
        for k, real in st["real"].items():
            sel = cty == k
            if not sel.any():
                continue
            mg = float(np.median(g[sel]))
            rows.append({"county": k, "median_gust": round(mg), "real": round(float(real)),
                         "landfall": round(float((dm[sel] * w[sel]).sum())), "without_trees": round(float((nt[sel] * w[sel]).sum())),
                         "in_band": GUST_BAND[0] <= mg < GUST_BAND[1], "cover": round(float(np.average(cover[sel], weights=w[sel])), 1)})
        return rows

    def miss(rows):
        r = [abs(np.log(max(x["landfall"], 1) / max(x["real"], 1))) for x in rows if x["in_band"]]
        return float(np.median(r)) if r else float("nan")

    def sq(rows):
        return float(sum(np.log(max(x["landfall"], 1) / max(x["real"], 1)) ** 2 for x in rows if x["in_band"]))

    shifts = np.round(np.arange(-4.0, 1.01, 0.25), 2)
    slopes = np.round(np.arange(-1.0, 4.01, 0.5), 2)
    cache = {}

    def rows_at(i, sh, sl):
        k = (i, sh, sl)
        if k not in cache:
            cache[k] = counties(storms[i], sh, sl)
        return cache[k]

    def fit(idx):
        best = min(((sum(sq(rows_at(i, sh, sl)) for i in idx), sh, sl) for sh in shifts for sl in slopes))
        return best[1], best[2]

    shipped = (hazards.TREE_LEVEL_SHIFT, t["b"])
    loso = []
    for i, st in enumerate(storms):
        sh, sl = fit([j for j in range(len(storms)) if j != i])
        loso.append({"held_out": st["storm"], "shift": float(sh), "slope": float(sl), "counties": sum(x["in_band"] for x in rows_at(i, sh, sl)),
                     "miss_shipped": round(miss(counties(st, *shipped)), 3), "miss_fitted": round(miss(rows_at(i, sh, sl)), 3),
                     "miss_no_trees": round(miss([dict(x, landfall=x["without_trees"]) for x in rows_at(i, sh, sl)]), 3)})
    passes = all(x["miss_fitted"] < x["miss_shipped"] for x in loso)
    sh_all, sl_all = fit(range(len(storms)))
    res = {"made": "2026-12-18", "gust_band": GUST_BAND, "shipped": {"shift": shipped[0], "slope": shipped[1]},
           "fit_all": {"shift": float(sh_all), "slope": float(sl_all)}, "held_out": loso, "passes": bool(passes),
           "storms": [{"storm": st["storm"], "shipped": counties(st, *shipped), "fitted": rows_at(i, sh_all, sl_all)} for i, st in enumerate(storms)]}
    (OUT / "tree_florida.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    md = ["# Refitting the fallen-tree odds on Florida claims (Dec 18 2026)", "",
          "Made by `scripts/research_tree_florida.py`. Real homes damaged per county: OIR residential claims paid plus",
          "FEMA-verified uninsured homes. Landfall: NSI sample with each home's 2022 tree cover, Landfall's gusts. Fit: tree",
          f"odds level and tree-cover slope over counties with median gust {GUST_BAND[0]}-{GUST_BAND[1]} mph; each storm held out in turn.",
          f"Bar: smaller held-out miss than the shipped odds in every storm. Passes: **{'yes' if passes else 'no'}**.", "",
          "| Held out | Counties | Fit level | Fit cover slope | Miss, shipped | Miss, fitted | Miss, no trees |", "|---|---|---|---|---|---|---|"]
    md += [f"| {x['held_out']} | {x['counties']} | {x['shift']:+} | {x['slope']} | x{np.exp(x['miss_shipped']):.1f} | x{np.exp(x['miss_fitted']):.1f} | x{np.exp(x['miss_no_trees']):.0f} |" for x in loso]
    md += ["", "Miss = median factor between Landfall's count and the real one over the held-out storm's counties.", "",
           "Landfall / real, shipped odds, counties in the band:", ""]
    for st in res["storms"]:
        md.append(f"- {st['storm']}: " + ", ".join(f"{x['county']} {x['median_gust']} mph {x['landfall'] / max(x['real'], 1):.2f}"
                                               for x in sorted(st["shipped"], key=lambda x: x["median_gust"]) if x["in_band"]))
    md += ["", "What it means:" + NOTE]
    (OUT / "tree_florida.md").write_text("\n".join(md) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k != "storms"}, indent=1, default=float))


if __name__ == "__main__":
    main()
