"""Plan 09, protocol 42 (second pass of lessons 1-3) and later passes, split from test_p09_protocol42 on 03.12.2026:
live tests of the gaps they proved in parts and assemblies - sketches of a sample, patterns, surfaces, chamfers and
fillets, mates, materials from the density table, the recalculations of lesson 17."""
# ruff: noqa: F811  (the fixtures imported from p09_common are the tests' parameters)
import pytest
from p09_common import TUT, _plate, be, opened  # noqa: F401  (fixtures)

SAMPLE = TUT / "Азбука_КОМПАС-3D" / "1.Вилка" / "Вилка_Другой_способ.m3d"


@pytest.mark.skipif(not SAMPLE.exists(), reason="ASCON sample not installed")
def test_sketches_section_survives_an_extrusion_along_a_contour(be, opened):
    """The sample extrudes along a «Контур» that has no sketch: inspect_model(sketches) died with AttributeError."""
    r = be.doc_open(str(SAMPLE), read_only=True)
    h = r["document"]["doc"]
    opened.append(h)
    out = be.inspect_model(h, sections=["sketches"])
    assert isinstance(out.get("sketches"), list), out


def test_mirror_of_a_pattern_of_through_cuts_warns(be, opened, tmp_path):
    """Protocol 43 (lesson 4, step 20): the mirror of a circular pattern of «through all» cuts said ok with no word that
    KOMPAS re-evaluates the depth of every copy (the single cut's mirror did warn)."""
    h, _ = _plate(be, opened, tmp_path, name="mirpat_p43")
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 20, "yc": 0, "r": 3}], name="Отв")["created"][0]
    cut = be.part_extrude(h, sk, op="cut", through=True, direction="both", name="Вырез")["created"][0]
    pat = be.part_pattern(h, "circular", [cut], axis="Z", count=3)["created"][0]
    r = be.part_pattern(h, "mirror", [pat], plane="ZY")
    assert any("not blind" in w for w in r.get("warnings", [])), r


def test_components_of_an_assembly_say_when_a_part_file_is_newer(be, opened, tmp_path):
    """Protocol 46 (lesson 17): parts saved after the assembly — the placements read at once after doc_open were the old
    ones, valid and with no word; collisions then moved the cover."""
    import os
    _, part = _plate(be, opened, tmp_path, "pl_p46")
    a = be.doc_create("assembly")["document"]["doc"]
    opened.append(a)
    be.asm_add_component(a, part, fixed=True)
    asm = str(tmp_path / "asm_p46.a3d")
    a = be.doc_save(a, asm)["document"]["doc"]
    opened[-1] = a
    assert "warnings" not in be.asm_components(a)
    for h in reversed(opened):
        be._resolve(h)[0].Close(0)
    opened.clear()
    os.utime(part, (os.path.getmtime(asm) + 60,) * 2)       # kompas-closed: the part is closed above
    a = be.doc_open(asm, read_only=True)["document"]["doc"]
    opened.append(a)
    w = be.asm_components(a).get("warnings")
    assert w and "pl_p46.m3d" in w[0], w


def _two_surfaces(be, opened, tmp_path, name, cut_x):
    """A 100 x 60 surface (y = 0) and a cutting surface at x = cut_x; returns the doc and the two face handles."""
    h = be.doc_create("part")["document"]["doc"]
    h = be.doc_save(h, str(tmp_path / f"{name}.m3d"))["document"]["doc"]
    opened.append(h)
    s1 = be.sketch_create(h, "XY", [{"type": "line", "x1": 0, "y1": 0, "x2": 100, "y2": 0}])["created"][0]
    be.part_sweep_loft(h, "surface", surface={"op": "extrude", "sketch": s1, "depth": 60})
    s2 = be.sketch_create(h, "XY", [{"type": "line", "x1": cut_x, "y1": -20, "x2": cut_x, "y2": 20}])["created"][0]
    be.part_sweep_loft(h, "surface", surface={"op": "extrude", "sketch": s2, "depth": 100})
    fs = be.select(h, {"kind": "face"})["candidates"]
    return (h, next(f["topo"] for f in fs if abs(f["area_mm2"] - 6000) < 1),
            next(f["topo"] for f in fs if abs(f["area_mm2"] - 4000) < 1))


def test_surface_trim_names_the_areas_and_warns_when_a_sliver_is_left(be, opened, tmp_path):
    """Protocols 49, 50: part_sweep_loft(surface trim) without reverse kept two strips of 43.96 mm2 of a 5 350 mm2 face
    and answered ok (the box before and after was the same). The answer gives the areas; a kept part under a third of
    the surface warns and names the other side. The cutter at x = 95 keeps 300 of 6000 mm2 by default."""
    h, face, cutter = _two_surfaces(be, opened, tmp_path, "trim_a_p53", 95)
    r = be.part_sweep_loft(h, "surface", surface={"op": "trim", "surface": face, "cutter": cutter})
    assert r["trim"]["area_mm2"] == {"before": 6000.0, "kept": 300.0, "other_side": 5700.0}, r["trim"]
    w = " ".join(r.get("warnings", []))
    assert "kept 300.00 of 6000.00" in w and "reverse=true" in w, r.get("warnings")


def test_surface_trim_that_keeps_the_larger_part_is_silent(be, opened, tmp_path):
    """Protocol 49, 50 (the negative): the same cut with reverse=true keeps 5700 of 6000 mm2, and a cut at x = 30 keeps
    4200 (70 %): no warning, the areas are still there."""
    h, face, cutter = _two_surfaces(be, opened, tmp_path, "trim_b_p53", 95)
    r = be.part_sweep_loft(h, "surface", surface={"op": "trim", "surface": face, "cutter": cutter, "reverse": True})
    assert r["trim"]["area_mm2"]["kept"] == 5700.0 and not r.get("warnings"), r
    h2, face2, cutter2 = _two_surfaces(be, opened, tmp_path, "trim_c_p53", 30)
    r2 = be.part_sweep_loft(h2, "surface", surface={"op": "trim", "surface": face2, "cutter": cutter2})
    assert r2["trim"]["area_mm2"]["kept"] == 4200.0 and not r2.get("warnings"), r2


def test_tangent_mate_that_puts_the_part_into_the_material_says_so(be, opened, tmp_path):
    """Protocols 49, 50 (lesson 24): asm_mate(tangent) put a crank inside the wall of a slot, ok and valid. A pin
    (x 30..40 inside the plate face x = 40, or 40..50 outside) is mated tangent to the plate's end face: the warning
    names the shared volume exactly when the pin's box lies inside the plate, whichever alignment put it there."""
    _, plate = _plate(be, opened, tmp_path, name="plate_t_p53")          # x -40..40, y -20..20, z 0..20
    d = be.doc_create("part")["document"]["doc"]
    opened.append(d)
    sk = be.sketch_create(d, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": 5}])["created"][0]
    be.part_extrude(d, sk, depth=30)
    pin = str(tmp_path / "pin_t_p53.m3d")
    opened[-1] = be.doc_save(d, pin)["document"]["doc"]
    seen = {}
    for al in (None, "same", "opposite"):
        ah = be.doc_create("assembly")["document"]["doc"]
        opened.append(ah)
        ca = be.asm_add_component(ah, plate, fixed=True)["created"][0]
        cb = be.asm_add_component(ah, pin)["created"][0]
        end = be.select(ah, {"kind": "face", "surface_type": "plane", "normal": [1, 0, 0], "created_by": ca,
                             "expect_count": 1})["candidates"][0]["topo"]
        cyl = be.select(ah, {"kind": "face", "surface_type": "cylinder", "created_by": cb,
                             "expect_count": 1})["candidates"][0]["topo"]
        r = be.asm_mate(ah, "tangent", cyl, end, alignment=al)
        box = next(c for c in r["placement"] if c["obj"] == cb)["bbox_mm"]
        inside = box["min"][0] < 39.0                                     # the pin lies in x 30..40 = in the plate
        warned = [w for w in r.get("warnings", []) if "share" in w]
        seen[al] = (inside, bool(warned))
        if inside:
            assert "1570.796 mm³" in warned[0] and "alignment" in warned[0], r.get("warnings")
        be._resolve(ah)[0].Close(0)                                       # a scratch assembly: discarded
        opened.remove(ah)
    assert all(inside == warned for inside, warned in seen.values()), seen
    assert {inside for inside, _ in seen.values()} == {True, False}, seen    # both sides came up: the test saw both


def _legs_in(warning):
    """[(mm, normal or None)] read from the unequal-chamfer warning: 'is 2.00 mm along the plane (normal [..])'."""
    import re
    rx = r"is (\d+\.\d+) mm along the (?:plane \(normal \[([^\]]*)\]\)|[a-z ]+r=[\d.]+)"
    return [(float(mm), tuple(round(float(c)) for c in n.split(",")) if n else None)
            for mm, n in re.findall(rx, warning)]


def test_unequal_chamfer_names_the_leg_on_each_face_by_the_measured_numbers(be, opened, tmp_path):
    """Protocols 49, 50 (lessons 24, 29): the unequal chamfer's warning was the same for the right and the wrong side.
    Now it states the legs measured on the result. Checked against the faces' sizes: a 2 and 10 chamfer of the plate's
    top edge (x = 40, z = 20) leaves the top face 80 - L wide and the end face 20 - L high; with swap=true the legs
    change places and so does the warning."""
    said = {}
    for swap in (False, True):
        h, _ = _plate(be, opened, tmp_path, name=f"ch{int(swap)}_p53")
        edge = be.select(h, {"kind": "edge", "at": [40, 0, 20], "expect_count": 1})["candidates"][0]["topo"]
        r = be.part_fillet_chamfer(h, "chamfer", [edge], size=2, size2=10, swap=swap)
        top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]["area_mm2"]
        end = be.select(h, {"kind": "face", "normal": [1, 0, 0], "expect_count": 1})["candidates"][0]["area_mm2"]
        on_top, on_end = 80 - top / 40, 20 - end / 40                   # the legs as the faces left them
        w = next(x for x in r["warnings"] if "an unequal chamfer" in x)
        legs = dict((n, mm) for mm, n in _legs_in(w))
        assert abs(legs[(0, 0, 1)] - on_top) < 0.01 and abs(legs[(1, 0, 0)] - on_end) < 0.01, (legs, on_top, on_end, w)
        assert f"size=2) is {on_top:.2f} mm" in w or f"size=2) is {on_end:.2f} mm" in w, w
        said[swap] = round(on_top)
    assert said[False] != said[True], said                                # swap=true really moved the 10 mm leg


def test_unequal_chamfer_that_misses_its_legs_says_what_was_measured(be, opened, tmp_path):
    from kompas_mcp.backends.com_base import cast
    """Protocols 49, 50: size=2, size2=20 on the edge between a 2 mm ring and a cylinder: 2 on the ring and 20 on the
    cylinder is right (+1717.404); swap=true gave +333.847, ok, the same words. Now the right one is described and the
    wrong one says the legs measured (2.00 and 2.69 mm), not the 20 asked."""
    h = be.doc_create("part")["document"]["doc"]
    h = be.doc_save(h, str(tmp_path / "tube_p53.m3d"))["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "ZX", [
        {"id": "ax", "type": "line", "x1": 25, "y1": -80, "x2": 25, "y2": -30, "axis": True},
        {"id": "p", "type": "polyline", "closed": False,
         "points": [[25, -80], [40, -80], [40, -76], [38, -76], [38, -56], [43, -56], [43, -30], [25, -30]]}],
        parametric=False, constraints=[{"type": "coincident", "a": "ax:start", "b": "p.0:start"},
                                       {"type": "coincident", "a": "ax:end", "b": "p.6:end"}])["created"][0]
    be.part_revolve(h, sk)
    out = []
    for swap in (False, True):
        edge = be.select(h, {"kind": "edge", "radius_mm": 13, "at": [38, 0, 76], "expect_count": 1}
                         )["candidates"][0]["topo"]
        r = be.part_fillet_chamfer(h, "chamfer", [edge], size=2, size2=20, swap=swap)
        out.append((round(r["receipt"]["volume_delta_mm3"], 3), " ".join(r["warnings"])))
        d, _ = be._resolve(h)
        cast(be._find_obj(be._top_part(d)[0], r["created"][0]), "IFeature7").Delete()
    (v1, w1), (v2, w2) = out
    assert v1 == 1717.404 and "(size=2) is 2.00 mm along the plane" in w1, out
    assert "(size2: 20) is 20.00 mm along the cylinder" in w1, out
    assert v2 == 333.847 and "asked for legs 2 and 20" in w2 and "2.69 mm" in w2, out


def _table_seen(tmp_path, monkeypatch):
    """The server's material memory over this PC's real GRAPHIC.DNS (the autouse conftest points it away)."""
    from kompas_mcp.materials_seen import SeenMaterials
    monkeypatch.delenv("KOMPAS_MCP_DENSITY_TABLE", raising=False)
    seen = SeenMaterials(tmp_path / "seen.json")
    assert not seen.table().reason, seen.table().reason
    return seen


def _from_table(seen, query):
    hits = [m for m in seen.search(query) if m["source"] == "density_table"]
    assert len(hits) == 1, hits
    return seen.get(hits[0]["material_id"])


def _mass(be, h):
    return be.inspect_model(h, ["mass", "properties"])


def test_material_from_the_density_table_goes_into_the_part_with_its_density(be, opened, tmp_path, monkeypatch):
    """Owner decision Р7: a row of Sys/GRAPHIC.DNS is a material (СЧ18 ГОСТ 1412-85 = 7.2). The model reads back the
    name and the density of the table, the mass is volume x density, and receipt.before says how to go back."""
    seen = _table_seen(tmp_path, monkeypatch)
    item = _from_table(seen, "СЧ18")
    assert item["kompas_name"] == "СЧ18 ГОСТ 1412-85" and item["density_g_cm3"] == 7.2
    h, _ = _plate(be, opened, tmp_path, "plate_p54")
    r = be.material_apply(h, item["kompas_name"], item["density_g_cm3"], item.get("polynom_location", ""))
    assert r["receipt"]["after"]["material"] == "СЧ18 ГОСТ 1412-85" and r["receipt"]["before"]["material"]
    rep = _mass(be, h)
    assert rep["properties"]["material"] == "СЧ18 ГОСТ 1412-85" and abs(rep["mass"]["density_g_cm3"] - 7.2) < 1e-9
    assert abs(rep["mass"]["volume_mm3"] - 80 * 40 * 20) < 0.01
    assert abs(rep["mass"]["mass_kg"] - rep["mass"]["volume_mm3"] * 7.2e-6) < 1e-9, rep["mass"]
    back = r["receipt"]["before"]                       # the way back: the previous material with its density
    be.material_apply(h, back["material"], back["density_g_cm3"], back.get("material_location", ""))
    assert _mass(be, h)["properties"]["material"] == back["material"]


def test_fork_sample_mass_is_volume_times_the_table_density(be, opened, tmp_path, monkeypatch):
    """The sample Вилка (lesson 1): 158 296,45 mm3 x 7.2 (СЧ18) = 1.1397 kg. A copy of the sample gets another
    material and then СЧ18 from the table: the mass is the sample's again."""
    import shutil
    src = TUT / "Азбука_КОМПАС-3D" / "1.Вилка" / "Вилка_результат.m3d"
    if not src.exists():
        pytest.skip("ASCON sample not installed")
    seen = _table_seen(tmp_path, monkeypatch)
    dst = tmp_path / "fork_p54.m3d"
    shutil.copy(src, dst)    # kompas-closed: a new copy; the tutorial file itself is never touched
    h = be.doc_open(str(dst), read_only=False)["document"]["doc"]
    opened.append(h)
    sample = _mass(be, h)["mass"]
    assert abs(sample["volume_mm3"] - 158296.45) < 0.05 and abs(sample["mass_kg"] - 1.1397) < 5e-5, sample
    steel = _from_table(seen, "Сталь 45")
    be.material_apply(h, steel["kompas_name"], steel["density_g_cm3"])
    assert abs(_mass(be, h)["mass"]["mass_kg"] - sample["volume_mm3"] * 7.81e-6) < 1e-6
    cast = _from_table(seen, "СЧ18")
    be.material_apply(h, cast["kompas_name"], cast["density_g_cm3"])
    now = _mass(be, h)
    assert abs(now["mass"]["mass_kg"] - sample["mass_kg"]) < 1e-6 and abs(now["mass"]["mass_kg"] - 1.1397) < 5e-5
    assert now["properties"]["material"] == sample["material"] == cast["kompas_name"]


def test_material_of_an_opened_sample_is_remembered_and_given_to_another_part(be, opened, tmp_path, monkeypatch):
    """The sample Корпус carries «Сталь 10␣␣ГОСТ 1050-2013» 7.82 (ПОЛИНОМ; not in GRAPHIC.DNS). Reading it
    remembers it with source=model, and part_set_properties(material_id) gives it to a new part."""
    import asyncio
    import shutil
    from types import SimpleNamespace

    from kompas_mcp.app import App
    src = TUT / "Азбука_КОМПАС-3D" / "7.Корпус" / "Корпус_результат.m3d"
    if not src.exists():
        pytest.skip("ASCON sample not installed")
    seen = _table_seen(tmp_path, monkeypatch)
    dst = tmp_path / "body_p54.m3d"
    shutil.copy(src, dst)    # kompas-closed: a new copy, KOMPAS opens it after
    sh = be.doc_open(str(dst))["document"]["doc"]
    opened.append(sh)
    rep = _mass(be, sh)
    assert rep["properties"]["material"] == "Сталь 10  ГОСТ 1050-2013" and rep["properties"]["density_g_cm3"] == 7.82
    assert not [m for m in seen.search("Сталь 10  ГОСТ") if m["density_g_cm3"] == 7.82]      # not known yet
    asyncio.run(App.remember_model_material(SimpleNamespace(seen=seen), rep))
    item = seen.get(rep["properties"]["material_id"])
    assert item["source"] == "model" and item["kompas_name"] == "Сталь 10  ГОСТ 1050-2013"
    h, _ = _plate(be, opened, tmp_path, "plate2_p54")
    be.material_apply(h, item["kompas_name"], item["density_g_cm3"], item.get("polynom_location", ""))
    got = _mass(be, h)
    assert got["properties"]["material"] == "Сталь 10  ГОСТ 1050-2013"
    assert abs(got["mass"]["density_g_cm3"] - 7.82) < 1e-9
    assert abs(got["mass"]["mass_kg"] - 64000 * 7.82e-6) < 1e-9


LESSON17 = TUT / "Приемы_работы_в_КОМПАС-3D" / "5.Корпус_с_крышкой" / "Результат"


def _lesson17(be, opened, tmp_path, before, read_only=False):
    """The sample of lesson 17 copied; with before=True put back to the state at step 18 of the lesson (the hole
    Ø3.5 H12 in the Корпус, the stem h12 in the Крышка: the sample is the state after step 30). Returns the
    assembly handle."""
    import shutil
    if not LESSON17.exists():
        pytest.skip("ASCON sample not installed")
    for f in LESSON17.iterdir():
        shutil.copy(f, tmp_path / f.name)       # kompas-closed: new copies of the sample, KOMPAS opens them after

    def sketch(h, name):
        return next(x["obj"] for x in be.inspect_model(h, ["tree"])["tree"] if x["name"] == name)
    if before:
        hk = be.doc_open(str(tmp_path / "Корпус.m3d"), read_only=False)["document"]["doc"]
        be.variables_set(hk, [{"name": "v76", "obj": sketch(hk, "Эскиз:3"), "expr": "3.5"}])
        be.doc_save(hk, str(tmp_path / "Корпус.m3d"))
        hc = be.doc_open(str(tmp_path / "Крышка.m3d"), read_only=False)["document"]["doc"]
        be.variables_set(hc, [{"name": "v36", "obj": sketch(hc, "Эскиз:2"),
                               "tolerance": {"field": "h12", "upper": 0.0, "lower": -0.12}}])
        be.doc_save(hc, str(tmp_path / "Крышка.m3d"))
        for h in (hk, hc):
            be._resolve(h)[0].Close(0)
    h = be.doc_open(str(tmp_path / "Корпус_с_крышкой_Результат.a3d"), read_only=read_only)["document"]["doc"]
    opened.append(h)
    return h


def _recalc_state(be, h):
    """(mode, current recalc, names of the recalcs, «changed») read straight from KOMPAS."""
    d, _ = be._resolve(h)
    r = be.inspect_model(h, ["recalcs"])["recalcs"]
    return r["tolerance_mode"], r["current"], [x["name"] for x in r["recalcs"]], bool(d.Changed)


def test_lesson17_tolerance_recalcs_give_the_limits_and_the_collisions_of_the_user_recalcs(be, opened, tmp_path):
    """Lesson 17 / R3, steps 18, 19, 22-25 (blocker 1): «Пересчёт размеров» through asm_check_collisions(
    tolerance_recalc=…). By the upper / lower limit nothing collides; with «Пользовательский 1» (Корпус — нижний,
    Крышка — верхний) and «2» (the other way round) the Крышка hits the Корпус; the mode and the current recalc are
    put back and the document is not left «changed». The numbers are KOMPAS's own (10.1519 and 6.5805 mm3; the
    9.856 and 6.784 of the earlier pass were a substitution of limit numbers into copies, which leaves the
    untoleranced depth 100 -> 100.435 out)."""
    h = _lesson17(be, opened, tmp_path, before=True)
    mode, cur, names, changed = _recalc_state(be, h)
    assert (mode, cur, changed) == (False, "В середину поля допуска", False)
    assert names == ["По нижнему пределу", "В середину поля допуска", "По верхнему пределу", "Пользовательский: 1",
                     "Пользовательский: 2"]
    assert be.asm_check_collisions(h)["ok"]
    up = be.asm_check_collisions(h, tolerance_recalc="upper")
    t = up["tolerance_recalc"]
    assert up["ok"] and t["kind"] == "system" and t["limit"] == "upper"
    assert t["bbox_mm"]["Корпус"] == pytest.approx([0, 0, 0, 300.65, 200.575, 100.435])
    assert t["bbox_mm"]["Крышка"] == pytest.approx([2.3, 2.3, 85.105, 298.3, 198.3, 99.435])
    assert t["restored"] is True and t["current_was"] == cur
    lo = be.asm_check_collisions(h, tolerance_recalc="lower")
    assert lo["ok"] and lo["tolerance_recalc"]["bbox_mm"]["Корпус"] == pytest.approx([0, 0, 0, 299.35, 199.425, 99.565])
    assert _recalc_state(be, h) == (False, "В середину поля допуска", names, False)       # put back, not «changed»
    u1 = be.asm_check_collisions(h, tolerance_recalc="Пользовательский: 1")
    assert not u1["ok"] and u1["collision_count"] == 1
    assert u1["collisions"][0]["value"] == pytest.approx(10.1519, rel=1e-4)
    assert {u1["collisions"][0]["a"]["name"], u1["collisions"][0]["b"]["name"]} == {"Корпус", "Крышка"}
    assert u1["tolerance_recalc"]["items"] == [{"name": "Корпус", "limit": "lower"},
                                               {"name": "Крышка", "limit": "upper"}]
    u2 = be.asm_check_collisions(h, tolerance_recalc="Пользовательский: 2")
    assert u2["collisions"][0]["value"] == pytest.approx(6.5805, rel=1e-4)
    # the same limits as a dict reuse the recalc of the model instead of adding one
    again = be.asm_check_collisions(h, tolerance_recalc={"Корпус": "lower", "Крышка": "upper"})
    assert again["tolerance_recalc"]["reused"] is True and again["tolerance_recalc"]["recalc"] == "Пользовательский: 1"
    assert again["collisions"][0]["value"] == pytest.approx(10.1519, rel=1e-4) and "receipt" not in again
    assert _recalc_state(be, h) == (False, "В середину поля допуска", names, False)


def test_lesson17_a_recalc_is_made_current_and_the_mode_stays_on(be, opened, tmp_path):
    """Lesson 17 steps 18, 19, 22, 25 (protocol 52: «иначе» / «не получилось» — the check put the mode back):
    part_set_properties(display={recalc}) makes «Пользовательский 1» current and leaves the mode ON; the plain
    collision check then sees the assembly at those limits (step 25); recalc='off' gives the nominal sizes back."""
    h = _lesson17(be, opened, tmp_path, before=True)
    # steps 18, 23, 24 (protocol 56): the recalc made current with the mode left off
    c = be.doc_display(h, recalc_current="upper")["recalc"]
    assert c["tolerance_mode"] is False and c["current"] == "По верхнему пределу", c
    r = be.doc_display(h, recalc="Пользовательский: 1")       # part_set_properties(display=…) of the tool layer
    assert r["recalc"]["tolerance_mode"] is True and r["recalc"]["current"] == "Пользовательский: 1", r
    assert _recalc_state(be, h)[:2] == (True, "Пользовательский: 1")
    hit = be.asm_check_collisions(h)
    assert not hit["ok"] and hit["collisions"][0]["value"] == pytest.approx(10.1519, rel=1e-4), hit
    # protocol 56 (A22): the pair that INTERSECTS at «Пользовательский 1» is not called «touching»
    inter = be.asm_check_collisions(h, min_gap_mm=0.5)
    assert not inter["ok"] and "touching_pairs" not in inter, inter
    be.doc_display(h, recalc="upper")                           # step 27: «Обрабатывать касания» in the mode
    touch = be.asm_check_collisions(h, min_gap_mm=0.5)
    assert touch["ok"] and touch["touching_pairs"] and "Пересчёт размеров» is on" in touch["gap_note"], touch
    be.doc_display(h, recalc="Пользовательский: 1")
    off_r = be.doc_display(h, recalc="off")
    off = off_r["recalc"]
    assert off["tolerance_mode"] is False and be.asm_check_collisions(h)["ok"]
    assert "nominal sizes" in off_r["note"] and "IS at the limits" not in off_r["note"], off_r["note"]   # A16


def test_lesson17_a_new_user_recalc_is_added_once_and_said_so(be, opened, tmp_path):
    """Steps 23, 24: a user recalc made from {component: limit}. KOMPAS has no call that deletes one, so the answer
    carries a receipt that says it; a repeat reuses it. Mode and current recalc go back, «changed» stays on."""
    h = _lesson17(be, opened, tmp_path, before=True)
    _, _, names, _ = _recalc_state(be, h)
    r = be.asm_check_collisions(h, tolerance_recalc={"Корпус": "upper", "Крышка": "upper"})
    t = r["tolerance_recalc"]
    assert t["created"] is True and t["recalc"] == "Пользовательский: 3" and r["ok"]
    assert not r.get("warnings"), r.get("warnings")                       # both components named: nothing to say
    assert r["receipt"]["before"]["recalcs"] == names and r["receipt"]["after"]["recalcs"] == [*names, t["recalc"]]
    assert r["receipt"]["undo_supported"] is False and "deletes a recalc" in r["receipt"]["undo_note"]
    assert _recalc_state(be, h) == (False, "В середину поля допуска", [*names, t["recalc"]], True)
    r2 = be.asm_check_collisions(h, tolerance_recalc={"Крышка": "upper", "Корпус": "upper"})
    assert r2["tolerance_recalc"]["reused"] is True and "receipt" not in r2
    assert _recalc_state(be, h)[2] == [*names, t["recalc"]]
    # protocol 52 (D17b): one component of two was taken silently — the other keeps its nominal sizes, for good
    r3 = be.asm_check_collisions(h, tolerance_recalc={"Корпус": "lower"})
    assert r3["tolerance_recalc"]["created"] is True
    assert any("['Крышка'] keep their nominal sizes" in w for w in r3.get("warnings", [])), r3.get("warnings")
    with pytest.raises(Exception, match="no single component"):
        be.asm_check_collisions(h, tolerance_recalc={"Болт": "upper"})
    with pytest.raises(Exception, match="no recalc"):
        be.asm_check_collisions(h, tolerance_recalc="Пользовательский: 9")
    with pytest.raises(Exception, match="tolerance_recalc window"):
        be.asm_check_collisions(h, tolerance_recalc="upper", min_gap_mm=1.0)


def test_lesson17_after_the_fix_no_collisions_and_a_read_only_copy_is_not_written(be, opened, tmp_path):
    """Step 31: with the hole Ø5 and the stem b12 neither user recalc collides (the sample as it is). A document
    opened read-only is checked at a recalc too (put back), but gets no new recalc: the refusal says so."""
    h = _lesson17(be, opened, tmp_path, before=False)
    for name in ("Пользовательский: 1", "Пользовательский: 2", "upper", "lower"):
        r = be.asm_check_collisions(h, tolerance_recalc=name)
        assert r["ok"], (name, r["collisions"])
    assert _recalc_state(be, h) == (False, "В середину поля допуска", _recalc_state(be, h)[2], False)
    ro = tmp_path / "ro"
    ro.mkdir()
    h2 = _lesson17(be, opened, ro, before=False, read_only=True)
    assert be.asm_check_collisions(h2, tolerance_recalc="lower")["ok"]       # the mode itself works read-only
    with pytest.raises(Exception, match="read-only"):
        be.asm_check_collisions(h2, tolerance_recalc={"Корпус": "lower", "Крышка": "lower"})
    assert _recalc_state(be, h2) == (False, "В середину поля допуска", _recalc_state(be, h2)[2], False)
    assert len(_recalc_state(be, h2)[2]) == 5


def test_lesson17_a_document_saved_in_the_recalc_mode_is_checked_as_it_stands(be, opened, tmp_path):
    """The mode, the current recalc and the user recalcs live in the file: a document that is already in the mode
    answers at its recalc (named in the answer), the mass says so, and min_gap_mm measures it as it stands."""
    h = _lesson17(be, opened, tmp_path, before=True)
    d, _ = be._resolve(h)
    mgr = be._recalc_manager(d)
    rows = be._recalc_rows(mgr)
    mgr.GetRecalc(next(i for i, r in enumerate(rows) if r["name"] == "Пользовательский: 1")).Current = True
    mgr.ToleranceMode = True
    try:
        assert be.inspect_model(h, ["mass"])["mass"]["warning"].startswith("the document is in the recalc mode")
        r = be.asm_check_collisions(h)
        assert r["tolerance_recalc"]["kind"] == "current" and r["tolerance_recalc"]["recalc"] == "Пользовательский: 1"
        assert r["collisions"][0]["value"] == pytest.approx(10.1519, rel=1e-4)
        assert "already in the recalc mode" in r["note"]
        assert mgr.ToleranceMode                                   # stays on: it was the user's
        g = be.asm_check_collisions(h, min_gap_mm=1.0)             # lesson 17 step 27: measured as it stands
        assert "Пользовательский: 1" in g["gap_note"], g
        lo = be.asm_check_collisions(h, tolerance_recalc="lower")   # mode on at entry: back to ON and to recalc 1
        assert lo["ok"] and lo["tolerance_recalc"]["mode_was_on"] is True
        assert mgr.ToleranceMode and str(mgr.CurrentRecalc.Name) == "Пользовательский: 1"
    finally:
        mgr.GetRecalc(1).Current = True
        mgr.ToleranceMode = False


# ---- R3 blockers 2 and 3 (lessons 15, 26-В2, 34/ЮЗГУ; spikes s169, s170) -------------------------------------------


def test_a_refused_fillet_of_several_edges_says_to_split_it(be, opened):
    """Protocol 52 (lesson 1, R2 of the Вилка): one fillet with tangent=true over the lesson's edges came back as
    KOMPAS error 38 with no word, while two operations built the sample's faces. A refused fillet of several edges
    now names the split."""
    from kompas_mcp.errors import KompasMcpError
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 20, "h": 20}])["created"][0]
    be.part_extrude(h, sk, depth=20)
    top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]["topo"]
    two = [c["topo"] for c in be.select(h, {"kind": "edge", "adjacent_to": top})["candidates"][:2]]
    with pytest.raises(KompasMcpError) as e:
        be.part_fillet_chamfer(h, "fillet", two, 25.0)                  # R25 on a 20 mm block: refused
    assert "split it" in e.value.hint, e.value


def test_a_hole_on_default_plane_references_is_built(be, opened):
    """Protocol 52 (lesson 1, V-17): part_hole(ref1='ZX', ref2='ZY') on a top face parallel to XY was refused — first
    with a wrong hint, then (protocol 53, s190) found to be the order of the calls: the references go in before
    OffsetType, and the hole is built 5 from each plane."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -20, "y": -20, "w": 40, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=10)
    top = be.select(h, {"kind": "face", "normal": [0, 0, 1], "expect_count": 1})["candidates"][0]["topo"]
    r = be.part_hole(h, top, ref1="ZX", dist1=5, ref2="ZY", dist2=5, diameter=4, through=True)
    c = r["receipt"]["removed_centroid_mm"]
    assert abs(abs(c[0]) - 5) < 1e-3 and abs(abs(c[1]) - 5) < 1e-3, c


def test_model_points_take_origin_dimensions_a_point_and_a_projection(be, opened):
    """Protocol 52 (lesson 14 «Планка», S-36, 8.32): with model_points a size from 'origin' was «unknown sketch
    reference 'origin'», and a point or a model edge's projection were refused — a window «4 and 4 from the corner»
    and a centre tied to an edge could only be placed by numbers. Now 'origin' is the sketch's own (as without
    model_points); the sizes move the window there, which a cut through shows."""
    h = be.doc_create("part")["document"]["doc"]
    opened.append(h)
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": -18, "w": 67, "h": 18}])["created"][0]
    be.part_extrude(h, sk, depth=2)
    bottom = be.select(h, {"kind": "face", "normal": [0, 0, -1], "expect_count": 1})["candidates"][0]["topo"]
    edge = be.select(h, {"kind": "edge", "at": [33.5, 0, 0], "expect_count": 1})["candidates"][0]["topo"]
    r = be.sketch_create(h, bottom, [
        {"type": "polyline", "id": "w", "closed": True, "points": [[6, -14, 0], [60, -14, 0], [60, -4, 0],
                                                                    [6, -4, 0]]},
        {"type": "point", "id": "c", "x": 33.5, "y": -9, "z": 0},
        {"type": "projection", "id": "pe", "of": edge}],
        dimensions=[{"type": "length", "of": "w.0", "value": 54}, {"type": "length", "of": "w.1", "value": 10},
                    {"type": "horizontal", "a": "origin", "b": "w.3:start", "value": 4},
                    {"type": "vertical", "a": "origin", "b": "w.3:start", "value": 4}],
        model_points=True, parametric=True)
    assert r["sketch"]["ids"][:3] == ["w", "c", "pe"] and r["sketch_axes"]["origin_mm"] == [0, 0, 0], r
    cut = be.part_extrude(h, r["created"][0], op="cut", through=True)
    assert cut["receipt"]["volume_delta_mm3"] == pytest.approx(-54 * 10 * 2, abs=1e-3), cut["receipt"]
    for at in ([4, -4, 0], [58, -14, 2]):          # the window's corners: 4 and 4 from the origin, 54 × 10
        be.select(h, {"kind": "vertex", "at": at, "expect_count": 1})
