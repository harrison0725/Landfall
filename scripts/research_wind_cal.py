"""Is the hurricane wind calibration wrong at the two ends of the wind range?
A fair test of other forms of the survey correction (Dec 16).

The site's wind odds (landfall/hazards.py wind()) take Hazus and apply
logit(p) = a + b logit(Hazus) + c [built 2002+] + d [built 1976-2001]
(landfall/history/calibration.json, fit by scripts/research_eval.py), fading
back to Hazus between 100 mph (hazards.CAL_FROM_MPH) and 70 mph
(hazards.CAL_ZERO_MPH). In-sample (landfall/history/evidence.json) it runs
high at 80-90 mph and 140+ mph and far low at 60-80 mph.

Every form here is scored the same way as scripts/research_eval.py: each of
the 7 surveyed places is predicted with numbers fit WITHOUT it (leave one
place out), on the 3,992 houses whose roof rating reflects wind alone
(research_eval.wind_only), for "damaged" (roof DS2+ / StEER 2+).

The bar, written down before any form was scored: a form replaces today's only if
  1. held-out log loss is not worse: pooled over all houses AND the mean of
     the 7 places' log losses, each <= today's (4 decimals);
  2. the found-vs-expected count ratio at 80-90 mph AND at 140-170 mph both
     move closer to 1.0 (|ln ratio| smaller);
  3. no gust band gets worse by more than 10%: |ln ratio| may not grow by
     more than ln(1.1) in any band (the ratio moves no more than 10% further
     from 1).
AUC is reported but is not part of the bar. The badly-damaged odds are
reported for the forms that pass.

Also a sensitivity run without the 9 Irma houses at 60-80 mph that the NWS
storm surveys place inside tornado tracks (Rockledge EF1, 11 Sep 2017 01:14
UTC, 28.28 -80.69, NWS Melbourne PSH; Crescent Beach EF2, 11 Sep 04:15 UTC,
29.72 -81.23, NWS Jacksonville PSH): the ARA wind field has no tornadoes.

Run: python scripts/research_wind_cal.py   (writes eval/research/wind_cal.json)
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import research_eval as rev  # noqa: E402  (turns hazards' calibration off: Hazus odds are the input)

from landfall import hazards  # noqa: E402

BANDS = [(60, 80), (80, 90), (90, 100), (100, 110), (110, 120), (120, 130), (130, 140), (140, 170)]
OUT = ROOT / "eval" / "research" / "wind_cal.json"
# houses inside NWS-surveyed tornado tracks (see docstring): (lat, lon, radius in degrees)
TORNADO_SPOTS = [(28.278, -80.690, 0.01), (29.7217, -81.235, 0.01)]


# Measured peak gusts near the Irma 60-80 mph houses, 10-11 Sep 2017 (knots -> mph x 1.151).
# NWS Jacksonville and Melbourne Post-Tropical Cyclone Reports (PSHJAX 22 Sep 2017, PSHMLB 29 Sep 2017,
# via the Iowa Environmental Mesonet text archive); ASOS 1-minute METARs checked in the IEM ASOS archive.
STATIONS = [
    {"station": "4 NNW Vilano Beach (mesonet)", "lat": 30.02, "lon": -81.32, "gust_mph": 69, "note": "at the Ponte Vedra houses; stopped 11/0308 UTC, before the peak elsewhere"},
    {"station": "KSGJ St. Augustine airport ASOS", "lat": 29.97, "lon": -81.33, "gust_mph": 71, "note": "3 mi from the Ponte Vedra houses (map: 63 mph)"},
    {"station": "XLWS WeatherFlow Lewis, St. Johns", "lat": 29.91, "lon": -81.33, "gust_mph": 75, "note": "7 mi south of Ponte Vedra"},
    {"station": "SAUF1 C-MAN St. Augustine", "lat": 29.86, "lon": -81.26, "gust_mph": 84, "note": "elevated pier anemometer, not 10 m"},
    {"station": "XHSE WeatherFlow Crescent Beach Summerhouse", "lat": 29.71, "lon": -81.23, "gust_mph": 69, "note": "beside the 'St. Augustine' houses (map: 65 mph); EF2 tornado 1 SE Crescent Beach 11/0415 UTC"},
    {"station": "KNRB Mayport ASOS", "lat": 30.39, "lon": -81.42, "gust_mph": 87, "note": "28 mi north, nearer the strongest bands"},
    {"station": "XMER WeatherFlow Merritt Island SR528", "lat": 28.40, "lon": -80.66, "gust_mph": 94, "note": "9 mi from Rockledge (map: 78 mph); Rockledge EF1 tornado on Rockledge Drive 11/0114 UTC"},
    {"station": "XCOA WeatherFlow Cocoa Beach Club", "lat": 28.31, "lon": -80.63, "gust_mph": 83, "note": "4 mi from Rockledge; KMLB and KCOF ASOS failed"},
]


def _sm():
    import statsmodels.api as sm

    return sm


class Form:
    """One calibration form: design(X columns) from Hazus p, year, gust; plus
    the fade range applied at prediction time, as hazards.wind() does."""

    def __init__(self, name, cols, fade=(hazards.CAL_ZERO_MPH, hazards.CAL_FROM_MPH), fit_min=None, cap=None):
        self.name, self.cols, self.fade, self.fit_min, self.cap = name, cols, fade, fit_min, cap

    def X(self, p, year, gust):
        new, mid = rev._era(year)
        lg = rev._logit(p)
        cols = [np.ones(len(p)), lg, new, mid] + [f(gust, lg) for f in self.cols]
        return np.column_stack(cols)

    def fit(self, p, year, gust, y):
        m = np.ones(len(p), bool) if self.fit_min is None else gust >= self.fit_min
        return _sm().Logit(y[m], self.X(p[m], year[m], gust[m])).fit(disp=0).params

    def predict(self, params, p, year, gust):
        q = 1 / (1 + np.exp(-(self.X(p, year, gust) @ params)))
        if self.cap is not None:
            q = np.minimum(q, self.cap)
        if self.fade is None:
            return q
        lo, hi = self.fade
        w = np.clip((gust - lo) / (hi - lo), 0, 1)
        return p + w * (q - p)


def log_gust(g, lg):
    return np.log(g / 110.0)


def hinge(at, side):
    if side == "above":
        return lambda g, lg: np.maximum(0.0, g - at) / 10.0
    return lambda g, lg: np.maximum(0.0, at - g) / 10.0


def band(lo, hi):
    return lambda g, lg: ((g >= lo) & (g < hi)).astype(float)


def logit_hinge(k):
    """Hazus slope bends at logit(Hazus) = k: a smooth way to cap the top end."""
    return lambda g, lg: np.maximum(0.0, lg - k)


def slope_above(at):
    return lambda g, lg: lg * (g >= at)


FORMS = [
    Form("today: a + b logit(Hazus) + era, fade 70-100 mph", []),
    Form("+ log(gust)", [log_gust]),
    Form("+ log(gust), fade 60-90", [log_gust], fade=(60, 90)),
    Form("+ log(gust), no fade", [log_gust], fade=None),
    Form("+ hinge below 100 mph", [hinge(100, "below")]),
    Form("+ hinge above 130 mph", [hinge(130, "above")]),
    Form("+ hinges below 100 and above 130 mph", [hinge(100, "below"), hinge(130, "above")]),
    Form("+ band terms <90, >=140 mph", [band(0, 90), band(140, 999)]),
    Form("+ band terms <90, 90-100, >=140 mph", [band(0, 90), band(90, 100), band(140, 999)]),
    Form("+ separate Hazus slope above 130 mph", [slope_above(130)]),
    Form("+ bend in Hazus slope at Hazus p = 0.5", [logit_hinge(0.0)]),
    Form("+ bend in Hazus slope at Hazus p = 0.73", [logit_hinge(1.0)]),
    Form("+ bend in Hazus slope at Hazus p = 0.27", [logit_hinge(-1.0)]),
    Form("fade 80-100", [], fade=(80, 100)),
    Form("fade 80-110", [], fade=(80, 110)),
    Form("fade 70-110", [], fade=(70, 110)),
    Form("fade 60-90", [], fade=(60, 90)),
    Form("no fade", [], fade=None),
    Form("fit only on gusts >= 90 mph", [], fit_min=90),
    Form("cap at 0.60", [], cap=0.60),
    Form("cap at 0.55", [], cap=0.55),
    Form("+ log(gust), cap at 0.60", [log_gust], cap=0.60),
    Form("+ hinge above 130, fade 80-100", [hinge(130, "above")], fade=(80, 100)),
]


def evaluate(form: Form, d: dict) -> dict:
    places = d["place"]
    pred = np.full(len(places), np.nan)
    for pl in dict.fromkeys(places):
        te = places == pl
        tr = ~te
        params = form.fit(d["p"][tr], d["year"][tr], d["gust"][tr], d["y"][tr])
        pred[te] = form.predict(params, d["p"][te], d["year"][te], d["gust"][te])
    y, g = d["y"], d["gust"]
    per = {}
    for pl in dict.fromkeys(places):
        m = places == pl
        per[pl] = {"houses": int(m.sum()), "logloss": round(rev.logloss(y[m], pred[m]), 4), "auc": round(rev.auc(y[m], pred[m]), 3),
                   "found": int(y[m].sum()), "expected": round(float(pred[m].sum()), 1)}
    w = np.array([per[p]["houses"] for p in per])
    a = np.array([per[p]["auc"] for p in per])
    bands = []
    for lo, hi in BANDS:
        m = (g >= lo) & (g < hi)
        f, e = float(y[m].sum()), float(pred[m].sum())
        bands.append({"from": lo, "to": hi, "houses": int(m.sum()), "found": int(f), "expected": round(e, 1),
                      "ratio": round(e / f, 4) if f else None, "_r": e / f if f else None})
    return {"form": form.name, "logloss_pooled": round(rev.logloss(y, pred), 4),
            "logloss_mean_of_places": round(float(np.mean([per[p]["logloss"] for p in per])), 4),
            "auc_pooled": round(rev.auc(y, pred), 4),
            "auc_within_place": round(float(np.nansum(a * w) / w[~np.isnan(a)].sum()), 4),
            "bands": bands, "by_place": per, "_pred": pred}


def judge(old: dict, new: dict) -> dict:
    def err(b):
        return abs(math.log(max(b["_r"], 1e-9)))

    ob, nb = {(b["from"], b["to"]): b for b in old["bands"]}, {(b["from"], b["to"]): b for b in new["bands"]}
    ll = new["logloss_pooled"] <= old["logloss_pooled"] and new["logloss_mean_of_places"] <= old["logloss_mean_of_places"]
    ends = all(err(nb[k]) < err(ob[k]) for k in ((80, 90), (140, 170)))
    worse = [f"{k[0]}-{k[1]}" for k in ob if err(nb[k]) > err(ob[k]) + math.log(1.1)]
    return {"logloss_not_worse": ll, "both_ends_closer": ends, "bands_worse_over_10pct": worse, "passes": bool(ll and ends and not worse)}


def data(t, hz, keep):
    wo = rev.wind_only(t) & t["obs_roof_damaged"].notna().to_numpy() & keep
    return {"p": hz[0][wo], "ps": hz[1][wo], "year": t["year_built"].to_numpy()[wo], "gust": t["gust_mph"].to_numpy()[wo],
            "y": t["obs_roof_damaged"].to_numpy(float)[wo], "ys": t["obs_roof_severe"].to_numpy(float)[wo], "place": t["place"].to_numpy()[wo]}


def run_all(d) -> list[dict]:
    res = [evaluate(f, d) for f in FORMS]
    for r in res[1:]:
        r["vs_today"] = judge(res[0], r)
    return res


def severe(form: Form, d: dict) -> dict:
    dd = dict(d, p=d["ps"], y=d["ys"])
    r = evaluate(form, dd)
    return {k: v for k, v in clean_keys(r).items() if k in ("logloss_pooled", "logloss_mean_of_places", "auc_within_place", "bands")}


def tornado_houses(t) -> np.ndarray:
    m = np.zeros(len(t), bool)
    for la, lo, r in TORNADO_SPOTS:
        m |= ((t["lat"] - la).abs() < r).to_numpy() & ((t["lon"] - lo).abs() < r).to_numpy() & (t["event"] == "Irma 2017").to_numpy() & (t["gust_mph"] < 80).to_numpy()
    return m


def clean_keys(r: dict, drop=()) -> dict:
    out = {k: v for k, v in r.items() if k != "_pred" and k not in drop}
    out["bands"] = [{k: v for k, v in b.items() if k != "_r"} for b in r["bands"]]
    return out


def main() -> None:
    t = rev.load()
    hz = rev.hazus_wind(t)
    tor = tornado_houses(t)
    full = run_all(data(t, hz, np.ones(len(t), bool)))
    clean = run_all(data(t, hz, ~tor))
    out = {"bar": __doc__.split("The bar, ")[1].split("Also a sensitivity")[0].strip(),
           "houses": int(len(full[0]["_pred"])), "low_wind_stations": STATIONS, "tornado_houses_dropped_in_sensitivity": int(tor.sum()),
           "forms": [clean_keys(r) for r in full],
           "without_tornado_houses": [clean_keys(r, ("by_place",)) for r in clean]}
    d = data(t, hz, np.ones(len(t), bool))
    out["severe"] = {f.name: severe(f, d) for f in FORMS[:1] + [f for f, r in zip(FORMS, full) if r.get("vs_today", {}).get("passes")]}
    OUT.write_text(json.dumps(out, indent=1, default=float) + "\n")
    hdr = f"{'form':52s} {'LL pool':>8s} {'LL mean':>8s} {'AUCwp':>6s}  " + " ".join(f"{lo}-{hi}".rjust(7) for lo, hi in BANDS) + "  pass"
    for name, rs in (("ALL HOUSES", full), ("WITHOUT TORNADO HOUSES", clean)):
        print(name)
        print(hdr)
        for r in rs:
            j = r.get("vs_today")
            print(f"{r['form'][:52]:52s} {r['logloss_pooled']:8.4f} {r['logloss_mean_of_places']:8.4f} {r['auc_within_place']:6.3f}  "
                  + " ".join(f"{b['ratio']:7.3f}" for b in r["bands"])
                  + ("  " + ("PASS" if j["passes"] else f"no ({'LL' if not j['logloss_not_worse'] else ''}{' ends' if not j['both_ends_closer'] else ''}{' ' + ','.join(j['bands_worse_over_10pct']) if j['bands_worse_over_10pct'] else ''})") if j else ""))
    print("found:", " ".join(f"{b['found']:7d}" for b in full[0]["bands"]))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
