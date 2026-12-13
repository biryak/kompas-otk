"""Pure-Python pieces of the r3 cause 2-4 drawing work (perf b963134: they had live tests only)."""
import pytest

from kompas_mcp.backends.com_drawing import view_coords
from kompas_mcp.backends.com_drawing_dims import DrawingDimOps
from kompas_mcp.errors import KompasMcpError


def test_the_weld_sign_goes_to_kompass_special_sign_and_back():
    assert DrawingDimOps._special_signs("ГОСТ 5264-80-Т3-⊿4") == "ГОСТ 5264-80-Т3-@34~4"
    assert DrawingDimOps._unspecial_signs("ГОСТ 5264-80-Т3-@34~4") == "ГОСТ 5264-80-Т3-⊿4"
    assert DrawingDimOps._special_signs("без знака") == "без знака"


def test_the_roughness_method_is_checked():
    assert DrawingDimOps._rough_method(None, "x") == 1 and DrawingDimOps._rough_method("no_removal", "x") == 2
    with pytest.raises(KompasMcpError, match="method 'wavy'"):
        DrawingDimOps._rough_method("wavy", "objects[0]")


def test_a_rough_object_needs_text_and_both_points():
    ok = view_coords({"type": "rough", "x1": 100, "y1": 100, "x2": 130, "y2": 120, "text": "Ra 3,2"}, 0, 0, 0, 1.0,
                     420.0, 297.0)
    assert ok["type"] == "rough"
    with pytest.raises(KompasMcpError, match="needs text"):
        view_coords({"type": "rough", "x1": 1, "y1": 1, "x2": 2, "y2": 2}, 0, 0, 0, 1.0, 420.0, 297.0)


def test_fragments_of_a_sketch_are_checked_before_any_work(tmp_path):
    from kompas_mcp.backends.com_part_sketch import PartSketchOps
    ok = tmp_path / "f.frw"
    ok.write_bytes(b"x")
    PartSketchOps._check_fragments([{"file": str(ok), "x": 0, "y": 0, "variables": {"d": 1}, "explode": True}])
    for bad, msg in (({"file": str(ok), "x": 0}, r"fragments\[0\]"),
                     ({"file": str(ok), "x": 0, "y": 0, "bogus": 1}, "unknown"),
                     ({"file": str(tmp_path / "none.frw"), "x": 0, "y": 0}, "no existing .frw"),
                     ({"file": str(ok.with_suffix(".txt")), "x": 0, "y": 0}, "no existing .frw")):
        with pytest.raises(KompasMcpError, match=msg):
            PartSketchOps._check_fragments([bad])


def test_a_marking_sign_needs_text_and_is_checked_for_the_frame():
    ok = view_coords({"type": "marking", "x1": 100, "y1": 100, "x2": 130, "y2": 120, "text": "п.3"}, 0, 0, 0, 1.0,
                     420.0, 297.0)
    assert ok["type"] == "marking"
    with pytest.raises(KompasMcpError, match="needs text"):
        view_coords({"type": "marking", "x1": 1, "y1": 1, "x2": 2, "y2": 2}, 0, 0, 0, 1.0, 420.0, 297.0)
