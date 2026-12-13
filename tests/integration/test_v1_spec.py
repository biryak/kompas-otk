"""Live v1 specification (G11-like): an assembly of a plate and two washers -> .spw with the assembly attached
(sections/positions/designations/quantities from KOMPAS), title block from the assembly; xlsx and pdf export."""

import os
import re
import zipfile

import pytest
from golden_out import results_dir

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=72)


def _xlsx_text(path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = "".join(z.read(n).decode("utf-8") for n in z.namelist() if n.startswith("xl/") and n.endswith(".xml"))
    return " ".join(re.findall(r"<t[^>]*>([^<]*)</t>", xml)) + " " + " ".join(re.findall(r"<v>([^<]*)</v>", xml))


def test_assembly_specification(be, tmp_path):
    from kompas_mcp.errors import KompasMcpError
    handles = []
    try:
        files = []
        for nm, mk, w, t in (("Пластина", "АБВГ.741124.001", 60, 8), ("Шайба", "АБВГ.758491.002", 20, 3)):
            h = be.doc_create("part")["document"]["doc"]
            handles.append(h)
            sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": w, "h": w}], name="Эск")
            be.part_extrude(h, sk["created"][0], depth=t, name="Тело")
            be.part_set_properties(h, marking=mk, name=nm)
            h2 = be.doc_save(h, str(tmp_path / f"{nm}.m3d"))["document"]["doc"]
            handles[-1] = h2
            be._resolve(h2)[0].Close(0)
            handles.remove(h2)
            files.append(str(tmp_path / f"{nm}.m3d"))
        a = be.doc_create("assembly")["document"]["doc"]
        handles.append(a)
        be.asm_add_component(a, files[0], fixed=True)
        be.asm_add_component(a, files[1])
        be.asm_add_component(a, files[1])
        be.part_set_properties(a, marking="АБВГ.301261.010", name="Узел")
        with pytest.raises(KompasMcpError) as e:                       # unsaved assembly
            be.spec_create(a, str(tmp_path / "x.spw"))
        assert e.value.code.name == "VALIDATION"
        a = be.doc_save(a, str(tmp_path / "Узел.a3d"))["document"]["doc"]
        handles[-1] = a
        r = be.spec_create(a, str(tmp_path / "Узел СП.spw"))
        s = r["document"]["doc"]
        handles.append(s)
        assert r["rows"] == [
            {"section": "Детали", "position": "1", "designation": "АБВГ.741124.001", "name": "Пластина",
             "quantity": 1},
            {"section": "Детали", "position": "2", "designation": "АБВГ.758491.002", "name": "Шайба",
             "quantity": 2}], r
        assert r["stamp"] == {"name": "Узел", "designation": "АБВГ.301261.010"}, r
        assert r["rows_source"] == "xlsx", r
        assert not r.get("warnings"), r
        assert "doc_save it, then drw_rebuild" in r["note"], r         # protocol 63 (lesson 30, B43 → B47)
        assert os.path.getsize(tmp_path / "Узел СП.spw") > 0
        assert not next(x for x in be.doc_list()["documents"] if x["doc"] == s)["changed"]   # rows: no side effect
        x = be.export_one(s, "xlsx", str(tmp_path / "Узел СП.xlsx"))
        assert x["objects"] == 3 and x["source_unchanged"], x
        text = _xlsx_text(tmp_path / "Узел СП.xlsx")
        for want in ("Детали", "АБВГ.741124.001", "АБВГ.758491.002", "Шайба"):
            assert want in text, (want, text[:500])
        o = be.export_one(s, "ods", str(tmp_path / "Узел СП.ods"))
        assert o["objects"] == 3, o
        with zipfile.ZipFile(tmp_path / "Узел СП.ods") as z:
            assert z.read("mimetype") == b"application/vnd.oasis.opendocument.spreadsheet"
            assert "АБВГ.758491.002" in z.read("content.xml").decode("utf-8")
        for f in ("Узел СП.xlsx", "Узел СП.ods"):                      # no account data in the file metadata
            with zipfile.ZipFile(tmp_path / f) as z:
                meta = " ".join(z.read(n).decode("utf-8", "replace") for n in z.namelist()
                                if n in ("docProps/core.xml", "docProps/app.xml", "meta.xml"))
            assert os.environ.get("USERNAME", "?").lower() not in meta.lower(), (f, meta)
        p = be.export_one(s, "pdf", str(tmp_path / "Узел СП.pdf"))
        assert p["pages"] >= 1, p
        user = os.environ.get("USERNAME", "?").lower().encode()
        assert user not in (tmp_path / "Узел СП.pdf").read_bytes().lower()                 # nor in the PDF info
        with pytest.raises(KompasMcpError):                             # xlsx is for specifications only
            be.export_one(a, "xlsx", str(tmp_path / "a.xlsx"))
    finally:
        for hh in reversed(handles):
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass


def test_standard_fastener_file(be, tmp_path):
    """G7-style: a ready fastener file marked spec_section=standard -> «Стандартные изделия», quantity 2."""
    handles = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        handles.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -30, "y": -30, "w": 60, "h": 60}], name="Эск")
        be.part_extrude(h, sk["created"][0], depth=8, name="Тело")
        be.part_set_properties(h, marking="АБВГ.741124.001", name="Пластина")
        handles.remove(h)
        h = be.doc_save(h, str(tmp_path / "Пластина.m3d"))["document"]["doc"]
        be._resolve(h)[0].Close(0)
        b = be.doc_create("part")["document"]["doc"]
        handles.append(b)
        sk = be.sketch_create(b, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}], name="Эск")
        be.part_extrude(b, sk["created"][0], depth=40, name="Стержень")
        be.part_set_properties(b, name="Болт М10-6gx40.58.016 ГОСТ 7798-70")
        r = be.part_spec_section(b, "standard")
        assert r["spec_section"] == {"before": None, "after": "standard"}, r
        r2 = be.part_spec_section(b, "standard")                       # idempotent: reuses the object
        assert r2["spec_section"]["before"] == "standard", r2
        # protocol 55 (lesson 7 step 27): the section was written and not read
        assert be.inspect_model(b, ["properties"])["properties"]["spec_section"] == "standard"
        handles.remove(b)
        b = be.doc_save(b, str(tmp_path / "Болт.m3d"))["document"]["doc"]
        be._resolve(b)[0].Close(0)
        a = be.doc_create("assembly")["document"]["doc"]
        handles.append(a)
        be.asm_add_component(a, str(tmp_path / "Пластина.m3d"), fixed=True)
        be.asm_add_component(a, str(tmp_path / "Болт.m3d"))
        be.asm_add_component(a, str(tmp_path / "Болт.m3d"))
        be.part_set_properties(a, marking="АБВГ.301261.020", name="Соединение")
        a = be.doc_save(a, str(tmp_path / "Соединение.a3d"))["document"]["doc"]
        handles[-1] = a
        s = be.spec_create(a, str(tmp_path / "Соединение СП.spw"))
        handles.append(s["document"]["doc"])
        rows = [(x["section"], x.get("designation", ""), x["name"], x["quantity"]) for x in s["rows"]]
        assert rows == [("Детали", "АБВГ.741124.001", "Пластина", 1),
                        ("Стандартные изделия", "", "Болт М10-6gx40.58.016 ГОСТ 7798-70", 2)], s
        assert not s.get("warnings"), s
    finally:
        for hh in reversed(handles):
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass


def test_assembly_drawing_positions(be, tmp_path):
    """Assembly drawing: positions from spec_create rows -> leaders beside the front view, one column ordered
    like the arrows (no crossing), one Ctrl+Z."""
    import base64

    from kompas_mcp.backends.com import cast
    handles = []
    try:
        files = {}
        for nm, mk, ents, depth in (
                ("Пластина", "АБВГ.741124.001", [{"type": "rect", "x": -40, "y": -15, "w": 80, "h": 30}], 10),
                ("Втулка", "АБВГ.713111.002", [{"type": "circle", "xc": 0, "yc": 0, "r": 6}], 30)):
            h = be.doc_create("part")["document"]["doc"]
            handles.append(h)
            sk = be.sketch_create(h, "XY", ents, name="Эск")
            be.part_extrude(h, sk["created"][0], depth=depth, name="Тело")
            be.part_set_properties(h, marking=mk, name=nm)
            handles.remove(h)
            files[nm] = str(tmp_path / f"{nm}.m3d")
            h = be.doc_save(h, files[nm])["document"]["doc"]
            be._resolve(h)[0].Close(0)
        a = be.doc_create("assembly")["document"]["doc"]
        handles.append(a)
        be.asm_add_component(a, files["Пластина"], fixed=True)
        be.asm_add_component(a, files["Втулка"])
        be.part_set_properties(a, marking="АБВГ.301261.030", name="Узел")
        handles.remove(a)
        a = be.doc_save(a, str(tmp_path / "Узел.a3d"))["document"]["doc"]
        handles.append(a)
        rows = be.spec_create(a, str(tmp_path / "Узел СП.spw"))
        handles.append(rows["document"]["doc"])
        pos = {r["name"]: r["position"] for r in rows["rows"]}
        assert sorted(pos.values()) == ["1", "2"], rows                       # KOMPAS orders by designation
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        front = be.drw_create_views(dh, str(tmp_path / "Узел.a3d"), ["front", "top"], x=100, y=180)["views"][0]
        items = [{"position": pos["Пластина"], "point": [30, 10, 5]}, {"position": pos["Втулка"], "point": [0, 0, 20]}]
        r = be.drw_add_positions(dh, front["number"], items)
        got = {x["position"]: x for x in r["leaders"]}
        assert set(got) == {"1", "2"} and not r.get("warnings"), r
        assert all(x["linked"] for x in r["leaders"]), r                   # r3-blockers 9, 10 (s194)
        p_, b_ = got[pos["Пластина"]], got[pos["Втулка"]]
        assert p_["shelf"][0] == b_["shelf"][0] > max(x["arrow"][0] for x in r["leaders"])  # one column, right
        assert p_["arrow"][1] > b_["arrow"][1] and p_["shelf"][1] > b_["shelf"][1]          # no crossing
        assert p_["shelf"][1] - b_["shelf"][1] == pytest.approx(10.0)
        d = be._resolve(dh)[0]
        views = cast(cast(d, "IKompasDocument2D").ViewsAndLayersManager, "IViewsAndLayersManager").Views
        sym = cast(views.ViewByNumber(front["number"]), "ISymbols2DContainer")
        assert sym.Leaders.Count == 2
        d.DocumentFrames(0).ExecuteKompasCommand(57643, False)               # one Ctrl+Z removes both
        assert sym.Leaders.Count == 0
        be.drw_add_positions(dh, front["number"], items)
        # plan 09 П.13: KOMPAS keeps a leader's text point ON its leader (live: a move [5, 0] slid it 4,31 along the
        # line), so a leader is not moved in place — the answer says how instead
        ref = next(v for v in be.drw_read(dh)["views"] if v["number"] == front["number"])["positions"][0]["ref"]
        with pytest.raises(Exception) as e:
            be.drw_view_edit(dh, front["number"], edit=[{"ref": ref, "move": [5, 0]}])
        assert "drw_add_positions" in e.value.hint
        # protocols 51, 54 (lesson 31, ЛУ-3): the open specification had another designation than the drawing —
        # SPEC_NOT_OPEN, no position checked. The one the views' assembly is attached to is found now
        from kompas_mcp import review
        be.drw_set_stamp(rows["document"]["doc"], {"designation": "ДРУГОЕ.000000.001"})
        codes = {f["code"] for f in review.findings(be.inspect_model(dh, review.REVIEW_NEEDS))}
        assert "SPEC_NOT_OPEN" not in codes and "POSITION_WRONG_PART" not in codes, codes
        # protocol 55 (lesson 31, B29 / B33): the number of another part, linked and ok without a word
        r = be.drw_add_positions(dh, front["number"], [{"position": pos["Втулка"], "point": [30, 10, 5]}])
        assert r["leaders"][0]["linked"] and any("points at" in w for w in r.get("warnings", [])), r
        # protocol 55 (B30 / B33): a new shelf on an existing one — ok here, ANNOTATION_OVERLAP in the review
        sx, sy = r["leaders"][0]["shelf"]
        r = be.drw_add_positions(dh, front["number"], [{"position": pos["Пластина"], "point": [30, 10, 5],
                                                        "shelf": [sx, sy + 2]}])
        assert any("lie on each other" in w for w in r.get("warnings", [])), r
        shot = be.view_capture(dh, 1200)
        out = results_dir()
        (out / "v1_assembly_positions.png").write_bytes(base64.b64decode(shot["png_base64"]))
    finally:
        for hh in reversed(handles):
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass


def test_positions_follow_a_new_specification_order(be, tmp_path):
    """r3-blockers 9, 10 (s194b): drw_add_positions puts each leader into the drawing's specification object with
    its number. A part gets a designation that sorts it first, the specification is made again and the drawing
    rebuilt — the leaders show the new numbers (KOMPAS renumbers them; before, they kept the old text). A part
    drawing has nothing to link to: no description is left behind.

    The scenario runs with one more document open — a fragment (full live run 02.12.2026, 71 errors; perf 1cf36bf
    P3: one scenario instead of two): KOMPAS then does not ask «Перестроить чертеж?» when the changed part is saved,
    and the specification, made active when the drawing is closed, asks «Для обновления данных в спецификации
    необходимо перестроить и сохранить связанную сборку. Открыть сборку?» — a box the modal guard did not know, so
    every later call stopped with MODAL_DIALOG and no call could answer it. The guard answers «Нет» (the owner's
    decision 03.12.2026: nothing is opened or changed), counts it, and the call goes on."""
    frag = be.doc_create("fragment")["document"]["doc"]
    be.drw_draw(frag, 0, [{"type": "circle", "xc": 0, "yc": 0, "r": 20}])
    frag = be.doc_save(frag, str(tmp_path / "krug.frw"))["document"]["doc"]
    extra = None
    try:
        _positions_follow_a_new_specification_order(be, tmp_path)           # ends with the question on the screen
        asked = be.modal_dialog()
        assert asked and not asked.get("transient_busy"), asked
        n = len(be._assembly_not_opened)
        extra = be.doc_create("part")["document"]["doc"]                     # any call: its guard answers
        assert len(be._assembly_not_opened) == n + 1 and "Открыть сборку?" in be._assembly_not_opened[-1]
        assert be.modal_dialog() is None
    finally:
        for hh in (extra, frag):
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass


def _positions_follow_a_new_specification_order(be, tmp_path):
    from kompas_mcp.backends.com import cast
    handles = []
    try:
        files = {}
        for nm, mk, ents, depth in (
                ("Пластина", "АБВГ.741124.001", [{"type": "rect", "x": -40, "y": -15, "w": 80, "h": 30}], 10),
                ("Втулка", "АБВГ.713111.002", [{"type": "circle", "xc": 0, "yc": 0, "r": 6}], 30)):
            h = be.doc_create("part")["document"]["doc"]
            handles.append(h)
            sk = be.sketch_create(h, "XY", ents)
            be.part_extrude(h, sk["created"][0], depth=depth)
            be.part_set_properties(h, marking=mk, name=nm)
            handles.remove(h)
            files[nm] = str(tmp_path / f"{nm}.m3d")
            h = be.doc_save(h, files[nm])["document"]["doc"]
            be._resolve(h)[0].Close(0)
        ap = str(tmp_path / "Узел.a3d")
        a = be.doc_create("assembly")["document"]["doc"]
        handles.append(a)
        be.asm_add_component(a, files["Пластина"], fixed=True)
        be.asm_add_component(a, files["Втулка"])
        be.part_set_properties(a, marking="АБВГ.301261.030", name="Узел")
        handles.remove(a)
        a = be.doc_save(a, ap)["document"]["doc"]
        handles.append(a)
        rows = be.spec_create(a, str(tmp_path / "Узел СП.spw"))
        handles.append(rows["document"]["doc"])
        pos = {r["name"]: r["position"] for r in rows["rows"]}
        assert pos == {"Втулка": "1", "Пластина": "2"}, rows
        dh = be.doc_create("drawing")["document"]["doc"]
        handles.append(dh)
        front = be.drw_create_views(dh, ap, ["front"], x=100, y=180)["views"][0]["number"]
        r = be.drw_add_positions(dh, front, [{"position": "2", "point": [30, 10, 5]},
                                             {"position": "1", "point": [0, 0, 20]}])
        assert [x["linked"] for x in r["leaders"]] == [True, True] and "drw_rebuild renumbers" in r["note"], r
        d = be._resolve(dh)[0]
        descr = cast(cast(d, "IKompasDocument2D").SpecificationDescriptions.Active, "ISpecificationDescription")
        assert not descr.ShowOnSheet                                         # no table drawn on the sheet
        handles.remove(dh)
        dh = be.doc_save(dh, str(tmp_path / "Узел СБ.cdw"))["document"]["doc"]
        handles.append(dh)
        for hh in (rows["document"]["doc"], a):                             # a rebuild of the open assembly asks
            handles.remove(hh)                                              # «Сохранить изменения?» (s194b)
            be._resolve(hh)[0].Close(0)
        hb = be.doc_open(files["Втулка"], read_only=False)["document"]["doc"]
        be.part_set_properties(hb, marking="АБВГ.900000.002")              # now sorts after Пластина
        hb = be.doc_save(hb)["document"]["doc"]
        be._resolve(hb)[0].Close(0)
        a = be.doc_open(ap, read_only=False)["document"]["doc"]
        handles.append(a)
        rows = be.spec_create(a, str(tmp_path / "Узел СП2.spw"))
        handles.append(rows["document"]["doc"])
        assert {r["name"]: r["position"] for r in rows["rows"]} == {"Пластина": "1", "Втулка": "2"}, rows
        a = be.doc_save(a)["document"]["doc"]
        rb = be.drw_rebuild(dh, save=True)
        handles.remove(dh)
        dh = rb["document"]["doc"]
        handles.append(dh)
        v = next(x for x in be.drw_read(dh)["views"] if x["number"] == front)
        by_arrow = sorted((p["arrow"][1], p["text"]) for p in v["positions"])
        assert [t for _, t in by_arrow] == ["2", "1"], v["positions"]       # Втулка (lower arrow) 2, Пластина 1
        # a part drawing: nothing to link, no description left
        hp = be.doc_create("drawing")["document"]["doc"]
        handles.append(hp)
        pv = be.drw_create_views(hp, files["Пластина"], ["front"], x=100, y=180)["views"][0]["number"]
        r = be.drw_add_positions(hp, pv, [{"position": "1", "point": [30, 10, 5]}])
        assert "linked" not in r["leaders"][0], r
        assert cast(be._resolve(hp)[0], "IKompasDocument2D").SpecificationDescriptions.Count == 0
    finally:
        for hh in reversed(handles):
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass


def test_long_specification_several_sheets(be, tmp_path, record_property):
    """perf 79a4d0b: a specification longer than one sheet -> the rows of every xlsx sheet are read (not only
    the first), the count matches asm_bom, no silent fallback to the COM walk."""
    n = 30                                   # 25 rows still fit one sheet (perf 341e5f9: measured 25 -> 1, 30 -> 2)
    handles = []
    try:
        files = []
        # one part saved under n names and designations (docs/perf/TESTS.md: was 40 parts built from scratch,
        # ≈130 s); the specification only needs n distinct files with their own designation. The properties are
        # written straight (part_set_properties is a full stage, ≈1 s each: 42 of 82 s, perf 341e5f9)
        import time

        from kompas_mcp.backends.com import cast
        # perf bcc5c29: the test grew 18,7 -> 31,2 s with KOMPAS's memory while the other specification tests stayed;
        # its phases go to the run's times file (conftest), so the one that grows is seen
        t0 = time.perf_counter()
        phases: dict[str, float] = {}

        def phase(name: str) -> None:
            nonlocal t0
            phases[name] = round(time.perf_counter() - t0, 2)
            t0 = time.perf_counter()
        h = be.doc_create("part")["document"]["doc"]
        handles.append(h)
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 10}], name="Эск")
        be.part_extrude(h, sk["created"][0], depth=2, name="Тело")
        for i in range(1, n + 1):
            p7 = cast(be._resolve(h)[0], "IKompasDocument3D").TopPart
            p7.Marking, p7.Name = f"ТЕСТ.000040.{i:03d}", f"Деталь {i}"
            p7.Update()
            h2 = be.doc_save(h, str(tmp_path / f"Д{i:02d}.m3d"))["document"]["doc"]
            handles[handles.index(h)] = h2
            h = h2
            files.append(str(tmp_path / f"Д{i:02d}.m3d"))
        be._resolve(h)[0].Close(0)
        handles.remove(h)
        phase("parts_saved")
        a = be.doc_create("assembly")["document"]["doc"]
        handles.append(a)
        # the 40 links inserted straight, one rebuild (perf 341e5f9: 40 asm_add_component stages ≈ 30 s, and
        # asm_add_component is checked by its own tests; this test is about the specification)
        be.asm_add_component(a, files[0], fixed=True)
        top = cast(be._resolve(a)[0], "IKompasDocument3D").TopPart
        for f in files[1:]:
            assert top.Parts.AddFromFile(f, True, True) is not None, f
        top.RebuildModel(True)
        be.part_set_properties(a, marking="ТЕСТ.000040.000", name="Длинный узел")
        a = be.doc_save(a, str(tmp_path / "Длинный узел.a3d"))["document"]["doc"]
        handles[-1] = a
        phase("assembly")
        bom = be.asm_bom(a)
        phase("bom")
        r = be.spec_create(a, str(tmp_path / "Длинный узел СП.spw"))
        handles.append(r["document"]["doc"])
        phase("specification")
        record_property("phases_s", phases)
        assert r["sheets"] >= 2, r["sheets"]
        assert r["rows_source"] == "xlsx", r["rows_source"]
        got = sorted((x["designation"], x["quantity"]) for x in r["rows"])
        assert got == sorted((x["designation"], x["quantity"]) for x in bom["items"]), got
        assert len(got) == n and sorted(int(x["position"]) for x in r["rows"]) == list(range(1, n + 1)), got
    finally:
        for hh in reversed(handles):
            try:
                be._resolve(hh)[0].Close(0)
            except Exception:  # noqa: BLE001
                pass
