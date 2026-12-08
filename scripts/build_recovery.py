"""Measure lights-back time ahead of time for every red-alert cyclone,
earthquake and flood since 2012, for each country it touched, so the
recovery graph opens fast. Results go to landfall/history/timeline/recovery/
(the app measures anything else on demand and caches it).

Run: python scripts/build_recovery.py [--workers 4] [--alert red]
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from landfall import timeline  # noqa: E402

OUT = timeline.HERE / "recovery"


def one(ev: dict, iso3: str) -> str:
    path = OUT / f"{ev['id']}_{iso3}.json"
    if path.exists():
        return "kept"
    got = timeline._measure(ev, iso3)
    if got.get("status") == "no_data":
        return "no_data"
    path.write_text(json.dumps(got, separators=(",", ":")))
    return got["status"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--alert", default="red")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    known = set(timeline._losses()["names"])
    jobs = [(e, c) for e in timeline._gdacs_built()["events"]
            if e["type"] in ("TC", "EQ", "FL") and e["alert"] in a.alert.split(",") and e["lat"] is not None
            and e["from"] >= timeline.LIGHTS_START.isoformat() for c in e["iso3"] if c in known]
    print(len(jobs), "to measure", file=sys.stderr)
    with ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(one, e, c): (e["id"], c) for e, c in jobs}
        for i, f in enumerate(as_completed(futs)):
            try:
                print(i, *futs[f], f.result(), file=sys.stderr, flush=True)
            except Exception as err:  # noqa: BLE001
                print(i, *futs[f], "failed", err, file=sys.stderr, flush=True)
