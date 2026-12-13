"""Live, plan 09 wave П2 (review noise): the reviews no longer flag what is right on ASCON's own documents and the
server's, and they name what the tutorial protocols found unnamed (06, 07, 09, 11, 12 in
docs/research/09-designer-quality/tutorials). ASCON's samples installed with KOMPAS are COPIED to tmp_path and
closed without saving; the rest are our own temporary documents."""

import os
import shutil
from pathlib import Path

import pytest
from golden_out import results_dir

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]

TUT = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Tutorials")
HOLDER = TUT / "Азбука_КОМПАС-3D" / "6.Держатель_Спецификация" / "Результат"
HOLDER5 = TUT / "Азбука_КОМПАС-3D" / "5.Держатель" / "Результат"
OPORA = TUT / "Азбука_КОМПАС-График" / "2.Опора_вала"


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=110)


@pytest.fixture
def opened(be):
    hs: list[str] = []
    yield hs
    for h in reversed(hs):
        try:
            be._resolve(h)[0].Close(0)
        except Exception:  # noqa: BLE001
            pass


def _copy(src: Path, tmp_path: Path) -> Path:
    if not src.is_dir():
        pytest.skip(f"ASCON sample not installed: {src}")
    dst = tmp_path / src.name
    shutil.copytree(src, dst)                       # kompas-closed: a new folder
    return dst


def _open(be, opened, path, read_only=True):
    h = be.doc_open(str(path), read_only=read_only)["document"]["doc"]
    opened.append(h)
    return h


def _codes(fs):
    return [f["code"] for f in fs]


def _model_review(be, h):
    from kompas_mcp import review
    rep = be.inspect_model(h, review.REVIEW_NEEDS)
    if be._resolve(h)[0].DocumentType == 5:
        c = be.asm_components(h, light=True)
        rep = {**rep, "components": c["components"], "mates": c["mates"]}
    return rep, review.findings(rep)


def test_assembly_folder_of_mates_is_not_an_error_and_a_broken_mate_is_named(be, opened, tmp_path):
    """Gap Ж1 (protocols 06 #23, 07 #18, 08 #26, 12 #16): «Сопряжения» reads Valid=False with six valid mates —
    FEATURE_INVALID on every assembly, and the really broken mate was not named."""
    d = _copy(HOLDER, tmp_path)
    a = _open(be, opened, d / "Держатель_ОМТ-02.000.a3d", read_only=False)
    _, fs = _model_review(be, a)
    assert "FEATURE_INVALID" not in _codes(fs) and "MATE_INVALID" not in _codes(fs), fs
    # the user's over-constrained mate (a raw COM one: the server's asm_mate refuses and removes such): an angle of
    # 30° between two faces the coincident mate holds together
    top = be._assembly(a)[2]
    comps = be.asm_components(a)["components"]
    opora = next(c["obj"] for c in comps if c["name"] == "Опора")
    nut = next(c["obj"] for c in comps if c["name"].startswith("Гайка"))

    def face(comp, normal):
        return be.resolve_topo(a, be.select(a, {"kind": "face", "created_by": comp, "normal": normal,
                                                "surface_type": "plane"})["candidates"][0]["topo"])
    from kompas_mcp.backends.com_base import cast
    m = cast(top.MateConstraints.Add(6), "IMateConstraint3D")        # angle
    m.BaseObject1, m.BaseObject2 = face(opora, [0, 0, 1]), face(nut, [0, 0, -1])
    m.ParamValue = 30.0
    m.Update()
    if m.Valid:
        pytest.skip("KOMPAS satisfied the extra mate: nothing broken to name")
    _, fs = _model_review(be, a)
    assert "FEATURE_INVALID" not in _codes(fs), fs
    bad = [f for f in fs if f["code"] == "MATE_INVALID"]
    assert len(bad) == 1 and "Под углом" in bad[0]["message"], fs


def test_excluded_mate_and_feature_are_shown(be, opened, tmp_path):
    """Gap Г7 (protocols 06 #30, 07 #26): an excluded chamfer vanished from the tree; an excluded mate looked like
    any other and still counted as holding its component."""
    d = _copy(HOLDER, tmp_path)
    a = _open(be, opened, d / "Держатель_ОМТ-02.000.a3d", read_only=False)
    mates = be.asm_components(a)["mates"]
    dist = next(m for m in mates if m["kind"] == "distance")
    be.feature_edit(a, dist["obj"], exclude=True)
    c = be.asm_components(a)
    assert next(m for m in c["mates"] if m["obj"] == dist["obj"]).get("excluded") is True
    _, fs = _model_review(be, a)
    ex = next(f for f in fs if f["code"] == "EXCLUDED_IN_ASSEMBLY")
    assert dist["name"] in ex["mates"], ex
    p = _open(be, opened, d / "Опора_ОМТ-02.002.m3d", read_only=False)
    tree = be.inspect_model(p, ["tree"])["tree"]
    last = tree[-1]
    be.feature_edit(p, last["obj"], exclude=True)
    tree2 = be.inspect_model(p, ["tree"])["tree"]
    assert [t["name"] for t in tree2] == [t["name"] for t in tree]
    assert tree2[-1]["excluded"] is True


def test_ascon_assembly_drawing_is_quiet(be, opened, tmp_path):
    """Gaps Ж2, Е9, Е14 (06 #36, 07 #15, #28): no general roughness on an assembly drawing, «… СБ» and the name of
    the document («Держатель / Сборочный чертеж») against the model, the mass rounded to the stamp's decimals —
    none is a finding. ASCON's leaders hold their number as a field linked to the part: read as «1», «2», «3»."""
    d = _copy(HOLDER, tmp_path)
    for f in ("Держатель_ОМТ-02.000.a3d", "Держатель_ОМТ-02.000_Результат.spw", "Опора_ОМТ-02.002.m3d"):
        _open(be, opened, d / f)
    dh = _open(be, opened, d / "Держатель_ОМТ-02.000.cdw")
    rep = be.drw_read(dh)
    leaders = [p for v in rep["views"] for p in v.get("positions") or []]
    assert sorted(p["text"] for p in leaders) == ["1", "2", "3"], leaders
    from kompas_mcp.backends.com_base import cast
    # the part under each arrow is looked up only by the review against the specification (perf 1d49309 P2)
    assert not any("points_at" in p for p in leaders), leaders
    d2, _ = be._drawing(dh)
    coll = be._views(d2)
    under = []
    for v in rep["views"]:
        if v.get("positions"):
            w = coll.ViewByNumber(v["number"])
            under += be._positions_read(cast(w, "IView"), cast(w, "IAssociationView"), cast(w, "IDrawingContainer"),
                                        parts=True)
    assert len(under) == 3 and all(p.get("points_at") for p in under), under
    codes = _codes(be.doc_review(dh, rep)["findings"])
    for noise in ("NO_GENERAL_ROUGHNESS", "STAMP_VS_MODEL", "STAMP_MASS", "POSITION_WRONG_PART",
                  "POSITION_EXTRA", "POSITION_DUPLICATE", "POSITION_TARGETS_NOT_CHECKED"):
        assert noise not in codes, codes


def test_swapped_position_numbers_are_named(be, opened, tmp_path):
    """Gap Ж4 (07 #22, lesson step П7): «1» and «2» swapped between two parts passed the review, project_check and
    the release check — only the numbers were compared. Leaders as drw_add_positions makes them (plain text)."""
    files = {}
    for nm, mk, ents, depth in (
            ("Пластина", "АБВГ.741124.021", [{"type": "rect", "x": -40, "y": -15, "w": 80, "h": 30}], 10),
            ("Втулка", "АБВГ.713111.022", [{"type": "circle", "xc": 0, "yc": 0, "r": 6}], 30)):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", ents)
        be.part_extrude(h, sk["created"][0], depth=depth)
        be.part_set_properties(h, marking=mk, name=nm)
        files[nm] = str(tmp_path / f"{nm}.m3d")
        h = be.doc_save(h, files[nm])["document"]["doc"]
        be._resolve(h)[0].Close(0)
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    be.asm_add_component(a, files["Пластина"], fixed=True)
    be.asm_add_component(a, files["Втулка"])
    be.part_set_properties(a, marking="АБВГ.301261.020", name="Узел")
    opened.remove(a)
    a = be.doc_save(a, str(tmp_path / "Узел.a3d"))["document"]["doc"]
    opened.append(a)
    rows = be.spec_create(a, str(tmp_path / "Узел СП.spw"))
    opened.append(rows["document"]["doc"])
    pos = {r["name"]: r["position"] for r in rows["rows"]}
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front = be.drw_create_views(dh, str(tmp_path / "Узел.a3d"), ["front"], x=100, y=180)["views"][0]
    plate_pt, bush_pt = [30, 10, 5], [0, 0, 20]
    be.drw_add_positions(dh, front["number"], [{"position": pos["Пластина"], "point": plate_pt},
                                               {"position": pos["Втулка"], "point": bush_pt}])
    codes = _codes(be.doc_review(dh)["findings"])
    assert "POSITION_WRONG_PART" not in codes and "POSITION_TARGETS_NOT_CHECKED" not in codes, codes
    d2 = be.doc_create("drawing")["document"]["doc"]
    opened.append(d2)
    front = be.drw_create_views(d2, str(tmp_path / "Узел.a3d"), ["front"], x=100, y=180)["views"][0]
    be.drw_add_positions(d2, front["number"], [{"position": pos["Втулка"], "point": plate_pt},
                                               {"position": pos["Пластина"], "point": bush_pt}])
    wrong = [f for f in be.doc_review(d2)["findings"] if f["code"] == "POSITION_WRONG_PART"]
    assert sorted(f["position"] for f in wrong) == ["1", "2"], wrong


def test_foreign_part_drawing_is_quiet_and_the_mass_is_in_kg(be, opened, tmp_path):
    """Gaps Ж3, Б5 (09 #26, 07 #27): 17 findings of 17 on ASCON's «Опора вала» were noise, 14 of them
    DIM_NOT_BOUND on dimensions the author never bound. Found on the way: with the drawing active the МЦХ units did
    not take and the review said «model 705.7 kg» for a 0.706 kg part."""
    d = _copy(OPORA, tmp_path)
    _open(be, opened, d / "Опора_вала.m3d")
    dh = _open(be, opened, d / "Опора_вала_по_модели_результат.cdw")
    r = be.doc_review(dh)
    codes = _codes(r["findings"])
    assert "DIM_NOT_BOUND" not in codes and "DIMS_NEVER_BOUND" in codes, r
    assert "STAMP_MASS" not in codes, r
    for noise in ("DIM_DUPLICATE", "DIM_CHAIN_CLOSED", "HOLE_COUNT_MISMATCH"):    # п. 1.3: none on 8 ASCON sheets
        assert noise not in codes, r
    # plan 11 G-1: the layout checks read the sheet's own geometry, and ASCON's sample really has 5 notes there —
    # dimensions 5,4…8,9 mm off the contour (2.307 asks 10) and the number «1,5» lying on a line. They are the
    # author's sheet, not noise of the model cross-check this budget is about, so they are counted apart; any OTHER
    # warning still breaks the budget.
    layout = {"DIM_LINES_LT_7", "DIM_TO_CONTOUR_LT_10", "DIM_LINE_CROSSES_LINE", "DIM_CROSSES_OTHER_DIM",
              "DIM_TEXT_ON_LINE", "DIM_TEXT_OFF_MIDDLE"}
    assert set(codes) & layout <= layout
    other = [f for f in r["findings"] if f["severity"] != "info" and f["code"] not in layout]
    assert len(other) <= 2 and r["summary"]["error"] == 0, [(f["code"], f["message"]) for f in other]


def test_drawing_read_names_sections_datums_tolerances_and_marking_leaders(be, opened, tmp_path):
    """П.34 / gap Д2 (4 lessons): ASCON's own «Разрез Б-Б» read section=false, and datums, form tolerances and marking
    leaders were not read at all (spike s91: the sheet has a datum and a tolerance frame on the section, a marking
    leader on the view)."""
    d = _copy(OPORA, tmp_path)
    _open(be, opened, d / "Опора_вала.m3d")
    dh = _open(be, opened, d / "Опора_вала_по_модели_результат.cdw")
    views = {v["name"]: v for v in be.drw_read(dh)["views"] if not v.get("system")}
    cut = views["Разрез Б-Б"]
    assert cut["section"] is True and cut["kind"] == "section", cut
    assert cut["datums"] and cut["form_tolerances"] == 1, cut
    assert views["Вид 1"]["marker_leaders"] and views["Вид 1"]["section"] is False, views["Вид 1"]
    assert views["Выносной элемент А"]["kind"] == "remote element", views["Выносной элемент А"]


def test_part_drawing_threads_names_grams_and_an_excluded_chamfer(be, opened, tmp_path):
    """ASCON «Стержень»: the thread as KOMPAS's sign «M6-7h», a name wrapped in two lines, «25,47 г» — none is a
    finding. Gap Б4 (07 #14): the chamfer excluded in the model kept its dimension and nobody said so; the model
    saved after the drawing (06 #35) is named as a stale drawing."""
    d = _copy(HOLDER5, tmp_path)
    m = _open(be, opened, d / "Стержень_ОМТ-02.001.m3d", read_only=False)
    dh = _open(be, opened, d / "Стержень_ОМТ-02.001_Результат.cdw")
    codes = _codes(be.doc_review(dh)["findings"])
    for noise in ("THREAD_NOT_DIMENSIONED", "STAMP_VS_MODEL", "STAMP_MASS", "CHAMFER_DIM_EXCLUDED", "DRAWING_STALE"):
        assert noise not in codes, codes
    tree = be.inspect_model(m, ["tree"])["tree"]
    ch = next(t for t in tree if t["name"].startswith("Фаска"))
    be.feature_edit(m, ch["obj"], exclude=True)
    # the drawing is older: change the file only while it is closed — KOMPAS watches open files and asks
    # «Перечитать измененные файлы?» in a modal box that blocks every later test (live, 22.11.2026)
    be._resolve(dh)[0].Close(0)
    opened.remove(dh)
    cdw = d / "Стержень_ОМТ-02.001_Результат.cdw"
    os.utime(cdw, (1_600_000_000, 1_600_000_000))   # kompas-closed: closed just above
    # reopened as the user who answered «Нет» to «Перестроить чертеж?» (doc_open answers «Да» and rebuilds)
    from kompas_mcp.backends.com import ksHideMessageNo
    with be._answering(be.app(), ksHideMessageNo):
        be.app().Documents.Open(str(cdw), True, True)
    dh = _open(be, opened, cdw)                   # already open: only the handle
    fs = be.doc_review(dh)["findings"]
    assert "CHAMFER_DIM_EXCLUDED" in _codes(fs) and "DRAWING_STALE" in _codes(fs), fs


def test_server_part_material_default_holes_copies_and_axis_line(be, opened, tmp_path):
    """Gap Ж9 (11 #24, 12 #22): the material of KOMPAS's settings counted as chosen. Gap Ж7 (09 #17, 11 #19):
    copies of a pattern read Ø0 and «drilled at an angle»; an axis line in a sketch of circles hid
    HOLES_AS_SKETCH_CUTS."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -40, "y": -20, "w": 80, "h": 40}])
    be.part_extrude(h, sk["created"][0], depth=10)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1})
    hole = be.part_hole(h, top["candidates"][0]["topo"], at=[30, 0], diameter=6, through=True)
    be.part_pattern(h, "circular", [hole["created"][0]], axis="Z", count=4)
    cut = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 3},
                                     {"type": "line", "x1": -8, "y1": 0, "x2": 8, "y2": 0, "axis": True}])
    be.part_extrude(h, cut["created"][0], op="cut", through=True, direction="both")
    rep, fs = _model_review(be, h)
    codes = _codes(fs)
    assert "MATERIAL_DEFAULT" in codes, fs
    assert "HOLE_OBLIQUE" not in codes, rep["holes"]
    src = next(x for x in rep["holes"] if x.get("diameter"))
    assert src["copies"] == 3, rep["holes"]
    assert "HOLES_AS_SKETCH_CUTS" in codes, fs
    be.material_apply(h, "Сталь 45 ГОСТ 1050-2013", 7.826)
    _, fs = _model_review(be, h)
    assert "MATERIAL_DEFAULT" not in _codes(fs), fs


def test_spec_review_right_after_spec_edit(be, opened, tmp_path):
    """Gap Ж5 (07 #12): right after spec_edit the review of the unsaved specification said «not in the
    specification» about the three rows listed in the same answer."""
    files = []
    for nm, mk in (("Плита", "АБВГ.741124.011"), ("Штырь", "АБВГ.713111.012")):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])
        be.part_extrude(h, sk["created"][0], depth=5)
        be.part_set_properties(h, marking=mk, name=nm)
        h = be.doc_save(h, str(tmp_path / f"{nm}.m3d"))["document"]["doc"]
        be._resolve(h)[0].Close(0)
        files.append(str(tmp_path / f"{nm}.m3d"))
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    be.asm_add_component(a, files[0], fixed=True)
    be.asm_add_component(a, files[1])
    be.part_set_properties(a, marking="АБВГ.301261.013", name="Узел")
    opened.remove(a)
    a = be.doc_save(a, str(tmp_path / "Узел.a3d"))["document"]["doc"]
    opened.append(a)
    s = be.spec_create(a, str(tmp_path / "Узел СП.spw"))["document"]["doc"]
    opened.append(s)
    be.spec_edit(s, add=[{"section": "Документация", "designation": "АБВГ.301261.013 СБ",
                          "name": "Сборочный чертеж"}])
    r = be.doc_review(s)
    assert "SPEC_ROW_MISSING" not in _codes(r["findings"]), r


def test_closed_chain_duplicate_and_hole_count_are_named(be, opened, tmp_path):
    """Plan 09 п. 1.3 (plan 08 §2.6): a closed chain 70 + 70 = 140, the 140 again on the top view and «5 отв. ⌀11»
    for six holes were not named. The flange: ⌀140 × 18, six ⌀11 holes by a circular pattern."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 70}])["created"][0]
    be.part_extrude(h, sk, depth=18)
    top = be.select(h, {"kind": "face", "surface_type": "plane", "extreme": "max_z", "expect_count": 1}
                    )["candidates"][0]["topo"]
    hole = be.part_hole(h, top, at=[55, 0], diameter=11, through=True, name="Отв")["created"][0]
    be.part_pattern(h, "circular", [hole], axis="Z", count=6)
    mp = str(tmp_path / "flange.m3d")
    opened[-1] = be.doc_save(h, mp)["document"]["doc"]
    dh = be.doc_create("drawing")["document"]["doc"]
    opened.append(dh)
    front, topv = be.drw_create_views(dh, mp, ["front", "top"], scale=0.5)["views"]
    be.drw_add_dimension(dh, front["number"], [
        {"kind": "linear", "p1": [-70, 0, 0], "p2": [0, 0, 0], "orientation": "horizontal", "offset": -80},
        {"kind": "linear", "p1": [0, 0, 0], "p2": [70, 0, 0], "orientation": "horizontal", "offset": -80},
        {"kind": "linear", "p1": [-70, 0, 0], "p2": [70, 0, 0], "orientation": "horizontal", "offset": -95},
        {"kind": "diameter", "center": [55, 0, 0], "radius": 5.5, "prefix": "5 отв. "}])
    be.drw_add_dimension(dh, topv["number"], [
        {"kind": "linear", "p1": [-70, 0, 0], "p2": [70, 0, 0], "orientation": "horizontal", "offset": 30}])
    fs = be.doc_review(dh)["findings"]
    by = {}
    for f in fs:
        by.setdefault(f["code"], []).append(f)
    chain = by["DIM_CHAIN_CLOSED"]
    assert len(chain) == 1 and chain[0]["value"] == pytest.approx(140) and sorted(chain[0]["links"]) == [70, 70]
    dup = by["DIM_DUPLICATE"]
    assert [(f["severity"], f["value"], f.get("axis")) for f in dup] == [("info", 140, "X")]
    cnt = by["HOLE_COUNT_MISMATCH"]
    assert [(f["on_drawing"], f["in_model"]) for f in cnt] == [(5, 6)]
    # п. 1.6: the findings boxed on the snapshot; the drawing as it was (s67)
    import base64

    from kompas_mcp.backends.com_base import cast
    d, _ = be._resolve(dh)
    sysv = cast(be._views(d).ViewByNumber(0), "IView")
    n0, ch0 = sysv.ObjectCount, bool(cast(d, "IKompasDocument").Changed)
    dc = cast(sysv, "IDrawingContainer")              # marks a killed worker left: cleaned by the next call
    left = dc.Rectangles.Add()
    left.X, left.Y, left.Width, left.Height, left.Style = 30.0, 30.0, 20.0, 10.0, 9
    left.Update()
    num = dc.DrawingTexts.Add()
    num.X, num.Y = 30.0, 41.0
    cast(num, "IText").Str = "7"
    num.Update()
    cast(d, "IKompasDocument1").SetChanged(ch0)
    cast(be._resolve(opened[0])[0], "IKompasDocument").Active = True      # the user works in the model
    shot = be.view_capture(dh, 1200, mark_findings=True)
    assert be.app().ActiveDocument.PathName == be._resolve(opened[0])[0].PathName   # left where it was
    got = {m["code"] for m in shot["marks"]}
    assert {"DIM_CHAIN_CLOSED", "HOLE_COUNT_MISMATCH"} <= got and not shot.get("marks_error"), shot["marks"]
    assert all(len(m["box_mm"]) == 4 and m["n"] == k for k, m in enumerate(shot["marks"], 1))
    assert sysv.ObjectCount == n0 and bool(cast(d, "IKompasDocument").Changed) == ch0
    out = results_dir()
    (out / "p09_marked_findings.png").write_bytes(base64.b64decode(shot["png_base64"]))


def test_spec_review_counts_the_rows_of_other_products(be, opened, tmp_path):
    """Protocols 49, 59 (lesson 25): a component placed in «Прочие изделия» (part_set_properties spec_section=other —
    a motor, a bearing) is on the sheet, and the review said SPEC_ROW_MISSING about it."""
    files = []
    for nm, mk, sec in (("Плита", "АБВГ.741124.021", None), ("Мотор АИР80", "", "other")):
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])
        be.part_extrude(h, sk["created"][0], depth=5)
        be.part_set_properties(h, marking=mk, name=nm)
        if sec:
            be.part_spec_section(h, sec)
        h = be.doc_save(h, str(tmp_path / f"{nm}.m3d"))["document"]["doc"]
        be._resolve(h)[0].Close(0)
        files.append(str(tmp_path / f"{nm}.m3d"))
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    be.asm_add_component(a, files[0], fixed=True)
    c = be.asm_add_component(a, files[1])["created"][0]
    be.asm_edit(a, "move", c, origin=[0, 0, 5])
    be.part_set_properties(a, marking="АБВГ.301261.023", name="Привод")
    opened.remove(a)
    a = be.doc_save(a, str(tmp_path / "Привод.a3d"))["document"]["doc"]
    opened.append(a)
    s = be.spec_create(a, str(tmp_path / "Привод СП.spw"))["document"]["doc"]
    opened.append(s)
    r = be.doc_review(s)
    assert "SPEC_ROW_MISSING" not in _codes(r["findings"]), r


def test_a_group_specification_is_captured(be, opened, tmp_path):
    """Protocol 60 (A66, A70): view_capture of the lesson's group specification (embodiments) — INTERNAL TypeError
    'memoryview': KOMPAS gave a picture a sheet. A copy of the Tutorials file, opened read-only."""
    import shutil
    src = TUT / "Приемы_работы_в_КОМПАС-3D" / "2.Контактный_элемент" / "Результат" / "Контактный_элемент_АБВГ.152.spw"
    if not src.exists():
        pytest.skip("no Tutorials of KOMPAS v25")
    p = tmp_path / "grp.spw"
    shutil.copy(src, p)                             # kompas-closed: a new file in tmp_path
    h = be.doc_open(str(p), read_only=True)["document"]["doc"]
    opened.append(h)
    r = be.view_capture(h)
    assert r["width"] > 0 and r["height"] > 0 and r["png_base64"], r.keys()

def test_the_datum_and_the_tolerance_frame_of_the_opora_sample_are_read(be, opened, tmp_path):
    """Plan 11 G-4, acceptance 1 (reading): ASCON's «Опора вала» has the datum «В» and a «0,1» frame referring to it
    (lesson 11: «инструментов нет»). The letters are KOMPAS fields («^(#1~В)objid=…~»), so field_text decodes them;
    the sign stays KOMPAS's own «@25~» code (a sign-code table is not in the help or the API — recorded)."""
    d = _copy(OPORA, tmp_path)
    dh = _open(be, opened, d / "Опора_вала_АБВ.001_результат.cdw")
    rep = be.drw_read(dh)
    rows = [v for v in rep.get("views") or [] if v.get("bases") or v.get("tolerances")]
    assert rows, rep
    letters = {b["letter"] for v in rows for b in (v.get("bases") or [])}
    assert "В" in letters, letters
    frames = [t["cells"] for v in rows for t in (v.get("tolerances") or []) if t.get("cells")]
    assert any(len(c) >= 3 and c[1] == "0,1" and c[2] == "В" for c in frames), frames
