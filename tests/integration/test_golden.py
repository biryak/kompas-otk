"""Golden set, phase 2 (PLAN §11): G1, G2, G4, G5, G6 built only through the server's backend operations (what the
MCP tools call), checked against analytic volumes (±0.05 %), bounding box (±0.01 mm) and mass = volume × density
(±0.01 %, calculated mass only). Tasks and criteria: tests/golden/G*.json. G15 lives in test_import.py.
Each run writes <results_dir()>/<id>.json (golden_out.py: outside the repository): measured vs expected + KOMPAS
mass-calculation settings."""

import json
import math
import os
import sys
from pathlib import Path

import pytest
from golden_out import results_dir

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]
ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "golden"
PI = math.pi
TAN59 = math.tan(math.radians(59))


def spec(gid):
    return json.loads((GOLDEN / f"{gid}.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=31)


@pytest.fixture
def part(be):
    sys.path.insert(0, str(ROOT / "spikes"))
    import _live as L  # noqa: E402
    doc = L.new_part(be.app())
    h = next(x["doc"] for x in be.doc_list()["documents"] if x["active"])
    yield h, doc
    doc.Close(0)


def faces(be, h, **sel):
    return be.select(h, {"kind": "face", **sel})["candidates"]


def face(be, h, **sel):
    return faces(be, h, expect_count=1, **sel)[0]["topo"]


def var_like(be, h, obj, value, tol_capable=None):
    for v in be.variables_list(h, obj)["variables"]:
        if abs(v["value"] - value) < 1e-9 and (tol_capable is None or v["can_have_tolerance"] == tol_capable):
            return v["name"]
    raise AssertionError(f"no variable = {value} in {obj}")


def measure(be, h, doc):
    sys.path.insert(0, str(ROOT / "spikes"))
    import _live as L  # noqa: E402
    rep = be.inspect_model(h, ["mass", "bbox", "tree"])
    try:
        acc = L.cast(L.cast(doc, "IKompasDocument3D").DocumentSettings, "IDocument3DSettings").AccuracyMassProperties
    except Exception:  # noqa: BLE001
        acc = None
    m = rep["mass"]
    return {"volume_mm3": m["volume_mm3"], "mass_kg": m["mass_kg"], "density_g_cm3": m["density_g_cm3"],
            "material": m["material"], "bbox_mm": rep["bbox_mm"]["size"], "tree": [t["name"] for t in rep["tree"]],
            "kompas_settings": {"CalculationMethod": m["calculation_method"], "DensityMode": m["density_mode"],
                                "MassSettingMode": m["mass_setting_mode"],
                                "AccuracyMassProperties": acc}}


def check(gid, got, volume, bbox, extra=None, tag=""):
    s = spec(gid)
    c = s["criteria"]
    res = {"id": gid, "state": tag or "final", "expected": {"volume_mm3": volume, "bbox_mm": bbox},
           "measured": got, "volume_rel_error": (got["volume_mm3"] - volume) / volume,
           "bbox_abs_error_mm": [abs(a - b) for a, b in zip(got["bbox_mm"], bbox, strict=True)],
           "mass_rel_error": (got["mass_kg"] - got["volume_mm3"] * got["density_g_cm3"] * 1e-6) / got["mass_kg"],
           **(extra or {})}
    out = results_dir()
    (out / f"{gid}{'_' + tag if tag else ''}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1),
                                                                encoding="utf-8")
    # calculated (not manual) mass: mass must equal volume x handbook density (checked below)
    assert abs(res["volume_rel_error"]) <= c["volume_rel"], res
    assert max(res["bbox_abs_error_mm"]) <= c["bbox_abs_mm"], res
    assert abs(res["mass_rel_error"]) <= c["mass_rel"], res
    return res


def assert_even(be, h, r_hole, r_pcd, n):
    """hole axes must sit on the PCD every 360/n degrees (a volume check cannot see clustered copies)."""
    centres = set()
    for c in be.select(h, {"kind": "face", "surface_type": "cylinder", "radius_mm": r_hole})["candidates"]:
        (x, y, _), (nx, ny, _) = c["point"], c["normal"]
        for sgn in (1, -1):
            cx, cy = x + sgn * r_hole * nx, y + sgn * r_hole * ny
            if abs(math.hypot(cx, cy) - r_pcd) < 1e-3:
                centres.add(round(math.degrees(math.atan2(cy, cx)) % 360, 3) % 360)
    got = sorted(centres)
    want = sorted(round((got[0] + i * 360 / n) % 360, 3) % 360 for i in range(n)) if got else []
    assert got == pytest.approx(want, abs=1e-2), f"hole axes at {got}, expected every {360 / n}°"


def ring_chamfer(r, c, outer=True):
    """volume of a 45° chamfer c on a circular edge of radius r (Pappus: triangle c²/2 at r ∓ c/3)."""
    return 2 * PI * (r - c / 3 if outer else r + c / 3) * c * c / 2


def drilled(d, depth):
    """blind hole with a 118° point: cylinder + cone."""
    r = d / 2
    return PI * r * r * (depth + r / TAN59 / 3)


# ------------------------------------------------------------------------------------------------ G1
def test_G1_flange(be, part):
    h, doc = part
    p = spec("G1")["params"]
    R, T = p["D"] / 2, p["T"]
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": R}], name="Эск_диск")
    be.part_extrude(h, sk["created"][0], depth=T, name="Диск")
    pl = be.aux_plane(h, base="XY", offset=T, name="Пл_ступица")
    sk = be.sketch_create(h, pl["created"][0], [{"type": "circle", "xc": 0, "yc": 0, "r": p["d_hub"] / 2}],
                          name="Эск_ступица")
    be.part_extrude(h, sk["created"][0], depth=p["h_hub"], name="Ступица")
    bore = be.part_hole(h, face(be, h, surface_type="plane", extreme="max_z"), at=[0, 0],
                        diameter=p["d_bore"], through=True, name="Отв_D50H7")
    assert bore["receipt"]["removed_centroid_mm"][:2] == pytest.approx([0, 0], abs=1e-3)
    dvar = var_like(be, h, bore["created"][0], p["d_bore"], tol_capable=True)
    tol = be.variables_set(h, [{"obj": bore["created"][0], "name": dvar, "tolerance": p["bore_tol"]}])
    assert [tol["tolerances"][0]["tolerance"][k] for k in ("upper_mm", "lower_mm")] == \
        pytest.approx(spec("G1")["expect"]["bore_tolerance_mm"])

    flange_top = next(c["topo"] for c in faces(be, h, surface_type="plane", normal=[0, 0, 1])
                      if abs(c["point"][2] - T) < 1e-6)
    hole = be.part_hole(h, flange_top, at=[p["pcd"] / 2, 0], diameter=p["d_holes"], through=True,
                        name="Отв_D11")
    assert hole["receipt"]["removed_centroid_mm"][:2] == pytest.approx([p["pcd"] / 2, 0], abs=1e-3)
    be.variables_set(h, [{"name": "n_holes", "value": p["n_holes"], "note": "Число крепёжных отверстий"}])
    pat = be.part_pattern(h, "circular", [hole["created"][0]], axis="Z", count=p["n_holes"],
                          name="Отв_крепёжные")
    po = pat["created"][0]
    be.variables_set(h, [{"obj": po, "name": var_like(be, h, po, p["n_holes"]), "expr": "n_holes"}])
    edges = be.select(h, {"kind": "edge", "curve_type": "circle", "radius_mm": R, "expect_count": 2})
    be.part_fillet_chamfer(h, "chamfer", [e["topo"] for e in edges["candidates"]], size=p["chamfer"],
                           name="Фаска_наружн_1x45")

    def vol(n):
        return (PI * R * R * T + PI * (p["d_hub"] / 2) ** 2 * p["h_hub"] - PI * (p["d_bore"] / 2) ** 2 *
                (T + p["h_hub"]) - n * PI * (p["d_holes"] / 2) ** 2 * T - 2 * ring_chamfer(R, p["chamfer"]))
    assert_even(be, h, p["d_holes"] / 2, p["pcd"] / 2, p["n_holes"])
    check("G1", measure(be, h, doc), vol(p["n_holes"]), spec("G1")["expect"]["bbox_mm"], tag="n6",
          extra={"bore_tolerance": tol["tolerances"][0]})
    be.variables_set(h, [{"name": "n_holes", "value": p["n_holes_after"]}])
    assert_even(be, h, p["d_holes"] / 2, p["pcd"] / 2, p["n_holes_after"])
    check("G1", measure(be, h, doc), vol(p["n_holes_after"]), spec("G1")["expect"]["bbox_mm"])


# ------------------------------------------------------------------------------------------------ G2
def keyway_volume(r_shaft, b, t, length):
    """material removed by a rounded key slot cut t deep from the tangent plane of a cylinder (Simpson)."""
    half, flat = b / 2, length - b

    def f(z):
        return (flat + 2 * math.sqrt(max(0.0, half * half - z * z))) * (math.sqrt(r_shaft ** 2 - z * z) -
                                                                         (r_shaft - t))
    n = 20000
    hstep = b / n
    s = f(-half) + f(half) + sum((4 if i % 2 else 2) * f(-half + i * hstep) for i in range(1, n))
    return s * hstep / 3


def test_G2_shaft(be, part):
    h, doc = part
    p = spec("G2")["params"]
    r1, r2, L1, L = p["d1"] / 2, p["d2"] / 2, p["l1"], p["l1"] + p["l2"]
    be.batch(h, [{"op": "sketch", "plane": "XY", "name": "Эск_профиль_вала", "entities": [
                 {"type": "polyline", "points": [[0, 0], [L, 0], [L, r2], [L1, r2], [L1, r1], [0, r1]]}]},
                 {"op": "revolve", "sketch": "$0", "axis": "X", "angle": 360, "name": "Вал"}])
    e1 = be.select(h, {"kind": "edge", "curve_type": "circle", "radius_mm": r1, "extreme": "min_x",
                       "expect_count": 1})["candidates"][0]["topo"]
    e2 = be.select(h, {"kind": "edge", "curve_type": "circle", "radius_mm": r2, "extreme": "max_x",
                       "expect_count": 1})["candidates"][0]["topo"]
    be.part_fillet_chamfer(h, "chamfer", [e1, e2], size=p["chamfer"], name="Фаски_торцов_1x45")
    g = be.sketch_create(h, "XY", [{"type": "rect", "x": p["groove_x"], "y": r1 - p["groove_depth"],
                                    "w": p["groove_w"], "h": p["groove_depth"]}], name="Эск_проточка")
    be.part_revolve(h, g["created"][0], axis="X", op="cut", name="Проточка")
    pl = be.aux_plane(h, base="ZX", offset=r2, name="Пл_шпонка")
    # on an offset ZX plane the sketch x runs along X (spike s12); the slot is symmetric in the other axis
    u0, half, b = p["key_centre_x"], (p["key_l"] - p["key_b"]) / 2, p["key_b"] / 2
    slot = [{"type": "line", "x1": u0 - half, "y1": -b, "x2": u0 + half, "y2": -b},
            {"type": "arc", "xc": u0 + half, "yc": 0, "r": b, "a1": -90, "a2": 90, "ccw": True},
            {"type": "line", "x1": u0 + half, "y1": b, "x2": u0 - half, "y2": b},
            {"type": "arc", "xc": u0 - half, "yc": 0, "r": b, "a1": 90, "a2": 270, "ccw": True}]
    sk = be.sketch_create(h, pl["created"][0], slot, name="Эск_шпоночный_паз")
    key = be.part_extrude(h, sk["created"][0], depth=p["key_t"], op="cut", name="Паз_шпоночный_12x5x50")
    v_key = keyway_volume(r2, p["key_b"], p["key_t"], p["key_l"])
    # the slot's volume is a difference of two ~1e5 mm3 volumes and KOMPAS integrates curved patches
    # approximately -> judge it against the PART's tolerance; a wrong arc direction would be off by ~1000 mm3
    v_total0 = PI * r1 * r1 * L1 + PI * r2 * r2 * p["l2"]
    assert abs(-key["receipt"]["volume_delta_mm3"] - v_key) <= spec("G2")["criteria"]["volume_rel"] * v_total0
    vol = (PI * r1 * r1 * L1 + PI * r2 * r2 * p["l2"] - ring_chamfer(r1, p["chamfer"]) -
           ring_chamfer(r2, p["chamfer"]) - PI * (r1 ** 2 - (r1 - p["groove_depth"]) ** 2) * p["groove_w"] - v_key)
    check("G2", measure(be, h, doc), vol, spec("G2")["expect"]["bbox_mm"], extra={"keyway_mm3": v_key})


# ------------------------------------------------------------------------------------------------ G4
def test_G4_housing(be, part):
    h, doc = part
    p = spec("G4")["params"]
    L, W, H, t = p["L"], p["W"], p["H"], p["wall"]
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -L / 2, "y": -W / 2, "w": L, "h": W}], name="Эск_корпус")
    be.part_extrude(h, sk["created"][0], depth=H, name="Корпус")
    be.part_shell(h, [face(be, h, surface_type="plane", extreme="max_z")], thickness=t, name="Оболочка_3")
    bx, by = p["boss_xy"]
    rb = p["boss_d"] / 2
    pts = [(sx * bx, sy * by) for sx in (-1, 1) for sy in (-1, 1)]
    pl = be.aux_plane(h, base="XY", offset=t, name="Пл_дно")
    sk = be.sketch_create(h, pl["created"][0], [{"type": "circle", "xc": x, "yc": y, "r": rb} for x, y in pts],
                          name="Эск_бобышки")
    be.part_extrude(h, sk["created"][0], depth=H - t, name="Бобышки")
    threads = []
    for x, y in pts:
        top = next(c["topo"] for c in faces(be, h, surface_type="plane", extreme="max_z")
                   if abs(c["area_mm2"] - PI * rb * rb) < 1e-3 and math.hypot(c["point"][0] - x,
                                                                               c["point"][1] - y) <= rb)
        r = be.part_hole(h, top, at=[x, y], depth=p["thread_depth"],
                         thread=p["thread"], name=f"Отв_{p['thread']}")
        assert r["receipt"]["removed_centroid_mm"][:2] == pytest.approx([x, y], abs=1e-3)
        threads.append(r["threads"][0])
    d1 = threads[0]["d1"]
    assert d1 == pytest.approx(spec("G4")["expect"]["thread_minor_d_mm"])
    vert = [e["topo"] for e in be.select(h, {"kind": "edge", "curve_type": "line"})["candidates"]
            if abs(abs(e["start"][0]) - L / 2) < 1e-6 and abs(abs(e["start"][1]) - W / 2) < 1e-6
            and abs(e["length_mm"] - H) < 1e-6]
    assert len(vert) == 4
    be.part_fillet_chamfer(h, "fillet", vert, size=p["fillet"], name="Скругл_R2")
    f = p["fillet"]
    vol = (L * W * H - (L - 2 * t) * (W - 2 * t) * (H - t) + 4 * PI * rb * rb * (H - t)
           - 4 * drilled(d1, p["thread_depth"]) - 4 * (f * f - PI * f * f / 4) * H)
    check("G4", measure(be, h, doc), vol, spec("G4")["expect"]["bbox_mm"], extra={"threads": threads})


# ------------------------------------------------------------------------------------------------ G5
def test_G5_bushing(be, part):
    h, doc = part
    p = spec("G5")["params"]
    R, L = p["D"] / 2, p["L"]
    sk = be.sketch_create(h, "XY", [{"type": "circle", "xc": 0, "yc": 0, "r": R}], name="Эск_втулка")
    be.part_extrude(h, sk["created"][0], depth=L, name="Втулка")
    r = be.part_hole(h, face(be, h, surface_type="plane", extreme="max_z"), at=[0, 0], through=True,
                     thread=p["thread"], name="Отв_резьбовое")
    th = r["threads"][0]
    e = spec("G5")["expect"]
    assert th["designation"] == e["thread_designation"]
    assert th["designation_read_back"].replace(",", ".") == e["thread_designation"]  # KOMPAS shows the locale comma
    assert th["d1"] == pytest.approx(e["thread_minor_d_mm"])
    vol = PI * R * R * L - PI * (th["d1"] / 2) ** 2 * L
    check("G5", measure(be, h, doc), vol, e["bbox_mm"], extra={"thread": th})


# ------------------------------------------------------------------------------------------------ G6
def feature_vars(be, h):
    tree = be.inspect_model(h, ["tree"])["tree"]
    out = {}
    for t in tree:
        if t.get("obj"):
            try:
                out[t["name"]] = {v["name"]: (v["value"], v["expression"])
                                  for v in be.variables_list(h, t["obj"])["variables"]}
            except Exception:  # noqa: BLE001  (origin etc.)
                pass
    return [t["name"] for t in tree], out


def test_G6_cover_diff(be, part):
    h, doc = part
    p = spec("G6")["params"]
    A, T, n = p["A"], p["T"], p["n"]
    be.variables_set(h, [{"name": "T", "value": T, "note": "Толщина крышки"},
                         {"name": "n", "value": n, "note": "Число отверстий"}])
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": -A / 2, "y": -A / 2, "w": A, "h": A}], name="Эск_крышка")
    plate = be.part_extrude(h, sk["created"][0], depth=T, name="Крышка")["created"][0]
    be.variables_set(h, [{"obj": plate, "name": var_like(be, h, plate, T), "expr": "T"}])
    hole = be.part_hole(h, face(be, h, surface_type="plane", extreme="max_z"), at=[p["pcd"] / 2, 0],
                        diameter=p["d"], through=True, name="Отв_D9")["created"][0]
    pat = be.part_pattern(h, "circular", [hole], axis="Z", count=n, name="Отв_массив")["created"][0]
    be.variables_set(h, [{"obj": pat, "name": var_like(be, h, pat, n), "expr": "n"}])
    names0, vars0 = feature_vars(be, h)
    part_vars0 = {v["name"]: v["value"] for v in be.variables_list(h)["variables"]}

    r = be.variables_set(h, [{"name": "T", "value": p["T_after"]}, {"name": "n", "value": p["n_after"]}])
    assert r["changed"] == ["T", "n"]
    names1, vars1 = feature_vars(be, h)
    part_vars1 = {v["name"]: v["value"] for v in be.variables_list(h)["variables"]}
    assert names1 == names0, "the tree must not change"
    assert {k for k in part_vars0 if part_vars0[k] != part_vars1[k]} == {"T", "n"}
    changed = {(f, v) for f in vars0 for v in vars0[f] if vars0[f][v] != vars1.get(f, {}).get(v)}
    # only variables bound to T / n move, and their expressions stay the same
    assert all(vars0[f][v][1] in ("T", "n") for f, v in changed), changed
    assert_even(be, h, p["d"] / 2, p["pcd"] / 2, p["n_after"])
    Ta, na = p["T_after"], p["n_after"]
    vol = A * A * Ta - na * PI * (p["d"] / 2) ** 2 * Ta
    check("G6", measure(be, h, doc), vol, spec("G6")["expect"]["bbox_mm_after"],
          extra={"diff": sorted(f"{f}.{v}" for f, v in changed)})
