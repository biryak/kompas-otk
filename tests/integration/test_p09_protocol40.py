"""Live, re-pass of lessons 19-22 (protocol 40): calls that answered ok and changed nothing. Only our own temporary
documents."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import _plate, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_hiding_the_current_layer_really_hides_it(be, opened):
    """The layer a line was drawn on is the current one; Visible=False read back but the line stayed on the sheet."""
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    be.drw_draw(dh, 0, [{"type": "line", "x1": 60, "y1": 100, "x2": 200, "y2": 100, "layer": "Слой А"}])
    shot0 = be.view_capture(dh)
    be.drw_view_edit(dh, 0, edit=[{"op": "layer", "name": "Слой А", "visible": False}])
    assert be.view_capture(dh) != shot0                       # the picture lost the line
    be.drw_view_edit(dh, 0, edit=[{"op": "layer", "name": "Слой А", "visible": True}])
    assert be.view_capture(dh) == shot0


def test_a_mirror_that_copied_nothing_says_so(be, opened):
    """A hole on the mirror plane mirrors onto itself: ok, volume and area as before — now a warning."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -25, "y": -15, "w": 50, "h": 30}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    hole = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 3}])["created"][0]
    cut = be.part_extrude(h, hole, op="cut", depth=10, direction="both")["created"][0]
    r = be.part_pattern(h, "mirror", [cut], plane="ZY")
    assert any("nothing was copied" in w for w in r.get("warnings", [])), r


def test_attaching_only_drawings_to_a_specification_warns(be, opened, tmp_path):
    """Three drawings attached: ok, and the page had one «Документация» row — the part rows come from model files."""
    dh = be.doc_create("drawing")["document"]["doc"]
    path = str(tmp_path / "sheet_p40.cdw")
    dh = be.doc_save(dh, path)["document"]["doc"]
    opened.append(dh)
    sh = be.doc_create("specification")["document"]["doc"]
    sh = be.doc_save(sh, str(tmp_path / "spec_p40.spw"))["document"]["doc"]
    opened.append(sh)
    r = be.spec_edit(sh, attach=[path])
    assert any("no model" in w for w in r.get("warnings", [])), r
