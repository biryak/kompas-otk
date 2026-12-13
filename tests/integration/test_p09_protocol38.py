"""Live, re-pass of lessons 11-14 (protocol 38): a refused call that took the earlier result with it, and a side effect
nobody was told about. Only our own temporary documents."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import _plate, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def _counts(be, dh, n):
    from kompas_mcp.backends.com import cast
    v = be._views(be._drawing(dh)[0]).ViewByNumber(n)
    return (int(cast(v, "IDrawingContainer").Hatches.Count), int(cast(v, "ICutViewParam").CutsCount))


def test_refused_section_in_the_view_keeps_the_earlier_one(be, opened, tmp_path):
    """A second section in the view that KOMPAS refused deleted the first one (index 0 of the refused AddCut) with its
    hatching: half → ok (1 hatch), local → error, and the view had no section at all."""
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "top"], scale=1.0, x=120, y=150)["views"]
    f = vs[0]["number"]
    be.drw_add_local_cut(dh, f, mode="half", through=[0, 0, 10], line=[0, -30, 0, 30])
    assert _counts(be, dh, f) == (1, 1)
    # s287: the second cut takes its own number now and KOMPAS took this one too, empty; an outline off the view is
    # refused before anything is made
    with pytest.raises(Exception, match="outside view"):
        be.drw_add_local_cut(dh, f, mode="local", through=[20, 0, 10], center=[500, 500], radius=5)
    assert _counts(be, dh, f) == (1, 1)


def test_hidden_lines_and_projection_link_keep_the_view_without_a_caption(be, opened, tmp_path):
    """After hidden_lines / projection_link the view got a «(1:2)» caption nobody asked for."""
    from kompas_mcp.backends.com import cast
    _, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "top"], scale=0.5, x=120, y=150)["views"]
    top = vs[1]["number"]
    for kw in ({"hidden_lines": True}, {"projection_link": False}):
        be.drw_view_edit(dh, top, **kw)
        des = cast(be._views(be._drawing(dh)[0]).ViewByNumber(top), "IViewDesignation")
        assert not (des.ShowName or des.ShowScale or des.ShowAngle), kw
