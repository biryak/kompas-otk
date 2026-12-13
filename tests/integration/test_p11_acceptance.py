"""Plan 11 G-12: the acceptance set — CORRECT sheets that must raise no warning or error, and the same kind of sheet
with one deliberate defect per case, each caught by its own finding code. This is the «правильные и испорченные листы»
item of the plan: a finding that stops firing makes this module red, and a false positive on a clean sheet does too.

The last test reports the metric G-11 asks for: the share of the reference sheets without false findings, and whether
every deliberate defect is caught."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os

import pytest
from p09_common import _plate, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]

METRICS: dict[str, list[dict[str, object]]] = {"clean": [], "defects": []}


def _sheet(be, opened, tmp_path, name):
    """A plate and an A3 drawing with a front view — the base of every case."""
    h, _ = _plate(be, opened, tmp_path, name)
    be.part_set_properties(h, marking=f"АБВ.{name[-2:].upper()}", name="Плита")   # the stamp takes them from the model
    be.material_apply(h, "Сталь 20 ГОСТ 1050-2013", 7.85)                          # not the default «Сталь 10»
    path = str(tmp_path / f"{name}.m3d")
    h = be.doc_save(h, path)["document"]["doc"]
    opened[0] = h
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]

    def face(q):
        return be.select(h, {"kind": "face", "surface_type": "plane", "expect_count": 1, **q}
                         )["candidates"][0]["topo"]
    return h, dh, front, path, face


def _bad(be, dh):
    return [(f["code"], f["severity"], f["message"][:60]) for f in be.doc_review(dh)["findings"]
            if f["severity"] in ("warning", "error")]


def _clean(be, dh, sheet: str) -> None:
    """A reference sheet: no warning and no error — and its outcome goes into the metric."""
    bad = _bad(be, dh)
    METRICS["clean"].append({"sheet": sheet, "bad": [x[0] for x in bad]})
    assert not bad, "\n".join(map(str, bad))


def _caught(be, dh, expected: str, case: str) -> None:
    """A defective sheet: the finding it was made for fires (the defect itself is recorded for the metric)."""
    codes = {x[0] for x in _bad(be, dh)}
    METRICS["defects"].append({"case": case, "expected": expected, "codes": sorted(codes)})
    assert expected in codes, f"{case}: {expected} not among {sorted(codes)}"


def test_a_correct_sheet_raises_no_warning_or_error(be, opened, tmp_path):
    """The clean reference: two dimensions set per 2.307 (outline rows), the TT without the heading and with the
    exact reference line, the roughness sign, the title block filled — no warning, no error."""
    _h, dh, front, _path, face = _sheet(be, opened, tmp_path, "acc_ok")
    be.drw_add_dimension(dh, front, [{"between": [face({"extreme": "min_x"}), face({"extreme": "max_x"})]},
                                     {"p1": [-40, -20, 20], "p2": [40, -20, 20], "suffix": "*"}])
    be.drw_tech_requirements(dh, lines=["1. Материал — Сталь 20 ГОСТ 1050-2013.",
                                        "2. *Размеры для справок."],
                             general_roughness={"text": "Ra 6,3"})
    be.drw_draw(dh, front, [{"type": "rough", "x1": 150, "y1": 150, "x2": 180, "y2": 160, "text": "Ra 6,3"}])
    _clean(be, dh, "плита")


def test_a_heading_over_the_technical_requirements_is_caught(be, opened, tmp_path):
    _h, dh, _front, _path, _face = _sheet(be, opened, tmp_path, "acc_tt")
    be.drw_tech_requirements(dh, lines=["Технические требования", "1. Материал — Сталь 20."])
    _caught(be, dh, "TT_HEADER", "заголовок ТТ")


def test_a_dimension_five_millimetres_off_the_contour_is_caught(be, opened, tmp_path):
    _h, dh, front, _path, face = _sheet(be, opened, tmp_path, "acc_dim")
    # offset_from=points leaves the line where the points put it: 5 mm from the plate's own edge
    be.drw_add_dimension(dh, front, [{"between": [face({"extreme": "min_x"}), face({"extreme": "max_x"})],
                                      "offset_from": "points", "offset": 5.0}])
    _caught(be, dh, "DIM_TO_CONTOUR_LT_10", "размер в 5 мм от контура")


def test_a_repeated_datum_letter_is_caught(be, opened, tmp_path):
    _h, dh, front, _path, _face = _sheet(be, opened, tmp_path, "acc_gdt")
    be.drw_draw(dh, front, [{"type": "base", "x1": 100, "y1": 190, "letter": "А", "x2": 100, "y2": 180},
                            {"type": "base", "x1": 140, "y1": 190, "letter": "А", "x2": 140, "y2": 180}])
    _caught(be, dh, "GDT_BASE_DUP", "буква базы дважды")


def test_a_reference_line_written_wrongly_is_caught(be, opened, tmp_path):
    _h, dh, _front, _path, _face = _sheet(be, opened, tmp_path, "acc_ref")
    be.drw_tech_requirements(dh, lines=["1. Материал — Сталь 20.", "* Размер для справок"])
    _caught(be, dh, "TT_REF_DIM_WORDING", "неверная строка справок")


def test_a_correct_shaft_drawing_is_quiet(be, opened, tmp_path):
    """G-12 reference 2 (вал): a revolved shaft, its drawing with ⌀ dimensions of the steps, the length between
    the end faces, roughness on the generatrix, the TT and the stamp from the model - no warning, no error."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "id": "p", "closed": True, "points": [
        [0, 0], [100, 0], [100, 20], [40, 20], [40, 15], [0, 15]]}])["created"][0]
    be.part_revolve(h, sk, axis="X")
    be.part_set_properties(h, marking="АБВ.010", name="Вал")
    be.material_apply(h, "Сталь 20 ГОСТ 1050-2013", 7.85)
    path = str(tmp_path / "вал.m3d")
    opened[-1] = h = be.doc_save(h, path)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, path, ["front"], scale=1.0, x=120, y=180)["views"][0]["number"]

    def face(q):
        return be.select(h, {"kind": "face", "expect_count": 1, **q})["candidates"][0]["topo"]
    cyl = face({"surface_type": "cylinder", "radius_mm": 20})     # ⌀40
    ends = [face({"surface_type": "plane", "extreme": "min_x"}), face({"surface_type": "plane", "extreme": "max_x"})]
    be.drw_add_dimension(dh, front, [{"kind": "diameter", "of": cyl, "offset": 30.0},
                                     {"between": ends, "offset": 20.0}])
    be.drw_tech_requirements(dh, lines=["1. Общие допуски по ГОСТ 30893.1 - m."],
                             general_roughness={"text": "Ra 6,3"})
    be.drw_set_stamp(dh, {})
    _clean(be, dh, "вал")


def test_a_correct_flange_drawing_is_quiet(be, opened, tmp_path):
    """G-12 reference 3 (фланец): a plate with a hole, its drawing with the ⌀ of the hole and the length and the
    thickness between opposite faces, the TT, roughness and the stamp - no warning, no error."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 80, "h": 50},
                                    {"type": "circle", "xc": 40, "yc": 25, "r": 5}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    be.part_set_properties(h, marking="АБВ.020", name="Фланец")
    be.material_apply(h, "Сталь 20 ГОСТ 1050-2013", 7.85)
    path = str(tmp_path / "фланец.m3d")
    opened[-1] = h = be.doc_save(h, path)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "left"], scale=1.0, x=120, y=180)["views"]
    front, left = vs[0]["number"], vs[1]["number"]

    def face(q):
        return be.select(h, {"kind": "face", "expect_count": 1, **q})["candidates"][0]["topo"]
    hole = face({"surface_type": "cylinder", "radius_mm": 5})
    thick = [face({"surface_type": "plane", "extreme": "min_z"}), face({"surface_type": "plane", "extreme": "max_z"})]
    width = [face({"surface_type": "plane", "extreme": "min_x"}), face({"surface_type": "plane", "extreme": "max_x"})]
    be.drw_add_dimension(dh, front, [{"kind": "diameter", "of": hole, "offset": 25.0},
                                     {"between": width, "offset": 15.0}])
    be.drw_add_dimension(dh, left, [{"between": thick, "offset": 15.0}])
    be.drw_tech_requirements(dh, lines=["1. Общие допуски по ГОСТ 30893.1 - m."],
                             general_roughness={"text": "Ra 6,3"})
    be.drw_set_stamp(dh, {})
    _clean(be, dh, "фланец")


def test_a_correct_body_drawing_is_quiet(be, opened, tmp_path):
    """G-12 reference 4 (корпус): a box with a pocket, its drawing with the width and the height on the front view,
    the depth on the top view, the TT, roughness and the stamp - no warning, no error."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 80, "h": 60}])["created"][0]
    be.part_extrude(h, sk, depth=30)
    pocket = be.sketch_create(h, "XY", [{"type": "rect", "x": 20, "y": 15, "w": 40, "h": 30}])["created"][0]
    be.part_extrude(h, pocket, depth=20, op="cut", direction="reverse")
    be.part_set_properties(h, marking="АБВ.040", name="Корпус")
    be.material_apply(h, "Сталь 20 ГОСТ 1050-2013", 7.85)
    path = str(tmp_path / "корпус.m3d")
    opened[-1] = h = be.doc_save(h, path)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, path, ["front", "top"], scale=1.0, x=120, y=180)["views"]
    front, top = vs[0]["number"], vs[1]["number"]

    def face(q):
        return be.select(h, {"kind": "face", "expect_count": 1, **q})["candidates"][0]["topo"]
    width = [face({"surface_type": "plane", "extreme": "min_x"}), face({"surface_type": "plane", "extreme": "max_x"})]
    height = [face({"surface_type": "plane", "extreme": "min_y"}), face({"surface_type": "plane", "extreme": "max_y"})]
    depth = [face({"surface_type": "plane", "extreme": "min_z"}), face({"surface_type": "plane", "extreme": "max_z"})]
    be.drw_add_dimension(dh, front, [{"between": width, "offset": 15.0}, {"between": height, "offset": 25.0}])
    be.drw_add_dimension(dh, top, [{"between": depth, "offset": 15.0}])
    be.drw_tech_requirements(dh, lines=["1. Общие допуски по ГОСТ 30893.1 - m."],
                             general_roughness={"text": "Ra 6,3"})
    be.drw_set_stamp(dh, {})
    _clean(be, dh, "корпус")


def test_a_correct_assembly_drawing_with_its_specification_is_quiet(be, opened, tmp_path):
    """G-12 reference 5 (СБ): two parts, the specification made from the assembly and an A3 assembly drawing with
    the position leaders for both components and the stamp from the assembly - no warning, no error."""
    parts = []
    for nm, mk, body in (("Плита", "АБВ.030", {"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}),
                         ("Палец", "АБВ.031", {"type": "circle", "xc": 0, "yc": 0, "r": 4})):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [body])["created"][0]
        be.part_extrude(h, sk, depth=10 if nm == "Плита" else 20)
        be.part_set_properties(h, marking=mk, name=nm)
        be.material_apply(h, "Сталь 20 ГОСТ 1050-2013", 7.85)
        path = str(tmp_path / f"{nm}.m3d")
        opened[-1] = be.doc_save(h, path)["document"]["doc"]
        parts.append(path)
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    be.asm_add_component(asm, parts[0], fixed=True)
    pin = be.asm_add_component(asm, parts[1])["created"][0]
    be.asm_edit(asm, "move", pin, origin=[30, 20, 10])
    be.part_set_properties(asm, marking="АБВ.100", name="Узел")
    asm_path = str(tmp_path / "Узел.a3d")
    opened[-1] = asm = be.doc_save(asm, asm_path)["document"]["doc"]
    spw = str(tmp_path / "Узел.spw")
    s = be.spec_create(asm, path=spw)
    opened.append(s["document"]["doc"])
    mass = be.inspect_model(asm, ["mass"])["mass"]["mass_kg"]
    assert mass > 0                                                           # the stamp cells come from the model
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    vs = be.drw_create_views(dh, asm_path, ["front", "top"], scale=1.0, x=120, y=180)["views"]
    be.drw_add_positions(dh, vs[1]["number"], [{"position": 1, "point": [10, 10, 10]},
                                               {"position": 2, "point": [30, 20, 30]}], side="right")
    before = {f["code"] for f in be.doc_review(dh)["findings"]}
    assert "ASSEMBLY_DOC_CODE" in before, before            # without the code the drawing is not an assembly one
    be.drw_set_stamp(dh, {"doc_code": "СБ"})                 # «АБВ.100 СБ», as the sample's form 1 has it
    _clean(be, dh, "СБ")


def test_a_document_is_saved_under_its_own_extension(be, opened, tmp_path):
    """Acceptance finding: KOMPAS writes an assembly saved as .m3d without complaint but leaves its PathName empty,
    so spec_create then says «the assembly has never been saved». doc_save refuses a suffix of another known kind."""
    from kompas_mcp.errors import KompasMcpError
    h, _ = _plate(be, opened, tmp_path, "acc_ext")
    with pytest.raises(KompasMcpError, match=r"a part is saved as \.m3d, not \.a3d"):
        be.doc_save(h, str(tmp_path / "part_as_assembly.a3d"))
    asm = be.doc_create("assembly")["document"]["doc"]
    opened.append(asm)
    with pytest.raises(KompasMcpError, match=r"an assembly is saved as \.a3d, not \.m3d"):
        be.doc_save(asm, str(tmp_path / "assembly_as_part.m3d"))


def test_the_acceptance_metrics():
    """Plan 11 G-11/G-12 metric, measured by the tests above (they run in this file's order): the share of the
    reference sheets with NO false finding must be 100 %, and every deliberate defect must be caught by its code."""
    clean = METRICS["clean"]
    defects = METRICS["defects"]
    assert len(clean) >= 5, f"reference sheets were not all built: {clean}"
    dirty = [c for c in clean if c["bad"]]
    share = 100.0 * (len(clean) - len(dirty)) / len(clean)
    assert not dirty, f"false findings on the reference sheets: {dirty}"
    assert len(defects) >= 4, f"the defect cases were not all run: {defects}"
    missed = [d for d in defects if d["expected"] not in d["codes"]]     # type: ignore[operator]
    assert not missed, f"the defects whose code did not fire: {missed}"
    print(f"\nacceptance metric: {len(clean)} reference sheets, {len(dirty)} with false findings "
          f"({share:.0f} % clean); {len(defects)} deliberate defects, {len(defects) - len(missed)} caught")

def test_a_hand_drawn_assembly_drawing_is_checked_against_its_own_specification(be, opened, tmp_path):
    """Verification 88 (the positions pass): a hand-drawn СБ has no model in its views, so the review used to skip its
    position leaders entirely — «0 POSITION_MISSING» was vacuous. Its own specification on the sheet is now read and
    the leaders are compared with it: one placed leader of two rows leaves the second position missing."""
    parts = []
    for nm, mk in (("Плита", "АБВ.030"), ("Палец", "АБВ.031")):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 40, "h": 30}])["created"][0]
        be.part_extrude(h, sk, depth=10)
        be.part_set_properties(h, marking=mk, name=nm)
        be.material_apply(h, "Сталь 20 ГОСТ 1050-2013", 7.85)
        path = str(tmp_path / f"{nm}.m3d")
        opened[-1] = be.doc_save(h, path)["document"]["doc"]
        parts.append(path)
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    be.drw_draw(dh, 0, [{"type": "rect", "x": 100, "y": 150, "w": 60, "h": 40},
                        {"type": "text", "x": 110, "y": 200, "text": "Плита", "height": 5}])
    be.spec_edit(dh, attach=parts)
    rows = be.spec_edit(dh, on_sheet=True)["rows"]
    first = next(r for r in rows if r.get("position"))
    be.drw_add_positions(dh, 0, [{"object": first["designation"], "point": [120.0, 160.0]}])
    fs = be.doc_review(dh)["findings"]
    missing = [f for f in fs if f["code"] == "POSITION_MISSING"]
    assert missing, [f["code"] for f in fs]
    assert first["position"] not in missing[0]["positions"], missing
    assert len(missing[0]["positions"]) == len(rows) - 1, (missing, rows)
