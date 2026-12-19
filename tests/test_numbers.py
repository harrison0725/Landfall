"""Every number in Landfall's estimates has a listed source (landfall/numbers.py)."""
from __future__ import annotations

import ast
import importlib
import json
from pathlib import Path

from landfall import numbers

ROOT = Path(__file__).resolve().parents[1]
MODULES = ["hazards", "climate", "simulate", "cost", "parcels", "odds", "drainage", "rain", "river", "trees", "tornadoes",
           "upkeep", "strengthen", "flood", "priority", "structures", "occupancy", "timeline", "survey", "debris", "displaced"]


def _value(name: str):
    mod, _, attr = name.partition(".")
    key = None
    if "[" in attr:
        attr, key = attr[:-1].split("[")
    v = getattr(importlib.import_module(f"landfall.{mod}"), attr)
    if key is not None:
        v = v[key]
    return json.loads(json.dumps(v, default=list))


def _jsonish(v):
    return json.loads(json.dumps(v))


def test_values_match_code():
    for n in numbers.NUMBERS:
        if n["value"] is None:  # a whole table of coefficients, checked by its own test
            _value(n["name"])
            continue
        got = _value(n["name"])
        if isinstance(got, dict) and all(k.isdigit() for k in got):
            got = {str(k): v for k, v in got.items()}
        assert got == _jsonish(n["value"]), f"{n['name']}: code has {got}, numbers.py says {n['value']}"


def test_every_entry_has_a_source_and_kind():
    for n in numbers.NUMBERS + numbers.TABLES:
        assert n["kind"] in numbers.KINDS, n
        assert len(n["source"]) >= 6, n
        if n["kind"] == "measured":
            assert n.get("script"), f"{n.get('name') or n['file']}: measured needs the script that measures it"
        if n.get("script"):
            assert (ROOT / n["script"]).exists(), n["script"]


def test_tables_exist():
    for t in numbers.TABLES:
        assert (ROOT / "landfall" / "history" / t["file"]).exists(), t["file"]


def test_no_unlisted_numbers():
    listed = {n["name"].split("[")[0] for n in numbers.NUMBERS} | set(numbers.OTHER)
    missing = []
    for m in MODULES:
        src = (ROOT / "landfall" / f"{m}.py").read_text()
        for node in ast.parse(src).body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            tg = node.targets[0] if isinstance(node, ast.Assign) else node.target
            names = [e.id for e in (tg.elts if isinstance(tg, ast.Tuple) else [tg]) if isinstance(e, ast.Name)]
            if not names or not all(x.strip("_").isupper() for x in names):
                continue
            if any(isinstance(x, ast.Constant) and isinstance(x.value, (int, float)) and not isinstance(x.value, bool) for x in ast.walk(node.value)):
                missing += [f"{m}.{x}" for x in names if f"{m}.{x}" not in listed]
    assert not missing, f"numbers with no listed source (add them to landfall/numbers.py): {missing}"


def test_few_assumptions_left():
    a = [n["name"] for n in numbers.NUMBERS if n["kind"] == "assumption"]
    # 2 left after Dec 18, plus the debris model's two class cutoffs (the Corps defines its classes in words only)
    assert len(a) <= 4, a
