"""Plan 09 п. 2.3–2.4: the server's own ГОСТ tables (data/gost, two passes over the standard's text) through
select(kind=normal_size | groove | center_hole | keyway | undercut). The expected numbers are cells the two passes
agreed on; the keys 8×7 and 10×8 also agree with ASCON's POLYNOM catalogue (s = s_max)."""
import json

import pytest

from kompas_mcp import gost
from kompas_mcp.errors import KompasMcpError


def test_every_table_has_its_source_edition_and_check():
    for n in ("6636", "8820", "14034", "23360", "10549"):
        d = gost.table(n)
        p = d["provenance"]
        assert d["standard"].startswith("ГОСТ") and d["edition"] and p["checked_on"] == "2026-11-23"
        assert p["pass1"]["source"] and p["pass2"]["source"] and "два независимых прохода" in p["method"]


def test_normal_size_row_and_neighbours():
    r = gost.lookup("normal_size", "47,3")
    assert r["rows"]["Ra40"] == {"exact": False, "below": 45, "above": 48} and r["in_row"] is None
    assert gost.lookup("normal_size", "50")["in_row"] == "Ra10"
    assert gost.lookup("normal_size", "14 Ra20")["rows"]["Ra20"]["exact"]          # both passes: 14 is in Ra20
    assert r["source"]["standard"] == "ГОСТ 6636-69" and "two independent passes" in r["note"]


def test_keyway_by_shaft_diameter():
    r = gost.lookup("keyway", "32")
    k = r["key"]
    assert (k["b"], k["h"], k["t1"], k["t2"], k["s_max"]) == (10, 8, 5.0, 3.3, 0.6)
    assert k["width_deviations"]["shaft_N9_lo"] < 0 and 40 in r["key_lengths_mm"]
    k8 = gost.lookup("keyway", "25")["key"]
    assert (k8["b"], k8["h"], k8["s_max"]) == (8, 7, 0.4)                          # POLYNOM: S = 0,4
    assert gost.lookup("keyway", "6")["key"]["b"] == 2                             # «от 6 до 8»: 6 included
    with pytest.raises(KompasMcpError):
        gost.lookup("keyway", "5")


def test_undercut_by_thread_and_pitch():
    r = gost.lookup("undercut", "M20x1.5 external")
    assert r["pitch_mm"] == 1.5 and r["type1_normal"]["f"] == 4 and r["type1_normal"]["df"] == 17.8
    i = gost.lookup("undercut", "P0.35 internal")
    assert i["chamfer"]["z_other"] == 0.3                                           # settled on the scan
    assert gost.lookup("undercut", "P0.5 internal")["type1_normal"]["f"] == 2.0     # «2,0*»: the footnote
    with pytest.raises(KompasMcpError):
        gost.lookup("undercut", "P0.33 external")


def test_center_hole_by_form_and_size():
    a = gost.lookup("center_hole", "A 2.5")
    assert a["hole"]["d1_ref"] == 5.3 and a["cone_angle_deg"] == 60
    f = gost.lookup("center_hole", "F M10")
    assert f["hole"]["d1_H14"] == 11.0
    assert gost.lookup("center_hole", "А 2.5")["form"] == "A"                     # Cyrillic А
    with pytest.raises(KompasMcpError):
        gost.lookup("center_hole", "A 2.7")


def test_groove_by_diameter():
    r = gost.lookup("groove", "40 outer")
    assert [g["b_isp_1_2"] for g in r["grooves"]] == [3] and r["grooves"][0]["d1"] == 39.5
    assert "d2" not in r["grooves"][0] and len(r["version_4"]) == 4
    assert gost.lookup("groove", "8 inner")["grooves"][0]["d2"] == 8.3
    assert len(gost.lookup("groove", "flat")["grooves"]) == 3


def test_bad_queries_say_the_form():
    for k, q in (("normal_size", "abc"), ("groove", "outer"), ("center_hole", "2.5"), ("keyway", "M10"),
                 ("undercut", "20")):
        with pytest.raises(KompasMcpError) as e:
            gost.lookup(k, q)
        assert "query" in str(e.value)
    json.dumps(gost.lookup("keyway", "100"), ensure_ascii=False)
