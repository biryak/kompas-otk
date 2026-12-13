"""Live: free specification rows — Документация, Прочие изделия, Материалы (research 04, gap 9; spikes s33, s33b).
Only our own temporary documents."""

import os

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=99)


def _close(be, handles):
    for h in reversed(handles):
        try:
            be._resolve(h)[0].Close(0)
        except Exception:  # noqa: BLE001
            pass


def test_free_rows_add_edit_delete(be):
    from kompas_mcp.errors import KompasMcpError
    s = be.doc_create("specification")["document"]["doc"]
    try:
        r = be.spec_edit(s, add=[
            {"section": "Документация", "designation": "АБВГ.301261.010 СБ", "name": "Сборочный чертеж"},
            {"section": "Прочие изделия", "name": "Электродвигатель АИР80А4", "quantity": "1"},
            {"section": "Материалы", "name": "Герметик Анатерм-6В", "quantity": "0,05", "note": "кг"}])
        assert len(r["added"]) == 3 and r["receipt"]["undo_supported"] is False and r["receipt"]["before"] == []
        rows = be.inspect_model(s, [])["free_rows"]
        by_name = {x["name"]: x for x in rows}
        assert by_name["Сборочный чертеж"]["designation"] == "АБВГ.301261.010 СБ"
        assert by_name["Сборочный чертеж"]["section"] == "Документация"
        assert by_name["Герметик Анатерм-6В"]["note"] == "кг"
        motor = by_name["Электродвигатель АИР80А4"]
        # positions: KOMPAS fills them by its own settings, not always at once (live 0.6.0 runs) - not checked
        r = be.spec_edit(s, edit=[{"id": motor["id"], "quantity": "2"}],
                         delete=[by_name["Герметик Анатерм-6В"]["id"]])
        assert r["changed_rows"][0]["quantity"] == "2" and r["deleted"] == [by_name["Герметик Анатерм-6В"]["id"]]
        rows = {x["name"]: x for x in be.inspect_model(s, [])["free_rows"]}
        assert rows["Электродвигатель АИР80А4"]["quantity"] == "2" and "Герметик Анатерм-6В" not in rows
        with pytest.raises(KompasMcpError) as e:
            be.spec_edit(s, add=[{"section": "Болты", "name": "Вал"}])
        assert e.value.code.value == "VALIDATION"
        with pytest.raises(KompasMcpError) as e:
            be.spec_edit(s, delete=["1"])
        assert e.value.code.value == "NOT_FOUND"
    finally:
        _close(be, [s])


def test_a_name_in_two_lines(be):
    """Plan 09 cause 3 (lessons 12, 22, 32, 33: «Автоперенос строки», the sample's «Пластина / вертикальная»); s281:
    a name with a line break is two lines of the cell — the row takes two lines of the table; it reads back as given."""
    from kompas_mcp.backends.com import cast
    s = be.doc_create("specification")["document"]["doc"]
    try:
        r = be.spec_edit(s, add=[{"section": "Прочие изделия", "name": "Пластина\nвертикальная", "quantity": "2"}])
        assert r["changed_rows"][0]["name"] == "Пластина\nвертикальная"
        _, descr = be._spec_descr(s)
        objs = descr.BaseObjects
        o = next(cast(objs.Item(i), "ISpecificationBaseObject") for i in range(objs.Count)
                 if str(int(cast(objs.Item(i), "ISpecificationBaseObject").UniqueNumber)) == r["added"][0])
        t = cast(o.Columns.Column(5, 1, 0), "ISpecificationColumn").Text
        assert [t.TextLine(k).Str for k in range(t.Count)] == ["Пластина", "вертикальная"]
    finally:
        _close(be, [s])


def test_rows_from_the_model_are_not_free(be, tmp_path):
    handles = []
    try:
        files = []
        for nm, mk in (("Пластина", "АБВГ.741124.001"), ("Шайба", "АБВГ.758491.002")):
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
        be.part_set_properties(a, marking="АБВГ.301261.010", name="Узел")
        a = be.doc_save(a, str(tmp_path / "Узел.a3d"))["document"]["doc"]
        handles[-1] = a
        s = be.spec_create(a, str(tmp_path / "Узел СП.spw"))["document"]["doc"]
        handles.append(s)
        be.spec_edit(s, add=[{"section": "Документация", "designation": "АБВГ.301261.010 СБ",
                              "name": "Сборочный чертеж"}])
        rep = be.inspect_model(s, [])
        assert [x["name"] for x in rep["free_rows"]] == ["Сборочный чертеж"]
        with pytest.raises(Exception, match="section must be one of"):   # a model is attached: «Детали» come from it
            be.spec_edit(s, add=[{"section": "Детали", "name": "Вал"}])
        assert {"Пластина", "Шайба"} <= {x.get("name") for x in rep["rows"]}
    finally:
        _close(be, handles)


def test_a_replaced_specification_keeps_its_free_rows(be, tmp_path):
    """П.30 / gap И2 (s108): spec_create over an existing .spw (overwrite approved by the tool) used to lose the rows
    spec_edit had added; now they are read from the old file and put back, once each."""
    handles = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])
        be.part_extrude(h, sk["created"][0], depth=3)
        be.part_set_properties(h, marking="АБВГ.741124.001", name="Пластина")
        h = be.doc_save(h, str(tmp_path / "Пластина.m3d"))["document"]["doc"]
        be._resolve(h)[0].Close(0)
        a = be.doc_create("assembly")["document"]["doc"]
        handles.append(a)
        be.asm_add_component(a, str(tmp_path / "Пластина.m3d"), fixed=True)
        be.part_set_properties(a, marking="АБВГ.301261.010", name="Узел")
        a = be.doc_save(a, str(tmp_path / "Узел.a3d"))["document"]["doc"]
        handles[-1] = a
        sp = str(tmp_path / "Узел СП.spw")
        s = be.spec_create(a, sp)["document"]["doc"]
        be.spec_edit(s, add=[{"section": "Документация", "designation": "АБВГ.301261.010 СБ",
                              "name": "Сборочный чертеж"},
                             {"section": "Материалы", "name": "Герметик", "quantity": "0,05", "note": "кг"}])
        h2 = be.doc_create("part")["document"]["doc"]
        sk2 = be.sketch_create(h2, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 10, "h": 10}])
        be.part_extrude(h2, sk2["created"][0], depth=2)
        be.part_set_properties(h2, marking="АБВГ.741124.002", name="Втулка")
        h2 = be.doc_save(h2, str(tmp_path / "Втулка.m3d"))["document"]["doc"]
        be._resolve(h2)[0].Close(0)
        be.spec_edit(s, attach=[str(tmp_path / "Втулка.m3d")])      # a document of its own, besides the assembly
        be.doc_save(s, sp)
        r = be.spec_create(a, sp)                                    # the old one is open and unchanged: replaced
        handles.append(r["document"]["doc"])
        assert r["kept_free_rows"] == 2, r.get("warnings")
        # IAttachedDocuments.Item(i) reads the last attached document for every i (s144): the answer is the proof
        assert any("Втулка.m3d" in w and "attached again" in w for w in r.get("warnings", [])), r.get("warnings")
        free = be.inspect_model(r["document"]["doc"], [])["free_rows"]
        assert sorted(x["name"] for x in free) == ["Герметик", "Сборочный чертеж"], free
        assert {x["name"]: x.get("note") for x in free}["Герметик"] == "кг"
    finally:
        _close(be, handles)


def test_reserve_rows_of_a_section_are_read_and_set(be):
    """П.30 / gap И4 (s110): spec_edit(reserve={'Детали': 0}) sets ReserveStringCount of the section and the answer
    reads it back; inspect_model shows reserve_rows for every section (KOMPAS default 2); a bad name changes nothing."""
    from kompas_mcp.errors import KompasMcpError
    s = be.doc_create("specification")["document"]["doc"]
    try:
        assert be.inspect_model(s, [])["reserve_rows"]["Детали"] == 2
        r = be.spec_edit(s, reserve={"Детали": 0, "Материалы": 5})
        assert r["reserve_rows"]["Детали"] == 0 and r["reserve_rows"]["Материалы"] == 5
        assert be.inspect_model(s, [])["reserve_rows"]["Материалы"] == 5
        with pytest.raises(KompasMcpError) as e:
            be.spec_edit(s, reserve={"Детали": 1, "Болты": 2})
        assert e.value.code.value == "VALIDATION"
        assert be.inspect_model(s, [])["reserve_rows"]["Детали"] == 0        # the bad call changed nothing
    finally:
        _close(be, [s])


def test_a_manual_specification_takes_part_and_standard_rows(be):
    """П.30 / gap И8 (s109): with no attached model nothing is filled from one, so spec_edit also writes the sections
    «Сборочные единицы», «Детали», «Стандартные изделия»; with an attached model they stay refused."""
    s = be.doc_create("specification")["document"]["doc"]
    try:
        r = be.spec_edit(s, add=[
            {"section": "Детали", "designation": "АБВГ.741124.001", "name": "Пластина", "quantity": "2"},
            {"section": "Стандартные изделия", "name": "Болт М6х20 ГОСТ 7798-70", "quantity": "4"},
            {"section": "Сборочные единицы", "designation": "АБВГ.301261.010", "name": "Узел"}])
        assert len(r["added"]) == 3
        free = be.inspect_model(s, [])["free_rows"]
        assert {x["section"] for x in free} == {"Детали", "Стандартные изделия", "Сборочные единицы"}, free
        assert {x["name"]: x.get("quantity") for x in free}["Пластина"] == "2"
    finally:
        _close(be, [s])


def test_a_document_is_attached_to_an_existing_specification(be, tmp_path):
    """П.30 / gap И3: spec_edit(attach=[path]) attaches a model to a specification that was made without one;
    inspect_model lists the attached documents."""
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])
    be.part_extrude(h, sk["created"][0], depth=3)
    be.part_set_properties(h, marking="АБВГ.741124.001", name="Пластина")
    p = str(tmp_path / "Пластина.m3d")
    h = be.doc_save(h, p)["document"]["doc"]
    be._resolve(h)[0].Close(0)
    s = be.doc_create("specification")["document"]["doc"]
    try:
        assert be.inspect_model(s, [])["attached"] == []
        r = be.spec_edit(s, attach=[p])
        assert r["attached"][0]["file"].endswith("Пластина.m3d"), r
        assert be.inspect_model(s, [])["attached"][0].get("marking") == "АБВГ.741124.001"
    finally:
        _close(be, [s])


def test_a_group_assembly_gets_a_simple_specification_with_a_warning(be, tmp_path):
    """П.30 / gap И5: an assembly with embodiments gives a simple specification of the current one; the answer says
    so instead of passing it off as the group one."""
    handles = []
    try:
        h = be.doc_create("part")["document"]["doc"]
        sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])
        be.part_extrude(h, sk["created"][0], depth=3)
        be.part_set_properties(h, marking="АБВГ.741124.001", name="Пластина")
        h = be.doc_save(h, str(tmp_path / "Пластина.m3d"))["document"]["doc"]
        be._resolve(h)[0].Close(0)
        a = be.doc_create("assembly")["document"]["doc"]
        handles.append(a)
        be.asm_add_component(a, str(tmp_path / "Пластина.m3d"), fixed=True)
        be.part_set_properties(a, marking="АБВГ.301261.010", name="Узел")
        be.embodiment(a, "create", number="01")
        a = be.doc_save(a, str(tmp_path / "Узел.a3d"))["document"]["doc"]
        handles[-1] = a
        r = be.spec_create(a, str(tmp_path / "Узел СП.spw"))
        handles.append(r["document"]["doc"])
        assert any("SIMPLE specification" in w for w in r["warnings"]), r.get("warnings")
    finally:
        _close(be, handles)


def test_bad_input_of_spec_edit_attaches_nothing(be, tmp_path):
    """perf 1e525d3 P2: a call with a bad row or reserve name is refused BEFORE a document is attached or a reserve
    count is written; a file already attached is not attached twice."""
    h = be.doc_create("part")["document"]["doc"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])
    be.part_extrude(h, sk["created"][0], depth=3)
    p = str(tmp_path / "Блок.m3d")
    h = be.doc_save(h, p)["document"]["doc"]
    be._resolve(h)[0].Close(0)
    s = be.doc_create("specification")["document"]["doc"]
    try:
        with pytest.raises(Exception, match="section must be one of"):
            be.spec_edit(s, attach=[p], add=[{"section": "Детали", "name": "Вал"}])    # «Детали» close once attached
        assert be.inspect_model(s, [])["attached"] == []
        with pytest.raises(Exception, match="reserve"):
            be.spec_edit(s, attach=[p], reserve={"Болты": 1})
        assert be.inspect_model(s, [])["attached"] == []
        be.spec_edit(s, attach=[p])
        again = be.spec_edit(s, attach=[p])                                           # the same file: no second one
        assert len(again["attached"]) == 1, again
    finally:
        _close(be, [s])


def test_positions_read_before_save_are_called_provisional(be, tmp_path):
    """Pass 71 (lesson 12, B55-B57; s289): right after spec_edit(add) a bolt read position 2, after doc_save 4 (the
    number KOMPAS shows) - KOMPAS counts positions only at a save. spec_edit and inspect_model say so until the save."""
    s = be.doc_create("specification")["document"]["doc"]
    hs = [s]
    try:
        s = be.doc_save(s, path=str(tmp_path / "pos.spw"))["document"]["doc"]
        hs.append(s)
        r = be.spec_edit(s, add=[
            {"section": "Детали", "format": "А4", "designation": "X.001", "name": "Деталь", "quantity": 1},
            {"section": "Стандартные изделия", "name": "Болт M6", "quantity": 2}])
        assert any("when the specification is saved" in w for w in r.get("warnings", [])), r
        before = be.inspect_model(s, [])
        assert any("when the specification is saved" in w for w in before.get("warnings", [])), before
        be.doc_save(s)
        after = be.inspect_model(s, [])
        assert not any("when the specification is saved" in w for w in after.get("warnings", [])), after
        bolt = [x for x in after["free_rows"] if x["name"] == "Болт M6"][0]
        old = [x for x in before["free_rows"] if x["name"] == "Болт M6"][0]
        assert bolt["position"] != old["position"], (old, bolt)        # the reason for the warning (s289: 2 -> 4)
        # plan 11 G-8: the «Формат» column is read now (it was skipped, so a format set by the designer was invisible)
        detail = [x for x in after["free_rows"] if x["name"] == "Деталь"][0]
        assert detail.get("format") == "А4", (detail, after["free_rows"])
    finally:
        _close(be, hs)  # kompas-closed: our temp specification
