"""Live: cross-check of drawings and specifications against their model / assembly (the "proofreader" role from the
video review): hand-typed dimension values, unbound dimensions, closed model, specification vs assembly.
Only our own temporary documents."""

import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=103)


def _close(be, handles):
    for h in reversed(handles):
        try:
            be._resolve(h)[0].Close(0)
        except Exception:  # noqa: BLE001
            pass


def _codes(r):
    return [f["code"] for f in r["findings"]]


def test_drawing_crosscheck(be, tmp_path):
    from kompas_mcp.backends.com import as_list, cast
    handles = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 100, "h": 60}])
        be.part_extrude(h, sk["created"][0], depth=10)
        be.part_set_properties(h, marking="АБВГ.711141.020", name="Плита")
        model = str(tmp_path / "plate.m3d")
        h = be.doc_save(h, model)["document"]["doc"]
        handles.append(h)
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        front = be.drw_create_views(dh, model, ["front"], scale=1.0, x=60, y=180)["views"][0]["number"]
        be.drw_add_dimension(dh, front, [{"kind": "linear", "p1": [0, 0, 10], "p2": [100, 0, 10]},
                                         {"kind": "linear", "p1": [10, 20, 10], "p2": [40, 20, 10]}])
        r = be.doc_review(dh)
        assert "DIM_NOT_BOUND" in _codes(r)                    # the second one lies inside the face, not on edges
        assert "NOT_IN_MODEL" in _codes(r) and "DIM_TEXT_OVERRIDDEN" not in _codes(r)
        # a value typed by hand over the measured one
        d, _ = be._resolve(dh)
        coll = cast(cast(d, "IKompasDocument2D").ViewsAndLayersManager, "IViewsAndLayersManager").Views
        dim = as_list(cast(coll.ViewByNumber(front), "IDrawingContainer").Objects(9))[0]
        tx = cast(dim, "IDimensionText")
        tx.AutoNominalValue = False
        tx.NominalValue = 99.0
        cast(dim, "ILineDimension").Update()
        r = be.doc_review(dh)
        over = [f for f in r["findings"] if f["code"] == "DIM_TEXT_OVERRIDDEN"]
        assert len(over) == 1 and over[0]["measured"] == 100 and over[0]["severity"] == "error"
        assert "99" in over[0]["shown"]
        be._resolve(h)[0].Close(0)                              # the model closed -> stamp cannot be compared
        handles.remove(h)
        assert "MODEL_NOT_OPEN" in _codes(be.doc_review(dh))
    finally:
        _close(be, handles)


def test_specification_vs_assembly(be, tmp_path):
    handles = []
    try:
        files = []
        for nm, mk in (("Пластина", "АБВГ.741124.031"), ("Шайба", "АБВГ.758491.032")):
            h = be.doc_create("part")["document"]["doc"]
            sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])
            be.part_extrude(h, sk["created"][0], depth=3)
            be.part_set_properties(h, marking=mk, name=nm)
            h = be.doc_save(h, str(tmp_path / f"{nm}.m3d"))["document"]["doc"]
            be._resolve(h)[0].Close(0)
            files.append(str(tmp_path / f"{nm}.m3d"))
        a = be.doc_create("assembly")["document"]["doc"]
        handles.append(a)
        be.asm_add_component(a, files[0], fixed=True)
        be.asm_add_component(a, files[1])
        be.part_set_properties(a, marking="АБВГ.301261.030", name="Узел")
        a = be.doc_save(a, str(tmp_path / "Узел.a3d"))["document"]["doc"]
        handles[-1] = a
        s = be.spec_create(a, str(tmp_path / "Узел СП.spw"))["document"]["doc"]
        handles.append(s)
        r = be.doc_review(s)
        assert not [f for f in r["findings"] if f["severity"] == "error"], r
        be.asm_add_component(a, files[1])                       # one more washer, the spec is not rebuilt
        r = be.doc_review(s)
        codes = _codes(r)
        assert "ASSEMBLY_UNSAVED" in codes
        assert "SPEC_QUANTITY" in codes or "SPEC_ROW_MISSING" in codes, r
    finally:
        _close(be, handles)
