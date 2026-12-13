"""Harness points without KOMPAS (plan 10-И П8, s274)."""
import pytest

from kompas_mcp.ecad.harness import address, check_point_name, to_assembly

RZ = [0.0, 1.0, 0, 0, -1.0, 0.0, 0, 0, 0, 0, 1.0, 0, 100.0, 0.0, 0.0, 1.0]   # 90° about Z, then +100 along X
RX = [1.0, 0, 0, 0, 0, 0.0, 1.0, 0, 0, -1.0, 0.0, 0, 0.0, 50.0, 0.0, 1.0]    # 90° about X, then +50 along Y


def test_a_point_goes_up_the_tree_as_s274_measured():
    assert to_assembly([10, 20, 5], [RZ[:12] + [-60.0, 0.0, 0.0, 1.0]]) == pytest.approx((-80, 10, 5))
    assert to_assembly([10, 20, 5], [RZ, RX]) == pytest.approx((80, 45, 10))
    assert to_assembly([1, 2, 3], []) == (1, 2, 3)


def test_address():
    assert address("XS1", "3") == "XS1:3"
    assert address("", "X1:2") == "X1:2" and address("XS1", "X1:2") == "X1:2"
    assert address("", "3") is None


def test_point_name():
    assert check_point_name(" 1 ") == "1"
    for bad in ("", "  ", "a|b", "a\nb"):
        with pytest.raises(ValueError):
            check_point_name(bad)


def test_from_assembly_inverts_to_assembly():
    from kompas_mcp.ecad.harness import from_assembly
    p = (3.0, -7.0, 11.0)
    assert from_assembly(to_assembly(p, [RZ, RX]), [RZ, RX]) == pytest.approx(p)


def test_route_points():
    from kompas_mcp.ecad.harness import route_points
    where = {"XS1:1": (0.0, 0.0, 0.0), "XS2:1": (10.0, 0.0, 0.0)}
    assert route_points(["XS1:1", [5, 5, 0], "XS2:1"], where) == [(0, 0, 0), (5.0, 5.0, 0.0), (10, 0, 0)]
    for bad, says in ((["XS1:1"], "two ends"), ([[0, 0, 0], "XS2:1"], "starts and ends"),
                      (["XS1:1", "XS2:9"], "no connection point"), (["XS1:1", [1, 2], "XS2:1"], r"route\[1\]"),
                      (["XS1:1", [0, 0, 0], "XS2:1"], "the same")):
        with pytest.raises(ValueError, match=says):
            route_points(bad, where)
    for bad in (["XS1:1", "XS2:1"], ["?:1", "XS2:1"]):
        with pytest.raises(ValueError, match="not one point"):
            route_points(bad, {**where, "?:1": (5.0, 5.0, 5.0)}, ambiguous=["XS1:1"])


def test_connection_table_rows():
    from kompas_mcp.ecad.harness import CONN_COLUMNS, conn_rows, nearest
    where = {"XS1:1": (0.0, 0.0, 0.0), "XS2:1": (10.0, 0.0, 0.0)}
    assert nearest((10.004, 0, 0), where) == "XS2:1" and nearest((5, 0, 0), where) is None
    rows = conn_rows([{"name": "10", "from": "XS1:1", "to": None, "length_mm": 12.6},
                      {"name": "2", "from": "XS1:1", "to": "XS2:1", "length_mm": 70.71}])
    assert rows == [("2", "", "XS1:1, XS2:1", "71", ""), ("10", "", "XS1:1, ?", "13", "")]
    assert conn_rows([{"name": "1", "from": "a", "to": "b", "length_mm": 70.2}])[0][3] == "71"   # never shorter
    assert [t for t, _ in CONN_COLUMNS] == ["Проводник", "Поз.", "Присоединения", "Длина", "Примечание"]
    assert sum(w for _, w in CONN_COLUMNS) == 185 and all(w % 5 == 0 for _, w in CONN_COLUMNS)


def test_one_walk_gives_points_chain_and_wires(monkeypatch):
    """perf fc7fd8b / 70a7636 / 959492b P3: one walk, a file's points read once (stand-in objects)."""
    import os
    from types import SimpleNamespace as NS

    from kompas_mcp.backends import com_harness as ch
    for name in ("cast", "try_cast"):
        monkeypatch.setattr(ch, name, lambda o, *_: o)
    monkeypatch.setattr(ch, "as_list", lambda o: list(o))
    eye = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]

    def coll(items):
        return NS(Count=len(items), Item=lambda i: items[i], Part=lambda i: items[i])

    def comp(mark, file, detail=True, points=(), evs=(), parts=(), off=(0.0, 0.0, 0.0)):
        m = eye[:12] + [*off, 1.0]
        return NS(Marking=mark, Name=mark or file, FileName=file, Detail=detail, Parts=coll(list(parts)),
                  Placement=NS(GetMatrix3D=lambda: m), ConjunctivePoints=coll(list(points)), Evolutions=coll(list(evs)))
    spline = NS(GetVertexCoordinatesArray=lambda: (True, (0.0, 0.0, 0.0, 5.0, 0.0, 0.0), ()))
    ev = NS(OperationResult=1, Edges=[spline], Name="1", GetPathLength=lambda u: 5.0)
    f = os.path.normcase(os.path.abspath("wires.m3d"))
    harness = comp("", "wires.m3d", evs=[ev])
    top = NS(Parts=coll([comp("XS1", "c.m3d", points=[NS(Name="1", X=0.0, Y=0.0, Z=0.0)]),
                         comp("", "sub.a3d", detail=False, parts=[harness], off=(0.0, 0.0, 0.0)),
                         comp("XS2", "c.m3d", points=[NS(Name="1", X=0.0, Y=0.0, Z=0.0)], off=(5.0, 0.0, 0.0))]))
    reads = []
    real = ch.HarnessOps._conj_points
    monkeypatch.setattr(ch.HarnessOps, "_conj_points", staticmethod(lambda o: reads.append(o.FileName) or real(o)))
    scan = ch.HarnessOps()._scan(top, wires=True, file=f)
    assert sorted(reads) == ["c.m3d", "sub.a3d", "wires.m3d"]          # perf 959492b: once per FILE, not instance
    assert len(scan["chains"]) == 1
    assert [r["address"] for r in scan["rows"]] == ["XS1:1", "XS2:1"]
    assert ch.HarnessOps._wires_of(scan) == [{"name": "1", "from": "XS1:1", "to": "XS2:1", "length_mm": 5.0,
                                              "harness": "wires.m3d"}]


def test_harness_vs_scheme():
    from kompas_mcp.review import harness_vs_scheme
    nets = [["XS1:1", "XS2:1"], ["XS1:2", "XS2:2", "DA1:3"]]
    pts = {"XS1:1", "XS2:1", "XS1:2", "XS2:2", "XS3:1"}
    ok = [{"name": "1", "from": "XS1:1", "to": "XS2:1"}, {"name": "2", "from": "XS2:2", "to": "XS1:2"}]
    assert harness_vs_scheme(ok, nets, pts) == []
    bad = [{"name": "1", "from": "XS1:1", "to": "XS2:2"}, {"name": "2", "from": "XS3:1", "to": "XS1:2"},
           {"name": "3", "from": "XS1:1", "to": None}]
    codes = [f["code"] for f in harness_vs_scheme(bad, nets, pts)]
    assert codes == ["HARNESS_WIRE_JOINS_NETS", "HARNESS_WIRE_NOT_IN_SCHEME", "HARNESS_WIRE_END_FREE",
                     "HARNESS_NET_NOT_WIRED", "HARNESS_NET_NOT_WIRED"]
    free = [{"name": "4", "from": "XS1:1", "to": "XS4:1"}]      # XS4:1 drawn on the scheme, in no net
    assert [f["code"] for f in harness_vs_scheme(free, nets, pts, {"XS4:1"})][0] == "HARNESS_WIRE_PIN_NOT_CONNECTED"
    assert [f["code"] for f in harness_vs_scheme(free, nets, pts)][0] == "HARNESS_WIRE_NOT_IN_SCHEME"
    # a net checked only on its pins in the harness: DA1:3 sits on a board
    assert all("DA1:3" not in f.get("pins", []) for f in harness_vs_scheme(ok, nets, pts))


def test_a_connector_with_refdes_matches_its_free_row():
    """pass 67 F-C5: a leader at XS1 «Розетка» matches the «Прочие изделия» row of that name (no designation)."""
    from kompas_mcp.review import is_refdes, position_part_findings
    assert is_refdes("XS1") and not is_refdes("ТСТ.685600.001") and not is_refdes("")
    rows = [{"position": "4", "designation": "", "name": "Розетка кабельная", "section": "Прочие изделия"}]
    ld = [{"text": "4", "points_at": [{"designation": "XS1", "name": "Розетка кабельная"}]}]
    assert position_part_findings(ld, rows) == []


def test_rounded_polyline_lengths_as_kompas_gives_them():
    """s277: 30 + 200 + 30 mm with two right angles at R5 — KOMPAS's path 255.708 mm."""
    import math

    from kompas_mcp.ecad.harness import corner_cuts, polyline_segments
    pts = [(10, 5, 10), (10, 5, 40), (210, 5, 40), (210, 5, 10)]
    segs = polyline_segments(pts, [0, 5, 5, 0])
    assert sum(segs) == pytest.approx(260 - 20 + 5 * math.pi, abs=1e-3)
    assert segs[0] == pytest.approx(25 + 5 * math.pi / 4)
    with pytest.raises(ValueError, match="does not fit"):
        corner_cuts([(0, 0, 0), (0, 0, 4), (10, 0, 4)], 5.0)
