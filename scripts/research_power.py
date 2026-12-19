"""Power outages after a hurricane: how many homes lose power and for how long, fit on Florida's real outages.

Real outages: Oak Ridge National Laboratory's EAGLE-I archive (Brelsford et al. 2024, Scientific Data; figshare
article 24237376): customers without power in each county every 15 minutes, 2014-2025, with its modeled customer
count per county (MCC.csv). Eleven Florida storms: Hermine and Matthew 2016, Irma 2017, Michael 2018, Sally 2020,
Ian and Nicole 2022, Idalia 2023, Debby, Helene and Milton 2024.

Per county and storm, from 1 day before to 14 days after the storm's closest pass (outages before the storm,
the median of the 7 days before, taken off):
  share out = most customers out at once / customers in the county
  hours out = customer-hours without power / most customers out at once (how long a home that lost power waited)
Wind: the county's median home gust from Landfall's storm model (climate.pass_by at the NSI sample homes of
research_wind_dollars.py).

Fit: share out = 1 / (1 + exp(-(a + b * gust))), weighted by customers; hours out = exp(c + d * gust), counties
with at least 5% out. Test: each storm left out in turn. Bar, set before running: the held-out storm's statewide
peak customers out within half to twice the real one in at least 9 of the 11 storms.

Writes eval/research/power.json, power.md and landfall/history/power.json (the fit the app uses).

  PYTHONPATH=. python scripts/research_power.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "eval" / "research"
RAW = ROOT / "data" / "research_raw"
EAG = RAW / "eaglei"

STORMS = [("AL092016", "Hermine 2016"), ("AL142016", "Matthew 2016"), ("AL112017", "Irma 2017"), ("AL142018", "Michael 2018"),
          ("AL192020", "Sally 2020"), ("AL092022", "Ian 2022"), ("AL172022", "Nicole 2022"), ("AL102023", "Idalia 2023"),
          ("AL042024", "Debby 2024"), ("AL092024", "Helene 2024"), ("AL142024", "Milton 2024")]
MIN_SHARE_FOR_HOURS = 0.05


def closest_utc(s: dict, lon: float, lat: float) -> pd.Timestamp:
    from research_station_gusts import closest_time
    return pd.Timestamp(s["start"]).tz_localize(None) + pd.Timedelta(hours=closest_time(s, lon, lat))


def outages(year: int) -> pd.DataFrame:
    d = pd.read_csv(EAG / f"fl_{year}.csv", dtype={"fips_code": str}, parse_dates=["run_start_time"])
    d["fips_code"] = d["fips_code"].str.zfill(5)
    return d.rename(columns={"sum": "customers_out"})  # 2023's file names the column "sum"


def county_rows() -> pd.DataFrame:
    import research_wind_dollars as rw
    from landfall import climate

    d = rw.sample()
    d["w"] = rw.weights(d)
    d["fips"] = d["cbfips"].astype(str).str[:5]
    mcc = pd.read_csv(EAG / "MCC.csv", encoding="utf-8-sig")
    mcc["fips"] = mcc["County_FIPS"].astype(str).str.zfill(5)
    cust = mcc.set_index("fips")["Customers"]
    cen = d.groupby("fips").apply(lambda x: pd.Series({"lon": np.average(x["x"], weights=x["w"]), "lat": np.average(x["y"], weights=x["w"])}),
                                  include_groups=False)
    tr = {s["id"]: s for s in climate.tracks()["storms"]}
    rows, cache = [], {}
    for sid, name in STORMS:
        s = tr[sid]
        p = RAW / f"power_gust_{sid}.npy"
        if p.exists():
            g = np.load(p)
        else:
            g = rw.gusts(sid, d["x"].to_numpy(), d["y"].to_numpy())
            np.save(p, g)
        d["g"] = g
        year = int(name[-4:])
        if year not in cache:
            cache = {year: outages(year)}
        o = cache[year]
        for f, x in d.groupby("fips"):
            if f not in cust.index:
                continue
            c = closest_utc(s, float(cen.loc[f, "lon"]), float(cen.loc[f, "lat"]))
            oc = o[o["fips_code"] == f].set_index("run_start_time")["customers_out"].sort_index()
            grid = pd.date_range(c.floor("15min") - pd.Timedelta(days=8), c.floor("15min") + pd.Timedelta(days=14), freq="15min")
            # one snapshot in a few comes in doubled (e.g. Miami-Dade 2017-09-11 02:15): an hour's running median drops those
            v = oc.groupby(level=0).sum().reindex(grid).fillna(0.0).rolling(5, center=True, min_periods=1).median()
            base = float(v[: c - pd.Timedelta(days=1)].median())
            w = (v[c - pd.Timedelta(days=1):] - base).clip(lower=0)
            peak = float(w.max())
            rows.append({"storm": name, "fips": f, "customers": float(cust[f]), "gust": float(np.median(x["g"])),
                         "share_out": min(peak / float(cust[f]), 1.0), "hours_out": float(w.sum() * 0.25 / peak) if peak > 0 else 0.0,
                         "peak_out": peak})
        print(name, flush=True)
    return pd.DataFrame(rows)


def fit_share(t: pd.DataFrame) -> tuple[float, float]:
    import statsmodels.api as sm
    X = sm.add_constant(t["gust"].to_numpy())
    m = sm.GLM(t["share_out"].to_numpy(), X, family=sm.families.Binomial(), freq_weights=t["customers"].to_numpy() / 1000).fit()
    return float(m.params[0]), float(m.params[1])


def fit_hours(t: pd.DataFrame) -> tuple[float, float]:
    u = t[(t["share_out"] >= MIN_SHARE_FOR_HOURS) & (t["hours_out"] > 0)]
    b, a = np.polyfit(u["gust"], np.log(u["hours_out"]), 1, w=np.sqrt(u["customers"]))
    return float(a), float(b)


def checked(loso: list[dict], bands: list[dict]) -> str:
    """The panel's plain words on how rough the fit is."""
    hi = [x for x in loso if x["ratio"] > 2]
    lo = [x for x in loso if x["ratio"] < 0.5]
    off = max(abs(x["share_real"] - x["share_fit"]) for x in bands)
    yr = lambda x: f"{x['storm']} {x['ratio']}x"  # noqa: E731
    return (f"Checked on {len(loso)} Florida hurricanes, 2016-2024, each left out of the fit in turn: the homes out across the state "
            f"came within half to twice the real count for {sum(x['inside'] for x in loso)} of {len(loso)}. It runs high for "
            f"{', '.join(yr(x) for x in hi)} and low for {', '.join(yr(x) for x in lo)}. Grouped by gust, the share out matches "
            f"the real counties within {round(100 * off)} points. Real counts: Oak Ridge EAGLE-I, customers out every 15 minutes.")


def main() -> None:
    p = RAW / "power_counties.csv"
    t = pd.read_csv(p, dtype={"fips": str}) if p.exists() else county_rows()
    t.to_csv(p, index=False)
    sig = lambda z: 1 / (1 + np.exp(-z))  # noqa: E731
    loso = []
    for _, name in STORMS:
        tr, te = t[t["storm"] != name], t[t["storm"] == name]
        a, b = fit_share(tr)
        c, dd = fit_hours(tr)
        pred = float((sig(a + b * te["gust"]) * te["customers"]).sum())
        real = float(te["peak_out"].sum())
        hrs_real = te[te["share_out"] >= MIN_SHARE_FOR_HOURS]
        loso.append({"storm": name, "real_peak_out": round(real), "predicted": round(pred), "ratio": round(pred / max(real, 1), 2),
                     "inside": bool(0.5 <= pred / max(real, 1) <= 2),
                     "hours_real_median": round(float(hrs_real["hours_out"].median()), 1) if len(hrs_real) else None,
                     "hours_predicted_median": round(float(np.exp(c + dd * hrs_real["gust"]).median()), 1) if len(hrs_real) else None})
    a, b = fit_share(t)
    c, dd = fit_hours(t)
    passes = sum(x["inside"] for x in loso) >= 9
    bands = []
    for lo, hi in ((0, 40), (40, 50), (50, 60), (60, 70), (70, 90), (90, 200)):
        u = t[(t["gust"] >= lo) & (t["gust"] < hi)]
        if len(u):
            bands.append({"from": lo, "to": hi, "counties": int(len(u)), "share_real": round(float(np.average(u["share_out"], weights=u["customers"])), 3),
                          "share_fit": round(float(np.average(sig(a + b * u["gust"]), weights=u["customers"])), 3),
                          "hours_real": round(float(u[u["share_out"] >= MIN_SHARE_FOR_HOURS]["hours_out"].median()), 1) if (u["share_out"] >= MIN_SHARE_FOR_HOURS).any() else None,
                          "hours_fit": round(float(np.exp(c + dd * u["gust"].median())), 1)})
    res = {"made": "2026-12-19", "fit": {"share_a": round(a, 4), "share_b": round(b, 5), "hours_c": round(c, 4), "hours_d": round(dd, 5)},
           "county_storms": int(len(t)), "held_out": loso, "passes": bool(passes), "bands": bands}
    (OUT / "power.json").write_text(json.dumps(res, indent=1) + "\n")
    hist = {"source": "Oak Ridge National Laboratory EAGLE-I county outages (figshare 24237376), 11 Florida hurricanes 2016-2024, "
                      "fit in scripts/research_power.py", **res["fit"], "min_share_for_hours": MIN_SHARE_FOR_HOURS,
            "checked": checked(loso, bands)}
    (ROOT / "landfall" / "history" / "power.json").write_text(json.dumps(hist, indent=1) + "\n")
    md = ["# Power outages after Florida hurricanes, fit and checked (Dec 19 2026)", "",
          "Made by `scripts/research_power.py`. Real: Oak Ridge EAGLE-I customers out per county every 15 minutes. Wind: the",
          "county's median home gust from Landfall's storm model.", "",
          f"Fit (all {len(STORMS)} storms): share out = 1 / (1 + exp(-({a:.3f} + {b:.4f} x gust))); hours out = exp({c:.3f} + {dd:.4f} x gust).", "",
          f"Each storm left out of the fit in turn. Bar: statewide peak customers out within half to twice the real one in 9 of 11. "
          f"Passes: **{'yes' if passes else 'no'}** ({sum(x['inside'] for x in loso)} of {len(loso)}).", "",
          "| Held out | Real peak out | Predicted | Ratio | Hours out, real (median county) | Predicted |", "|---|---|---|---|---|---|"]
    md += [f"| {x['storm']} | {x['real_peak_out']:,} | {x['predicted']:,} | {x['ratio']} | {x['hours_real_median']} | {x['hours_predicted_median']} |" for x in loso]
    md += ["", "| Gust | Counties | Share out, real | Fit | Hours out, real | Fit |", "|---|---|---|---|---|---|"]
    md += [f"| {x['from']}-{x['to']} mph | {x['counties']} | {x['share_real']:.0%} | {x['share_fit']:.0%} | {x['hours_real']} | {x['hours_fit']} |" for x in bands]
    (OUT / "power.md").write_text("\n".join(md) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k != "bands"}, indent=1))


if __name__ == "__main__":
    main()
