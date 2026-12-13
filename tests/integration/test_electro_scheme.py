"""Live (plan 10-И П7, s258, s271): a scheme on a sheet — УГО fragments inserted with refdes / name / pins (the
server's attribute on the insertion), wires as line segments; read back as a list of elements and nets after save and
reopen; its ПЭ3 made from it."""

import os

import pytest

pytestmark = [pytest.mark.kompas, pytest.mark.electro,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]

R_PINS = {"1": [-8, 0], "2": [8, 0]}


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=1002)


def test_scheme_of_three_resistors_reads_back_and_gives_its_pe3(be, tmp_path):
    from kompas_mcp.backends.com import cast
    fr = be.doc_create("fragment")["document"]["doc"]
    be.drw_draw(fr, 0, [{"type": "rect", "x": -5, "y": -2, "w": 10, "h": 4},
                        {"type": "line", "x1": -8, "y1": 0, "x2": -5, "y2": 0},
                        {"type": "line", "x1": 5, "y1": 0, "x2": 8, "y2": 0}])
    fp = str(tmp_path / "R_2728.frw")
    fr = be.doc_save(fr, fp)["document"]["doc"]
    cast(be._resolve(fr)[0], "IKompasDocument").Close(0)
    name = "Резистор С2-33Н-0,125-10 кОм±5%"
    dh = p3 = t4 = None
    try:
        dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
        r = be.drw_draw(dh, 0, [
            {"type": "insert", "file": fp, "x": 100, "y": 200, "refdes": "R1", "name": name, "pins": R_PINS},
            {"type": "insert", "file": fp, "x": 140, "y": 200, "refdes": "R2", "name": name, "pins": R_PINS},
            {"type": "insert", "file": fp, "x": 120, "y": 180, "angle": 90, "refdes": "R3", "name": name,
             "pins": R_PINS},
            {"type": "line", "x1": 108, "y1": 200, "x2": 132, "y2": 200},       # R1:2 — R2:1
            {"type": "line", "x1": 120, "y1": 200, "x2": 120, "y2": 188},       # junction to R3:2
            {"type": "text", "x": 97, "y": 204, "text": "R1"}, {"type": "text", "x": 137, "y": 204, "text": "R2"},
            {"type": "text", "x": 123, "y": 178, "text": "R3"}])
        assert [x.get("refdes") for x in r["drawn"][:3]] == ["R1", "R2", "R3"]
        p = str(tmp_path / "scheme.cdw")
        dh = be.doc_save(dh, p)["document"]["doc"]
        cast(be._resolve(dh)[0], "IKompasDocument").Close(0)
        dh = be.doc_open(p)["document"]["doc"]
        sc = be.drw_read(dh)["scheme"]
        v = sc["views"][0]
        els = {e["ref"]: e for e in v["elements"]}
        assert set(els) == {"R1", "R2", "R3"} and els["R1"]["name"] == name and els["R1"]["symbol"] == "R_2728"
        assert els["R3"]["pins"]["2"] == pytest.approx([120, 188], abs=1e-3)      # turned 90°: (8, 0) -> (0, 8)
        assert v["nets"] == [["R1:2", "R2:1", "R3:2"]]
        assert v["unconnected_pins"] == ["R1:1", "R2:2", "R3:1"] and "open_wire_ends" not in v
        p3 = be.pe3_create(str(tmp_path / "scheme_pe3.cdw"), assembly=dh)
        assert p3["elements"] == 3 and p3["lines"] == 1                        # «R1…R3», one name, 3
        t4 = be.te4_create(str(tmp_path / "scheme_te4.cdw"), assembly=dh, wire_data="МГТФ 0,12")
        assert t4["wires"] == 2 and t4["sheets"] == 1 and t4["unconnected_pins"] == ["R1:1", "R2:2", "R3:1"]
        tabs = cast(be._views(be._resolve(t4["doc"])[0]).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
        rows = []
        for i in range(int(tabs.Count)):
            tb = cast(tabs.Item(i), "ITable")
            rows += [[str(cast(cast(tb.Cell(r, c), "ITableCell").Text, "IText").Str) for c in range(5)]
                     for r in range(int(tb.RowsCount))]
        assert rows[0][1:3] == ["Откуда идет", "Куда поступает"]
        assert rows[1:] == [["1", "R1:2", "R2:1", "МГТФ 0,12", ""], ["2", "R2:1", "R3:2", "МГТФ 0,12", ""]]
        noise = {"NO_GENERAL_ROUGHNESS", "NO_TECH_REQUIREMENTS", "NOT_IN_MODEL"}
        rv = be.doc_review(dh)                         # the scheme: its own checks, no part-drawing findings
        codes = {(f["code"], f.get("field")) for f in rv["findings"]}
        assert rv["kind"] == "scheme" and ("SCHEME_PIN_UNCONNECTED", None) in codes
        assert not {c for c, _ in codes} & noise and ("STAMP_EMPTY", "material") not in codes
        rv = be.doc_review(t4["doc"])                  # the ТЭ4 sheet: a text document
        codes = {(f["code"], f.get("field")) for f in rv["findings"]}
        assert rv["kind"] == "text_document" and not {c for c, _ in codes} & noise
        assert ("STAMP_EMPTY", "material") not in codes and not any(c.startswith("SCHEME_") for c, _ in codes)
    finally:
        if t4 is not None:
            be._resolve(t4["doc"])[0].Close(0)
        if p3 is not None:
            be._resolve(p3["doc"])[0].Close(0)
        if dh is not None:
            be._resolve(dh)[0].Close(0)


def test_ugo_from_the_electric_base_inserts_with_its_pins(be, tmp_path):
    """s272: the symbol drawn from the KOMPAS-Электрик base into a fragment of the local folder (made once), inserted
    with the base's pins; a symbol the decoder does not know is refused by name."""
    from kompas_mcp.ecad import ugo_ke
    from kompas_mcp.errors import KompasMcpError
    db = ugo_ke.find_db()
    if db is None:
        pytest.skip("no KOMPAS-Электрик base on this machine")
    refused = next((c["ugo"] for c in ugo_ke.search("", db)["candidates"] if "not_drawn" in c), None)
    dh = None
    try:
        dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
        r = be.drw_draw(dh, 0, [
            {"type": "insert", "ugo": "Резисторы: Постоянный", "x": 100, "y": 200, "refdes": "R1", "name": "R"},
            {"type": "insert", "ugo": "Конденсаторы: Постоянный", "x": 140, "y": 200, "refdes": "C1", "name": "C"},
            {"type": "line", "x1": 100, "y1": 200, "x2": 140, "y2": 200}])
        assert [x.get("refdes") for x in r["drawn"][:2]] == ["R1", "C1"]
        v = be.drw_read(dh)["scheme"]["views"][0]
        els = {e["ref"]: e for e in v["elements"]}
        assert els["R1"]["symbol"] == "Резисторы: Постоянный"
        assert els["R1"]["pins"] == {"1": [100, 220], "2": [100, 200]}          # the base's pins, vertical
        assert v["nets"] == [["C1:1", "R1:2"]]                    # the capacitor: pin 1 at its foot
        gone = be.drw_view_edit(dh, 0, delete=[r["drawn"][1]["ref"]])["deleted"]     # pass 67 F-B67-2
        assert [g["kind"] for g in gone] == ["insert"]
        assert [e["ref"] for e in be.drw_read(dh)["scheme"]["views"][0]["elements"]] == ["R1"]
        if refused:
            with pytest.raises(KompasMcpError, match="not drawn"):
                be.drw_draw(dh, 0, [{"type": "insert", "ugo": refused, "x": 60, "y": 100, "refdes": "A1"}])
    finally:
        if dh is not None:
            be._resolve(dh)[0].Close(0)


def test_fragment_of_a_kompas_library_by_its_name(be, tmp_path):
    """s273: «ELECTRO.LFR|folder|name» inserted by reference, kept after save and reopen; as a scheme element with
    refdes it reads back with its name as the symbol."""
    from kompas_mcp import lfr
    from kompas_mcp.backends.com import cast
    from kompas_mcp.errors import KompasMcpError
    ref = "ELECTRO.LFR|Элементы электросхем|Контакты|Замкнутый"
    try:
        lfr.resolve(ref)
    except ValueError:
        pytest.skip("no ELECTRO.LFR of KOMPAS here")
    dh = None
    try:
        dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
        be.drw_draw(dh, 0, [{"type": "insert", "fragment": ref, "x": 100, "y": 200, "refdes": "SA1", "pins": {
            "1": [0, 0]}}])
        with pytest.raises(KompasMcpError, match="the same name"):
            be.drw_draw(dh, 0, [{"type": "insert", "fragment": "ELECTRO.LFR|Замкнутый", "x": 150, "y": 200}])
        p = str(tmp_path / "lfr.cdw")
        dh = be.doc_save(dh, p)["document"]["doc"]
        cast(be._resolve(dh)[0], "IKompasDocument").Close(0)
        dh = be.doc_open(p)["document"]["doc"]
        el = be.drw_read(dh)["scheme"]["views"][0]["elements"]
        assert [(e["ref"], e["symbol"], e["x"], e["y"]) for e in el] == [("SA1", "Замкнутый", 100, 200)]
    finally:
        if dh is not None:
            be._resolve(dh)[0].Close(0)
