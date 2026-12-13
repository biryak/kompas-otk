"""Live, plan 09 (split from test_p09_frequent_asm, 03.12.2026): what is read and checked in an assembly and its
document set - fits and gaps, technology findings, fasteners, skeleton sizes, where used, change notices, dimension
chains, the ПЗ / ТУ table, rebuilding many drawings, joints and specifications. Our own temporary documents only;
ASCON's samples are COPIED to tmp_path."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)

import os
import shutil
from pathlib import Path

import pytest
from p09_common import _plate, _volume, be, opened  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


def test_fit_given_on_one_part_of_a_mate_is_named(be, opened, tmp_path):
    """Plan 09 п. 1.5 FIT_HALF_ONLY (s70): a shaft ⌀30 with a tolerance on R1 in a bush whose ⌀30 bore has none — the
    assembly review names the concentric mate (both / neither side toleranced: tests/unit/test_p09_review_noise)."""
    from kompas_mcp import review
    from kompas_mcp.backends.com import cast
    from kompas_mcp.backends.com_base import as_list, o3d_face

    def part(name, pts, dims):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "polyline", "id": "p", "closed": True, "points": pts}],
                              parametric=True, dimensions=dims)["created"][0]
        be.part_revolve(h, sk, axis="X")
        p = str(tmp_path / name)
        opened[-1] = h = be.doc_save(h, p)["document"]["doc"]
        return h, sk, p
    hs, sks, shaft = part("shaft.m3d", [[0, 0], [60, 0], [60, 15], [0, 15]], [
        {"type": "vertical", "a": "p.1:start", "b": "p.1:end", "var": "R1"}])
    be.variables_set(hs, [{"name": "R1", "obj": sks, "tolerance": {"field": "", "upper": 0.0075, "lower": 0.001}}])
    # lesson 17 step 3: what the text shows is read back (and set: show field | deviations | both)
    t = next(v for v in be.variables_list(hs, sks)["variables"] if v["name"] == "R1")["tolerance"]
    assert t["show"] == "deviations", t
    be.variables_set(hs, [{"name": "R1", "obj": sks, "tolerance": {"field": "k6", "upper": 0.0075, "lower": 0.001,
                                                                   "show": "field"}}])
    t = next(v for v in be.variables_list(hs, sks)["variables"] if v["name"] == "R1")["tolerance"]
    assert t["show"] == "field" and t["field"] == "k6", t
    # protocol 56 (A05, A23): a field given as text switched «deviations» to «both»; {field, show} without numbers
    # was KeyError 'upper'
    be.variables_set(hs, [{"name": "R1", "obj": sks, "tolerance": {"field": "", "upper": 0.0075, "lower": 0.001}}])
    be.variables_set(hs, [{"name": "R1", "obj": sks, "tolerance": "k6"}])
    t = next(v for v in be.variables_list(hs, sks)["variables"] if v["name"] == "R1")["tolerance"]
    assert t["show"] == "deviations" and t["field"] == "k6", t
    r = be.variables_set(hs, [{"name": "R1", "obj": sks, "tolerance": {"field": "k6", "show": "both"}}])
    t = next(v for v in be.variables_list(hs, sks)["variables"] if v["name"] == "R1")["tolerance"]
    assert t["show"] == "both" and t["upper_mm"] > t["lower_mm"], (t, r)
    be.variables_set(hs, [{"name": "R1", "obj": sks, "tolerance": {"field": "", "upper": 0.0075, "lower": 0.001}}])
    be.doc_save(hs, shaft)
    hb, skb, bush = part("bush.m3d", [[0, 15], [20, 15], [20, 25], [0, 25]], [
        {"type": "vertical", "a": "p.3:start", "b": "p.3:end", "var": "Rb"}])
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    be.asm_add_component(ah, shaft, fixed=True)
    be.asm_add_component(ah, bush)
    top = be._top_part(be._resolve(ah)[0])[1]
    cyl = []
    for i in range(top.Parts.Count):
        cyl += [f for f in as_list(cast(top.Parts.Part(i), "IFeature7").ModelObjects(o3d_face))
                if cast(f, "IFace").IsCylinder and abs(cast(f, "IFace").Radius - 15) < 1e-6][:1]
    m = top.MateConstraints.Add(4)                                  # concentric
    m.BaseObject1, m.BaseObject2 = cyl
    assert m.Update() and m.Valid

    def half():
        return [f for f in review.findings(be.asm_components(ah, light=True), handbook_materials=set())
                if f["code"] == "FIT_HALF_ONLY"]
    fs = half()
    assert len(fs) == 1 and fs[0]["diameter"] == 30 and "R1" in fs[0]["message"], fs
    assert "no variable sizes it" in fs[0]["message"]           # the bore is a sketch line at 15, Rb is the wall
    assert not [m2 for m2 in be.asm_components(ah)["mates"] if "fit" in m2]   # the full list stays as it was
    # plan 09 п. 3.3 (s74): the bush on the fixed shaft slides along X and turns about X; with its end face on the
    # shaft's it only turns
    def motions():
        c = next(c for c in be.asm_components(ah, light=True)["components"] if not c["fixed"])
        return sorted((x["move"], tuple(round(v, 6) for v in x.get("direction") or x["axis"])) for x in
                      c["free_motions"])
    assert motions() == [("rotate", (1, 0, 0)), ("translate", (1, 0, 0))]
    ends = []
    for i in range(top.Parts.Count):
        ends += [f for f in as_list(cast(top.Parts.Part(i), "IFeature7").ModelObjects(o3d_face))
                 if cast(f, "IFace").IsPlanar and abs(cast(f, "IFace").GetPoint(0.5, 0.5)[1]) < 1e-6][:1]
    m2 = top.MateConstraints.Add(0)                                 # coincident
    m2.BaseObject1, m2.BaseObject2 = ends
    assert m2.Update() and m2.Valid
    assert motions() == [("rotate", (1, 0, 0))]
    dof_f = [f for f in review.findings(be.asm_components(ah, light=True), handbook_materials=set())
             if f["code"] == "COMPONENT_DOF_OPEN"]
    assert dof_f and "turns about X" in dof_f[0]["message"], dof_f


def test_min_gaps_between_components_are_named(be, opened, tmp_path):
    """Plan 09 п. 3.1 (research 06 № 8): asm_check_collisions(min_gap_mm) names a pair closer than the limit (a
    shaft ⌀30 in a ⌀31 bore: 0,5 mm) at nominal sizes; a contact (0 mm) and a far pair are not gaps."""
    def part(name, pts):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "polyline", "id": "p", "closed": True, "points": pts}])["created"][0]
        be.part_revolve(h, sk, axis="X")
        p = str(tmp_path / name)
        opened[-1] = be.doc_save(h, p)["document"]["doc"]
        return p
    shaft = part("shaft.m3d", [[0, 0], [60, 0], [60, 15], [0, 15]])
    bush = part("bush.m3d", [[10, 15.5], [30, 15.5], [30, 25], [10, 25]])       # bore ⌀31 around the shaft
    ring = part("ring.m3d", [[60, 5], [65, 5], [65, 20], [60, 20]])             # on the shaft's end face: 0 mm
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    for p in (shaft, bush, ring):
        be.asm_add_component(ah, p, fixed=True)
    far = be.asm_add_component(ah, shaft)["created"][0]                     # a second shaft, 200 mm away
    be.asm_edit(ah, "move", far, origin=[200, 0, 0])
    r = be.asm_check_collisions(ah, min_gap_mm=1.0)
    got = [(g["a"]["name"], g["b"]["name"], g["gap_mm"]) for g in r["gaps"]]
    assert len(got) == 1 and abs(got[0][2] - 0.5) < 1e-3, r
    assert r["collision_count"] == 0 and not r["ok"] and r["pairs_measured"] < 6, r   # the far pairs not measured
    assert "nominal" in r["gap_note"]
    assert be.asm_check_collisions(ah, min_gap_mm=0.4)["gaps"] == []


def test_technology_findings_on_a_reference_housing(be, opened):
    """Plan 09 п. 2.6 (s72): a milled housing — a pocket with R2 inner corners and a 2 mm wall to the outside, a slot
    4 wide and 30 deep, a Ø10 hole 3 mm from a side — gives INNER_RADIUS_SMALL, WALL_THIN (wall, hole) and
    SLOT_DEEP by the user's thresholds, names the faces, changes nothing."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -50, "y": -30, "w": 100, "h": 60}])["created"][0]
    be.part_extrude(h, sk, depth=40)
    p = be.sketch_create(h, "XY", [{"type": "rect", "x": -30, "y": -15, "w": 60, "h": 43, "fillet": 2}])["created"][0]
    be.part_extrude(h, p, depth=30, op="cut", direction="reverse")
    s = be.sketch_create(h, "XY", [{"type": "rect", "x": 36, "y": -20, "w": 4, "h": 40}])["created"][0]
    be.part_extrude(h, s, depth=30, op="cut", direction="reverse")
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    be.part_hole(h, top, at=[-42, 0], diameter=10, depth=20)
    v0 = _volume(be, h)
    r = be.tech_check(h, wall_min_mm=4, inner_radius_min_mm=3, slot_depth_ratio_max=5, source="СТП (тест)")
    got = sorted((f["code"], f.get("what", ""), f.get("thickness_mm", f.get("radius_mm", f.get("ratio"))))
                 for f in r["findings"])
    assert got == [("INNER_RADIUS_SMALL", "", 2.0), ("SLOT_DEEP", "", 7.5), ("WALL_THIN", "hole_to_face", 3.0),
                   ("WALL_THIN", "wall", 2.0)], r["findings"]
    radii = next(f for f in r["findings"] if f["code"] == "INNER_RADIUS_SMALL")
    assert len(radii["faces"]) == 4 and radii["depth_mm"] == 30
    slot = next(f for f in r["findings"] if f["code"] == "SLOT_DEEP")
    assert (slot["width_mm"], slot["depth_mm"]) == (4, 30)
    f = be.select(h, {"kind": "face", "surface_type": "cylinder", "radius_mm": 2, "at": [-28, 28, 10]})
    assert f["count"] == 1
    assert be.tech_check(h, wall_min_mm=1.5, source="x")["findings"] == []
    assert _volume(be, h) == v0


def test_fastener_audit_on_a_reference_joint(be, opened, tmp_path):
    """Plan 09 п. 3.2 (s73): a base with M8 threaded holes 16 and 7 deep, a 10 mm plate with Ø9 clearance holes,
    three M8×25 screws (one part): 15 mm engaged (fine), 7 mm engaged (the shallow hole: under 1·d), one where the
    plate has no hole (perf 684f409: one screw part instead of two)."""
    def block(name, h_mm, holes):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -40, "y": -25, "w": 80, "h": 50}])["created"][0]
        be.part_extrude(h, sk, depth=h_mm)
        for x, kw in holes:
            top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                            )["candidates"][0]["topo"]
            be.part_hole(h, top, at=[x, 0], **kw)
        p = str(tmp_path / f"{name}.m3d")
        opened[-1] = be.doc_save(h, p)["document"]["doc"]
        return p

    def screw(name, length):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        s = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 4}])["created"][0]
        be.part_extrude(h, s, depth=length, direction="reverse")              # shank down from z = 0
        k = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 6.5}])["created"][0]
        be.part_extrude(h, k, depth=8)                                        # head up
        be.part_set_properties(h, name=name)
        p = str(tmp_path / f"screw{length}_{len(opened)}.m3d")
        opened[-1] = be.doc_save(h, p)["document"]["doc"]
        return p
    base = block("base", 20, [(-20, {"thread": "M8", "depth": 16}), (20, {"thread": "M8", "depth": 7})])
    plate = block("plate", 10, [(x, {"diameter": 9, "through": True}) for x in (-20, 20)])
    long_ = screw("Винт М8-6gx25 ГОСТ 11738-84", 25)
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    be.asm_add_component(ah, base, fixed=True)
    pl = be.asm_add_component(ah, plate)["created"][0]
    be.asm_edit(ah, "move", pl, origin=[0, 0, 20])
    for path, at in ((long_, [-20, 0, 30]), (long_, [20, 0, 30]), (long_, [0, 15, 30])):
        c = be.asm_add_component(ah, path)["created"][0]
        be.asm_edit(ah, "move", c, origin=at)
    r = be.asm_fasteners(ah, engage_min_d=1.0, source="СТП (тест)")
    assert r["fasteners_checked"] == 3 and r["ok_count"] == 1, r
    got = {(x["engagement_mm"], tuple(f["code"] for f in x["findings"])) for x in r["with_findings"]}
    assert got == {(7.0, ("FASTENER_ENGAGEMENT_SHORT",)), (0.0, ("FASTENER_NO_HOLE",))}, r["with_findings"]
    short_row = next(x for x in r["with_findings"] if x["engagement_mm"] == 7.0)
    kinds = [(h["component"], h["kind"], h["diameter"]) for h in short_row["holes"]]
    assert kinds[0][1:] == ("clearance", 9.0) and kinds[1][1] == "threaded", kinds


def test_skeleton_size_that_a_part_lost_is_named(be, opened, tmp_path):
    """Plan 09 п. 3.4 (research 06 п. 2.1): the skeleton «Каркас» holds H = 100 (shaft height); the housing has
    H = 100, the cover H = 98 — the assembly review names H with all three values; L of each part is not compared;
    B marked «общая» in a part read after another B is compared too."""
    from kompas_mcp import review

    def part(name, items):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 10}])["created"][0]
        be.part_extrude(h, sk, depth=5)
        be.part_set_properties(h, name=name)
        be.variables_set(h, items)
        p = str(tmp_path / f"{len(opened)}.m3d")
        opened[-1] = be.doc_save(h, p)["document"]["doc"]
        return p
    sk = part("Каркас", [{"name": "H", "value": 100, "note": "высота оси"}])
    body = part("Корпус", [{"name": "H", "value": 100, "note": "высота оси"}, {"name": "L", "value": 200, "note": "д"},
                           {"name": "B", "value": 62, "note": "база"}])
    cover = part("Крышка", [{"name": "H", "value": 98, "note": "высота оси"}, {"name": "L", "value": 40, "note": "д"}])
    # B is marked «общая» only in a part read AFTER the housing: the housing's B is read in a second pass
    stand = part("Опора", [{"name": "B", "value": 60, "note": "база между опорами, общая"}])
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    for p in (sk, body, cover, stand):
        be.asm_add_component(a, p, fixed=True)
    fs = [f for f in review.findings(be.asm_components(a, light=True), handbook_materials=set())
          if f["code"] == "VAR_MISMATCH"]
    assert sorted(f["variable"] for f in fs) == ["B", "H"], fs
    assert next(f for f in fs if f["variable"] == "H")["values"]["Крышка"] == 98
    assert next(f for f in fs if f["variable"] == "B")["values"] == {"Корпус": 62, "Опора": 60}, fs


def test_where_used_in_a_copy_of_the_reducer(be, tmp_path):
    """Plan 09 п. 3.5: the Reducer sample (a COPY): its shaft 078.505.0.0101.00 is used in the assembly
    078.505.9.0100.00, drawn in 078.505.0.0101.00.CDW and listed in the specification."""
    from kompas_mcp import review
    src = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Samples\Reducer")
    dst = tmp_path / "Reducer"
    shutil.copytree(src, dst)               # kompas-closed: a fresh copy, nothing of it is open in KOMPAS
    names = ["078.505.9.0100.00.A3D", "078.505.0.0101.00.M3D", "078.505.0.0101.00.CDW",
             "078.505.0.0102.00.CDW", "Reducer_078.505.9.0100.00.spw"]
    inv = be.set_inventory([str(dst / n) for n in names])["files"]
    shaft = next(f for f in inv if f["file"] == "078.505.0.0101.00.M3D")
    r = review.where_used(inv, shaft["designation"] or "078.505.0.0101.00")
    assert r["found"] == ["078.505.0.0101.00.M3D"], r
    assert [a["file"] for a in r["assemblies"]] == ["078.505.9.0100.00.A3D"], r
    # the sample's sheets are not associative (no model in their views): found by the designation
    assert {"file": "078.505.0.0101.00.CDW", "by": "designation", "of": "078.505.0.0101.00.M3D"} in r["drawings"], r
    assert r["specifications"] == ["Reducer_078.505.9.0100.00.spw"] or not shaft["designation"], r


class _DirectSup:
    """The server's supervisor without a worker process: the backend of this test process (own KOMPAS under -n,
    the user's otherwise) — the tool layer (jobs, doc_open, drw_rebuild) runs live in any mode."""
    def __init__(self, be):
        self.be, self.gen = be, be.gen

    async def call(self, method, params=None, **_kw):
        return getattr(self.be, method)(**(params or {}))

    async def close(self):
        pass


def test_rebuild_many_drawings_through_the_tool(be, opened, tmp_path):
    """Plan 09 п. 3.6 (perf cf895c5): drw_rebuild(files=[…]) through the server: the saved drawing of a plate whose
    model grew is opened, rebuilt, left open UNSAVED, and the answer counts the documents left open."""
    import asyncio

    from mcp.client import Client

    from kompas_mcp.policy import Policy
    from kompas_mcp.server import build_server
    h, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    be.drw_create_views(dh, path, ["front"], scale=1.0)
    dpath = str(tmp_path / "plate.cdw")
    opened[-1] = dh = be.doc_save(dh, dpath)["document"]["doc"]
    be._resolve(dh)[0].Close(0)                                      # closed: the tool opens it itself
    opened.remove(dh)
    ext = next(t for t in be.inspect_model(h, ["tree"])["tree"] if t["name"] == "Плита")
    be.feature_set(h, ext["obj"], {"depth": 30})
    be.doc_save(h, path)
    server = build_server(Policy(roots=(str(tmp_path),)), _DirectSup(be))

    async def go():
        async with Client(server) as c:
            r = await c.call_tool("drw_rebuild", {"files": [dpath]})
            sc = r.structured_content
            if sc.get("status") == "running":
                sc = (await c.call_tool("job_status", {"job_id": sc["job_id"], "wait_s": 60})).structured_content
            return sc
    sc = asyncio.run(go())
    assert sc["status"] == "done" and sc["open_documents"] >= 2, sc
    row = sc["results"][0]
    assert row["left_open"] and row["unsaved"], row
    d2 = next(d for d in be.doc_list()["documents"] if (d.get("path") or "").lower() == dpath.lower())
    opened.append(d2["doc"])
    assert d2["changed"] and be.modal_dialog() is None


def test_change_notice_draft_from_the_change_log(be, opened, tmp_path, monkeypatch):
    """Plan 09 п. 3.7: a variable changed through the server, then kompas_status(changes_export=…) writes the log
    and «…_извещение_черновик.xlsx» with the document, was 120 / became 125 and empty columns for people."""
    import asyncio
    import zipfile

    from mcp.client import Client

    from kompas_mcp.policy import Policy
    from kompas_mcp.server import build_server
    monkeypatch.setenv("KOMPAS_MCP_AUDIT_DIR", str(tmp_path / "audit"))       # not the user's change log
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 10}])["created"][0]
    be.part_extrude(h, sk, depth=5)
    be.variables_set(h, [{"name": "L", "value": 120, "note": "длина"}])
    server = build_server(Policy(roots=(str(tmp_path),)), _DirectSup(be))
    out = tmp_path / "log.xlsx"

    async def go():
        async with Client(server) as c:
            await c.call_tool("kompas_status", {"remark": "НК-2: L не из ряда"})      # plan 09 п. 3.8
            r = await c.call_tool("variables_set", {"doc": h, "items": [{"name": "L", "value": 125}]})
            assert not r.is_error, r
            await c.call_tool("kompas_status", {"remark": ""})
            return (await c.call_tool("kompas_status", {"changes_export": str(out)})).structured_content
    sc = asyncio.run(go())
    draft = tmp_path / "log_извещение_черновик.xlsx"
    assert sc["changes"] >= 1 and out.exists() and draft.exists(), sc
    with zipfile.ZipFile(draft) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "Изменены переменные" in xml and "125" in xml and "ЧЕРНОВИК ИИ" in xml, xml[:2000]
    with zipfile.ZipFile(tmp_path / "log_замечания.xlsx") as z:                  # the remarks table, п. 3.8
        rem = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "НК-2: L не из ряда" in rem and "предложено" in rem and sc.get("remarks"), rem[:2000]


def test_dimension_chain_from_the_model_tolerances(be, opened, tmp_path):
    """Plan 09 п. 4.1: inspect_check(chain=…) through the server — W = 80 +0.1/0 from the sketch's driving dimension,
    B = 30 ±0.05 given as numbers: A0 = 50 +0.15/-0.05 by maximum-minimum, as by hand."""
    import asyncio

    from mcp.client import Client

    from kompas_mcp.policy import Policy
    from kompas_mcp.server import build_server
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "polyline", "id": "p", "closed": True,
                                     "points": [[0, 0], [80, 0], [80, 40], [0, 40]]}], parametric=True,
                          dimensions=[{"type": "horizontal", "a": "p.0:start", "b": "p.0:end", "var": "W"}]
                          )["created"][0]
    be.part_extrude(h, sk, depth=10)
    be.variables_set(h, [{"name": "W", "obj": sk, "tolerance": {"upper": 0.1, "lower": 0.0}}])
    server = build_server(Policy(roots=(str(tmp_path),)), _DirectSup(be))

    async def go():
        async with Client(server) as c:
            r = await c.call_tool("inspect_check", {"doc": h, "chain": [
                {"var": "W", "obj": sk, "dir": "+"},
                {"name": "B", "nominal": 30, "upper": 0.05, "lower": -0.05, "dir": "-"}]})
            return r.structured_content
    sc = asyncio.run(go())
    c = sc["closing"]
    assert (c["nominal"], c["upper"], c["lower"]) == (50, 0.15, -0.05), sc
    assert sc["links"][0]["nominal"] == 80 and "no_tolerance" not in sc, sc


def test_data_table_of_a_copy_of_the_reducer(be, tmp_path):
    """Plan 09 п. 4.3: the ПЗ / ТУ table of the Reducer sample (a COPY): the shaft has its material, a mass and a box,
    and the assembly it goes into."""
    import zipfile

    from kompas_mcp import review
    src = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Samples\Reducer")
    dst = tmp_path / "Reducer"
    shutil.copytree(src, dst)               # kompas-closed: a fresh copy, nothing of it is open in KOMPAS
    names = ["078.505.9.0100.00.A3D", "078.505.0.0101.00.M3D", "078.505.0.0102.00.M3D"]
    inv = be.set_inventory([str(dst / n) for n in names], data=True)["files"]
    shaft = next(f for f in inv if f["file"] == "078.505.0.0101.00.M3D")
    assert shaft["material"] and (shaft["mass_kg"] or 0) > 0 and len(shaft["box_mm"]) == 3, shaft
    out = review.set_data_xlsx(inv, tmp_path / "data.xlsx")
    with zipfile.ZipFile(out) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert shaft["material"] in xml and "078.505.9.0100.00" in xml, xml[:1500]


def test_data_table_leaves_a_changed_open_model_alone(be, opened, tmp_path):
    """Perf c38ded7 P2: the ПЗ / ТУ table read an OPEN, changed model with a МЦХ refresh (SetMaterial + Update); its
    drawing then asked «Перестроить чертеж?». Now an open document is read as it is, with a note on its mass; the
    drawing activated afterwards asks nothing and the model's change stays unsaved, untouched."""
    h, path = _plate(be, opened, tmp_path)
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    be.drw_create_views(dh, path, ["front"], scale=1.0)
    dpath = str(tmp_path / "plate.cdw")
    opened[-1] = dh = be.doc_save(dh, dpath)["document"]["doc"]
    be.variables_set(h, [{"name": "Lx", "value": 5, "note": "изменение без сохранения"}])
    assert be._resolve(h)[0].Changed
    inv = be.set_inventory([path, dpath], data=True)["files"]
    row = next(f for f in inv if f["file"] == "plate.m3d")
    assert row.get("mass_note") and row["mass_kg"], row
    be._resolve(dh)[0].Active = True                                # the drawing comes forward
    assert be.modal_dialog() is None
    assert be._resolve(h)[0].Changed                                 # still the user's unsaved change


def test_a_component_hidden_in_the_model_is_named_for_a_section_of_the_assembly(be, opened, tmp_path):
    """Recheck E, Л2: drw_add_section from a view of an assembly with a hidden component answered ok without a word
    (the section lacked the component and its hatching). Now the warning names it."""
    def cyl(name):
        d = be.doc_create("part")["document"]["doc"]
        opened.append(d)
        sk = be.sketch_create(d, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 10}])["created"][0]
        be.part_extrude(d, sk, depth=30)
        path = str(tmp_path / name)
        opened[-1] = be.doc_save(d, path)["document"]["doc"]
        return path
    pa, pb = cyl("a.m3d"), cyl("b.m3d")
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    be.asm_add_component(ah, pa, fixed=True)
    cb = be.asm_add_component(ah, pb)["created"][0]
    be.doc_display(ah, hide=[cb])
    ap = str(tmp_path / "asm.a3d")
    opened[-1] = be.doc_save(ah, ap)["document"]["doc"]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, ap, ["front"], scale=1.0, x=210, y=150)["views"][0]["number"]
    r = be.drw_add_section(dh, front, [-20, 0, 20, 0], letter="А")
    assert any("hidden in the model" in w for w in r.get("warnings", [])), r
    assert not any("hidden_lines=true" in w for w in r.get("warnings", [])), r     # s199: done by the server now


def test_the_mass_of_an_open_assembly_says_when_a_saved_part_is_not_in_it_yet(be, opened, tmp_path):
    """Л7 (lessons 7, 12): after a part of an open assembly was changed and SAVED, inspect_model(mass) of the assembly
    still gave the old numbers as «fresh». Now it carries a warning until asm_edit(rebuild)."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    ex = be.part_extrude(h, sk, depth=10)["created"][0]
    path = str(tmp_path / "blk.m3d")
    h = opened[-1] = be.doc_save(h, path)["document"]["doc"]
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    be.asm_add_component(ah, path, fixed=True)
    assert "warning" not in be.inspect_model(ah, ["mass"])["mass"]
    be.feature_set(h, ex, {"depth": 20})
    be.doc_save(h)
    m = be.inspect_model(ah, ["mass"])["mass"]
    assert "saved after this assembly was read" in m.get("warning", ""), m
    be.asm_edit(ah, "rebuild")
    assert "warning" not in be.inspect_model(ah, ["mass"])["mass"]


def test_spec_create_overwrite_does_not_double_the_rows_the_model_gives(be, opened, tmp_path):
    """Lesson 33 re-pass: spec_create(overwrite=true) put the old specification's free rows back — among them the rows
    the MODEL gives (a bought part with spec_section=other) — and they stood twice. Now each once; a row typed by
    spec_edit stays once too."""
    def part(name, section):
        d = be.doc_create("part")["document"]["doc"]
        opened.append(d)
        sk = be.sketch_create(d, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
        be.part_extrude(d, sk, depth=10)
        be.part_set_properties(d, marking=f"АБВГ.{name}", name=f"Изделие {name}")
        if section:
            be.part_spec_section(d, section)
        path = str(tmp_path / f"{name}.m3d")
        opened[-1] = be.doc_save(d, path)["document"]["doc"]
        return path
    pa, pb = part("001", None), part("002", "other")
    ah = be.doc_create("assembly")["document"]["doc"]
    opened.append(ah)
    be.asm_add_component(ah, pa, fixed=True)
    be.asm_add_component(ah, pb)
    asm = str(tmp_path / "asm.a3d")
    opened[-1] = be.doc_save(ah, asm)["document"]["doc"]
    spw = str(tmp_path / "asm.spw")
    first = be.spec_create(opened[-1], spw)
    opened.append(first["document"]["doc"])
    be.spec_edit(first["document"]["doc"], add=[{"section": "Прочие изделия", "name": "Изделие 002"},
                                                {"section": "Материалы", "name": "Герметик Анатерм-6В"}])
    be.doc_save(first["document"]["doc"])
    second = be.spec_create(opened[-2], spw)          # the same file again: the old one is replaced
    opened.append(second["document"]["doc"])
    names = [r["name"] for r in second["rows"]]
    assert names.count("Изделие 002") == 1 and names.count("Герметик Анатерм-6В") == 1, names


def test_a_drawing_keeps_its_own_specification_with_attached_parts(be, opened, tmp_path):
    """Lessons 10-13 re-pass (recipes 13-14): spec_edit(attach=[…]) on a DRAWING makes its subordinate specification
    and a «Детали» object per .m3d with the file attached; the rows are read back."""
    paths = []
    for n in ("a", "b"):
        d = be.doc_create("part")["document"]["doc"]
        opened.append(d)
        sk = be.sketch_create(d, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
        be.part_extrude(d, sk, depth=10)
        be.part_set_properties(d, marking=f"АБВ.00{n}", name=f"Деталь {n}")
        p = str(tmp_path / f"{n}.m3d")
        opened[-1] = be.doc_save(d, p)["document"]["doc"]
        paths.append(p)
    # a DRAWING among the attached documents brings its «Формат» into the row (lesson 12, pass 76)
    ddh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(ddh)
    be.drw_create_views(ddh, paths[0], ["front"], scale=1.0, x=80, y=150)
    dpath = str(tmp_path / "a.cdw")
    opened[-1] = be.doc_save(ddh, dpath)["document"]["doc"]
    paths = [*paths, dpath]
    dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
    opened.append(dh)
    r = be.spec_edit(dh, attach=paths)
    assert [(x["designation"], x["name"], x["quantity"]) for x in r["rows"][:2]] == [
        ("АБВ.00a", "Деталь a", "1"), ("АБВ.00b", "Деталь b", "1")], r
    assert [x.get("format") for x in r["rows"] if x.get("format")] == ["A3"], r
    with pytest.raises(Exception, match="attach only"):
        be.spec_edit(dh, add=[{"section": "Детали", "name": "x"}])


def test_a_thread_in_its_tapped_hole_is_a_joint_not_an_interference(be, opened, tmp_path):
    """Lesson 18 (protocols 39, 46; s204): a cosmetic thread M14 in a tapped hole Ø11.835 read 439 mm3 of
    intersection — KOMPAS's «учитывать резьбу» (ICollision.CheckThreads) counts the threaded joint as 0: named apart
    as thread_joints, the check is ok."""
    hp = be.doc_create("part")["document"]["doc"]
    opened.append(hp)
    sk = be.sketch_create(hp, "XY", [{"type": "rect", "x": -20, "y": -20, "w": 40, "h": 40}])["created"][0]
    be.part_extrude(hp, sk, depth=10)
    top = be.select(hp, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    be.part_hole(hp, top, at=[0, 0, 10], diameter=11.835, through=True, thread="M14")
    pp = str(tmp_path / "plate_thr.m3d")
    opened[-1] = be.doc_save(hp, pp)["document"]["doc"]
    hr = be.doc_create("part")["document"]["doc"]
    opened.append(hr)
    sk = be.sketch_create(hr, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 30, "h": 7},
                                     {"type": "line", "x1": 0, "y1": 0, "x2": 30, "y2": 0, "axis": True}])["created"][0]
    be.part_revolve(hr, sk, axis="X")
    cyl = be.select(hr, {"kind": "face", "surface_type": "cylinder", "expect_count": 1})["candidates"][0]["topo"]
    end = be.select(hr, {"kind": "face", "surface_type": "plane", "extreme": "max_x", "expect_count": 1}
                    )["candidates"][0]["topo"]
    be.part_thread_rib_draft(hr, "thread", face=cyl, thread="M14", length=30, start=end)
    rp = str(tmp_path / "rod_thr.m3d")
    opened[-1] = be.doc_save(hr, rp)["document"]["doc"]
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    be.asm_add_component(a, pp)
    c = be.asm_add_component(a, rp)["created"][0]
    be.asm_edit(a, "move", c, origin=[0, 0, -10], x_axis=[0, 0, 1], z_axis=[1, 0, 0])
    r = be.asm_check_collisions(a)
    assert r["ok"] and r["collision_count"] == 0 and len(r["thread_joints"]) == 1, r
    # protocol 58 (B17): the rule counts a partly engaged pair as a joint too — its bare overlap and a word
    assert r["thread_joints"][0]["overlap_without_thread_mm3"] > 100, r
    assert any("engaged only partly" in w for w in r.get("warnings", [])), r


def test_an_intersection_bigger_than_the_boxes_overlap_is_called_impossible(be, opened, tmp_path):
    """Pass 71 (lesson 20, F70-A11; s293): with ASCON's «Крышка лотка» KOMPAS gave the whole volume of the Окно / Низ
    as their intersection (Низ 14 986 mm³ where the boxes overlap by about 2 855). Copies of the Tutorials parts in a
    flat assembly: such a value is marked and the bound given; a real one is not."""
    from p09_common import TUT
    src = TUT / "Приемы_работы_в_КОМПАС-3D" / "12.Дисковод" / "Результат"
    if not src.is_dir():
        pytest.skip("no Tutorials sample")
    for f in ("Крышка_лотка.m3d", "Низ_корпуса.m3d", "Окно.m3d", "Прокладка_лотка.m3d"):
        shutil.copyfile(src / f, tmp_path / f)  # kompas-closed: the Tutorials sample is not open in KOMPAS
    a = be.doc_create("assembly")["document"]["doc"]
    a = be.doc_save(a, path=str(tmp_path / "flat.a3d"))["document"]["doc"]
    opened.append(a)
    for i, f in enumerate(("Крышка_лотка.m3d", "Низ_корпуса.m3d", "Окно.m3d", "Прокладка_лотка.m3d")):
        be.asm_add_component(a, str(tmp_path / f), fixed=i == 0)
    r = be.asm_check_collisions(a)
    # F30-2 (pass 82): a whole-body volume is NOT an intersection — it goes to `suspected`, so `ok` stays true and
    # the collision count is 0; the warning and the box bound tell what to look at
    by = {frozenset((c["a"]["name"], c["b"]["name"])): c for c in r.get("suspected") or []}
    low = by[frozenset(("Крышка лотка", "Низ корпуса"))]
    assert low.get("value_impossible") and low["box_overlap_mm3"] < low["value"], low
    # the real intersections stay in `collisions` (this flat assembly does have some); no whole-body value is there
    assert all(not c.get("value_impossible") for c in r["collisions"]), r["collisions"]
    assert r["collision_count"] == len(r["collisions"]) and r["ok"] == (not r["collisions"]), r
    assert any("exceeds the overlap of the two parts' solids' boxes" in w for w in r.get("warnings", [])), r
    assert any("not an intersection" in n for n in [r["note"]]), r["note"]
    # pass 72 (F72-A2, s296): the parts' boxes take in their copied surfaces (the Окно's spans the panel) - the
    # Окно's whole volume as an intersection went unmarked; the solids' boxes tell
    pad = by.get(frozenset(("Крышка лотка", "Прокладка лотка")))
    assert pad is None or not pad.get("value_impossible"), pad


def test_a_surface_through_the_other_parts_solid_is_no_intersection(be, opened, tmp_path):
    """Pass 72 (lesson 20, F72-A2, s296): a copied face of Кнопки crossed the Окно's solid - KOMPAS gave the Окно's
    whole volume (72,045) as the intersection while the solids are 33 mm apart, and it went unmarked: the parts' boxes
    (IPart7.GetGabarit) take in the surfaces at any flags. A solid 10 mm cube with a flat surface reaching through a
    second cube 50 mm away: the value is marked, bounded by the solids' boxes (0)."""
    files = []
    for name, x in (("Пластина", 0.0), ("Кубик", 60.0)):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": x, "y": 0, "w": 10, "h": 10}])["created"][0]
        be.part_extrude(h, sk, depth=10)
        if name == "Пластина":
            rows = [[[xx, yy, 5.0] for yy in (-5.0, 5.0, 15.0)] for xx in (0.0, 50.0, 100.0)]
            be.part_sweep_loft(h, "surface", surface={"op": "points", "rows": rows})
        files.append(str(tmp_path / f"{name}.m3d"))
        be.doc_save(h, path=files[-1])
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    for i, f in enumerate(files):
        be.asm_add_component(a, f, fixed=i == 0)
    r = be.asm_check_collisions(a)
    # F30-2 (pass 82): the whole-body value goes to `suspected`, not to `collisions`
    hit = [c for c in (r.get("suspected") or []) if c.get("type") == "intersection"]
    if not hit:
        pytest.skip(f"KOMPAS gave no intersection for the surface here: {r.get('collisions'), r.get('suspected')}")
    assert all(c.get("value_impossible") and c["box_overlap_mm3"] == 0 for c in hit), hit
    assert all(not c.get("value_impossible") for c in r["collisions"]), r["collisions"]
    assert any("solids' boxes" in w for w in r.get("warnings", [])), r

def test_a_components_bbox_is_the_box_of_its_solids_not_of_its_surfaces(be, opened, tmp_path):
    """Plan 09 F30-3 (pass 82): a part carrying copied surfaces beside its solid (the Верх of lesson 20 has 13
    surfaces and 2 solids) gave a bbox spanning the surfaces; asm_components now takes the box of the SOLID bodies.
    A 10-mm cube with a surface reaching x = 60 -> bbox max x is 10, not 60."""
    files = []
    for name, with_surface in (("Кубик", False), ("Пластина", True)):
        h = be.doc_create("part")["document"]["doc"]
        opened.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 10, "h": 10}])["created"][0]
        be.part_extrude(h, sk, depth=10)
        if with_surface:
            rows = [[[xx, yy, 5.0] for yy in (-5.0, 5.0, 15.0)] for xx in (0.0, 30.0, 60.0)]
            be.part_sweep_loft(h, "surface", surface={"op": "points", "rows": rows})
        files.append(str(tmp_path / f"{name}.m3d"))
        be.doc_save(h, path=files[-1])
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    for i, f in enumerate(files):
        be.asm_add_component(a, f, fixed=i == 0)
    plate = next(c for c in be.asm_components(a)["components"] if (c.get("file") or "").endswith("Пластина.m3d"))
    box = plate["bbox_mm"]
    assert box["min"] == pytest.approx([0, 0, 0], abs=1e-3), box
    assert box["max"] == pytest.approx([10, 10, 10], abs=1e-3), box      # the surface reaching x=60 is no box

def test_sample_assembly_collisions_are_the_same_twice(be, opened):
    """F30-2 (pass 90): the collision numbers of untouched sample assemblies looked different between passes. On the
    ASCON «Результат» copy they are DETERMINISTIC - two runs give the same pairs and values - and the pairs whose
    value equals a whole component (KOMPAS's quirk on such samples) are apart in `suspected` with value_impossible."""
    base = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Tutorials\Приемы_работы_в_КОМПАС-3D")
    src = base / "12.Дисковод" / "Результат" / "Корпус_дисковода_Результат.a3d"
    if not src.exists():
        pytest.skip("ASCON sample not installed")
    h = be.doc_open(str(src), read_only=True)["document"]["doc"]
    opened.append(h)
    first = be.asm_check_collisions(h)
    second = be.asm_check_collisions(h)
    key = lambda r: sorted((tuple(sorted((c["a"]["name"], c["b"]["name"]))), round(c["value"], 9))  # noqa: E731
                           for c in r.get("collisions") or [])
    assert key(first) == key(second), (first.get("collisions"), second.get("collisions"))
    for c in first.get("suspected") or []:
        assert c.get("value_impossible") is True, c
        assert "box_overlap_mm3" in c, c
