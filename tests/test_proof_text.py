"""The Proof tab's sentences (app/app.js proofBlock) say what evidence.json says.

Runs proofBlock in node with the real evidence.json; skipped where node isn't installed."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = json.loads((ROOT / "landfall/history/evidence.json").read_text())

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def proof(gust, kind="hurricane", evidence=None, cat="Category 3") -> str:
    js = (ROOT / "app/app.js").read_text()
    start = js.index("function proofBlock(")
    end = js.index("\nconst sqWhatIf")
    src = js[start:end]
    prog = (
        "const esc = (s) => String(s);\nlet sqTab = 'proof';\n"
        f"let evidence = {json.dumps(evidence or EVIDENCE)}, evidenceAsked = true;\n{src}\n"
        f"process.stdout.write(proofBlock({json.dumps(gust)}, {json.dumps(kind)}, {json.dumps(cat)}));"
    )
    out = subprocess.run(["node", "-e", prog], capture_output=True, text=True, check=True).stdout
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", out))


def test_square_in_a_band_names_its_band():
    t = proof(131)
    # the gust is the chosen category's, not a claim about a past storm (Cedar Key's Helene survey was 84-99 mph)
    assert "In a Category 3 hurricane (eye ashore at the nearest coast), this square gets about 131 mph gusts" in t
    b = next(r for r in EVIDENCE["wind_bands"] if r["from"] <= 131 < r["to"])
    assert f"{b['found']} of {b['houses']} houses with {b['from']} to {b['to']} mph gusts" in t


def test_gust_above_every_survey_says_so_and_names_the_strongest():
    t = proof(181)
    top = max(s["gust_max"] for s in EVIDENCE["surveys"])
    assert "stronger than any surveyed house got" in t and f"the strongest was {top} mph" in t
    assert "outside the surveyed winds (60 to 170" not in t  # the old sentence gave band edges, not what was surveyed
    assert "engineering curves alone" not in t  # the survey correction still applies above 170 mph


def test_gust_below_every_survey_says_weaker():
    t = proof(45)
    low = min(s["gust_min"] for s in EVIDENCE["surveys"])
    assert f"weaker than any surveyed house got (the weakest was {low} mph)" in t


def test_other_disaster_has_no_square_callout():
    t = proof(None, "tornado")
    assert "These checks are for hurricane wind" in t and "This square gets" not in t


def test_never_zero_percent_beside_a_count():
    ev = json.loads(json.dumps(EVIDENCE))
    ev["wind_bands"][2]["found"] = 1  # 1 of 642 houses
    t = proof(95, evidence=ev)
    assert "(0%)" not in t and "1 of 642 houses" in t


def test_center_line_answer_follows_the_numbers():
    t0 = EVIDENCE["track_bands"][0]
    all_ = sum(r["found"] for r in EVIDENCE["track_bands"]) / EVIDENCE["wind_only"]
    t = proof(None)
    assert ("Somewhat." in t) == (t0["found"] / t0["houses"] < 0.8 * all_)
    assert f"{t0['found']:,} of {t0['houses']:,} houses were damaged" in t


def test_idalia_section_reads_from_the_data():
    t = proof(131)
    I = EVIDENCE["idalia"]
    assert "Idalia 2023, a storm Landfall never learned from: did it expect at least what FEMA found?" in t
    low = [b for b in I["bands"] if b["landfall"] < b["floor"]]
    if low:
        assert f"against at least {sum(b['floor'] for b in low):,}" in t
        assert "a hint to confirm, not proof, and the odds are unchanged" in t
    assert "140+ mph gusts can't be checked with Idalia" in t


def test_no_idalia_no_section():
    e = dict(EVIDENCE)
    e.pop("idalia")
    assert "Idalia" not in proof(131, evidence=e)
