"""The result check of a replayed tutorial (tests/integration/tutorial_result.py): numbers of the built document
against the sample's, tolerance 0.001 % (owner's rule Р9)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))

from tutorial_result import compare_mass, verdict  # noqa: E402


def test_numbers_within_the_tolerance_pass_and_one_outside_fails():
    sample = {"volume_mm3": 158000.0, "mass_kg": 1.24, "name": "x", "valid": True}
    assert verdict(compare_mass({"volume_mm3": 158000.5, "mass_kg": 1.24}, sample)) == "passed"
    rows = compare_mass({"volume_mm3": 158003.37, "mass_kg": 1.24}, sample)      # lesson 1: +0.00213 %
    assert verdict(rows) == "failed"
    bad = [r for r in rows if not r["ok"]]
    assert [r["key"] for r in bad] == ["volume_mm3"] and 0.0021 < bad[0]["diff_pct"] < 0.0022


def test_a_point_is_judged_by_its_largest_coordinate_not_by_a_zero_one():
    sample = {"cog_mm": [0.0, 25.0, 0.0]}
    assert verdict(compare_mass({"cog_mm": [0.0001, 25.0, 0.0]}, sample)) == "passed"
    assert verdict(compare_mass({"cog_mm": [0.01, 25.0, 0.0]}, sample)) == "failed"


def test_a_named_key_one_side_lacks_fails_and_no_common_numbers_is_nothing():
    rows = compare_mass({"volume_mm3": 1.0}, {"volume_mm3": 1.0}, keys=["volume_mm3", "area_mm2"])
    assert [r["ok"] for r in rows] == [True, False] and verdict(rows) == "failed"
    assert verdict(compare_mass({"a": "text"}, {"b": 1.0})) == "nothing"
    assert verdict(compare_mass({"x": 0.0}, {"x": 0.0})) == "passed"
