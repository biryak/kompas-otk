"""Live, re-pass of lessons 15-18 (protocol 39): a deleted section view left its cutting line behind. Only our own
temporary documents. (The wrong-file checks of asm_add_component / drw_create_views need a KOMPAS that has
mixed two files of one name up — it does not after a restart — and are covered by the normal paths here.)"""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import _plate, _views, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_delete_view_of_a_section_takes_its_cutting_line(be, opened, tmp_path):
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "top"], scale=1.0, x=80, y=180)["views"]
    front = vs[0]["number"]
    sec = be.drw_add_section(dh, front, [-50, 0, 50, 0], "А", "section")["section_view"]["number"]
    assert _views(be, dh)[front]["cut_lines"]
    r = be.drw_view_edit(dh, sec, delete_view=True)
    assert any(x["kind"] == "cut_line" and x["what"] == "А" for x in r["deleted"]), r
    assert not _views(be, dh)[front].get("cut_lines")


def test_a_file_asked_for_is_the_file_inserted(be, opened, tmp_path):
    """The path check that stops a same-named stranger passes the normal case (and a linked component names it)."""
    h, path = _plate(be, opened, tmp_path)
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    r = be.asm_add_component(asm, path)
    assert os.path.samefile(r["component"]["file"], path) and r["component"]["linked"]


def test_edit_part_says_when_the_variable_changed_nothing(be, opened, tmp_path):
    """edit_part that leaves the part as it was (the same value; a count tied to nothing): said, not a bare ok."""
    h, path = _plate(be, opened, tmp_path)
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    c = be.asm_add_component(asm, path, fixed=True)["created"][0]
    e = be.asm_edit(asm, "edit_part", c, variables={"L1": 80})
    assert any("mass did not change" in w for w in e["warnings"]), e
