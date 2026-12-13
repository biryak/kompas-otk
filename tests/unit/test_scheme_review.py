"""The review of a scheme and of a text document sheet (plan 10-И П7): no part-drawing noise, the scheme's own
checks. Without KOMPAS."""
from types import SimpleNamespace

from kompas_mcp.backends.com_review import ReviewOps
from kompas_mcp.findings_ru import present
from kompas_mcp.review import drawing_text_findings, scheme_findings


def _scheme(**row):
    els = [{"ref": "R1", "name": "Резистор"}, {"ref": "C1", "name": "Конденсатор"}]
    return {"views": [{"view": 1, "elements": els, "nets": [], **row}]}


def test_a_clean_scheme_has_no_findings():
    assert scheme_findings(_scheme()) == []


def test_an_element_drawn_apart_is_no_duplicate():
    sc = _scheme()                                   # pass 67 F-B67-1: a relay's coil and contact, one K1
    sc["views"][0]["elements"] += [{"ref": "K1", "name": "Реле РЭС-49"}, {"ref": "K1", "name": "Реле РЭС-49"}]
    assert scheme_findings(sc) == []


def test_scheme_findings():
    sc = _scheme(wire_to_nothing=["R1:1"], open_wire_ends=[[10.0, 5.0]], unconnected_pins=["C1:2"])
    sc["views"].append({"view": 2, "elements": [{"ref": "R1", "name": "Конденсатор"}], "nets": []})
    sc["pins_unreadable"] = ["C1"]
    fs = {f["code"]: f for f in scheme_findings(sc)}
    assert fs["SCHEME_REFDES_DUPLICATE"]["severity"] == "error" and fs["SCHEME_REFDES_DUPLICATE"]["refs"] == ["R1"]
    assert fs["SCHEME_WIRE_TO_NOTHING"]["pins"] == ["R1:1"] and fs["SCHEME_WIRE_TO_NOTHING"]["view"] == 1
    assert fs["SCHEME_WIRE_OPEN_END"]["points"] == [[10.0, 5.0]]
    assert fs["SCHEME_PIN_UNCONNECTED"]["severity"] == "info"
    assert fs["SCHEME_PINS_UNREADABLE"]["refs"] == ["C1"]
    out = present({"findings": list(fs.values())}, "scheme")
    assert all(f["ru"] for f in out["findings"])
    assert "позиционные обозначения: дубли" in out["coverage"]["checked"]


def test_no_material_finding_off_a_part_drawing():
    rep = {"views": [], "technical_requirements": []}
    cells = {"name": "Схема", "designation": "", "material": ""}
    codes = [(f["code"], f.get("field")) for f in drawing_text_findings(rep, cells, assembly=False)]
    assert ("STAMP_EMPTY", "material") in codes
    codes = [(f["code"], f.get("field")) for f in drawing_text_findings(rep, cells, assembly=False, part=False)]
    assert ("STAMP_EMPTY", "material") not in codes and ("STAMP_EMPTY", "designation") in codes


def test_sheet_kind():
    def ls(lib, n):
        return SimpleNamespace(LayoutLibraryFileName=lib, LayoutStyleNumber=n)
    lyt = r"C:\Program Files\ASCON\KOMPAS-3D v25\Sys\GRAPHIC.LYT"
    assert ReviewOps._sheet_kind({"scheme": {"views": []}}, ls(lyt, 1.0)) == "scheme"
    assert ReviewOps._sheet_kind({}, ls(lyt, 3.0)) == "text_document"
    assert ReviewOps._sheet_kind({}, ls(lyt.replace("GRAPHIC", "GRAPHIC_2023"), 3.0)) == "text_document"
    assert ReviewOps._sheet_kind({}, ls(lyt, 1.0)) == "drawing"
    assert ReviewOps._sheet_kind({}, ls(r"C:\x\other.lyt", 3.0)) == "drawing"

# ---- ГОСТ 2.710 / 2.702 (G-9): the designator and the pin numbers
def test_an_element_without_a_designator_is_named():
    sc = _scheme()
    sc["views"][0]["elements"].append({"ref": "", "name": "Резистор", "symbol": "R"})
    fs = [f for f in scheme_findings(sc) if f["code"] == "SCHEME_NO_DESIGNATOR"]
    assert len(fs) == 1 and fs[0]["severity"] == "warning" and fs[0]["symbols"] == ["R"], fs
    assert scheme_findings(_scheme()) == []


def test_a_pin_number_used_twice_in_one_element_is_named():
    sc = _scheme()
    sc["pins_duplicated"] = [{"ref": "K1", "pins": ["2"]}]
    fs = [f for f in scheme_findings(sc) if f["code"] == "SCHEME_PIN_DUPLICATE"]
    assert len(fs) == 1 and fs[0]["refs"] == ["K1"] and "K1" in fs[0]["message"], fs

# ---- ГОСТ 2.702: the scheme against its перечень (ПЭ3)
def _pe3(*pairs):
    from types import SimpleNamespace
    return [SimpleNamespace(refs=list(refs), name=name, text="") for refs, name in pairs]


def test_an_element_missing_from_the_pe3_is_named():
    from kompas_mcp.review import scheme_vs_pe3_findings
    fs = scheme_vs_pe3_findings(_scheme(), _pe3((["R1"], "Резистор")))
    assert [(f["code"], f["severity"]) for f in fs] == [("SCHEME_PE3_MISSING", "warning")], fs
    assert fs[0]["refs"] == ["C1"]


def test_a_pe3_row_without_its_element_is_info_and_a_name_difference_too():
    from kompas_mcp.review import scheme_vs_pe3_findings
    rows = _pe3((["R1"], "Резистор МЛТ"), (["C1"], "Конденсатор"), (["R2"], "Резистор"))
    codes = {f["code"] for f in scheme_vs_pe3_findings(_scheme(), rows)}
    assert codes == {"SCHEME_PE3_EXTRA", "SCHEME_PE3_NAME"}, codes


def test_a_matching_pe3_and_scheme_are_quiet():
    from kompas_mcp.review import scheme_vs_pe3_findings
    assert scheme_vs_pe3_findings(_scheme(), _pe3((["R1"], "резистор"), (["C1"], "Конденсатор"))) == []

# ---- ГОСТ 2.702: a wire must not pass through the body of a symbol (plan 11 G-9)
def test_a_wire_through_the_symbol_body_is_found():
    from kompas_mcp.scheme import segment_hits_box, wires_through
    box = (0.0, 0.0, 20.0, 10.0)
    assert segment_hits_box((-10.0, 5.0), (30.0, 5.0), box)          # straight through
    assert not segment_hits_box((-10.0, 0.0), (0.0, 0.0), box)       # ends on the border at a pin
    assert not segment_hits_box((-10.0, 5.0), (-1.0, 5.0), box)      # stops short
    assert not segment_hits_box((-10.0, -10.0), (-1.0, 20.0), box)   # outside
    hits = wires_through([((-10.0, 5.0), (30.0, 5.0))], {"R1": box})
    assert hits and hits[0]["ref"] == "R1" and hits[0]["wire"] == [[-10.0, 5.0], [30.0, 5.0]], hits


def test_a_scheme_reports_a_wire_through_a_symbol():
    sc = _scheme()
    sc["views"][0]["wire_through"] = [{"ref": "R1", "wire": [[-10.0, 5.0], [30.0, 5.0]]}]
    fs = [f for f in scheme_findings(sc) if f["code"] == "SCHEME_WIRE_THROUGH_UGO"]
    assert len(fs) == 1 and fs[0]["severity"] == "warning" and fs[0]["refs"] == ["R1"], fs
