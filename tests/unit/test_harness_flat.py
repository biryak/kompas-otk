"""The развёртка of a harness without KOMPAS (plan 10-И П8, Э12): branches from the wires' routes, a tree laid
flat at true lengths."""
import math

import pytest

from kompas_mcp.ecad.harness_flat import label, layout, topology

P = [50.0, 10.0, 0.0]          # the shared route point
W1 = {"name": "1", "points": [[0, 0, 0], P, [80, 30, 0]], "segments": [50.0, 30.0], "ends": ("XS1:1", "XS2:1")}
W2 = {"name": "2", "points": [[0, 5, 0], P, [90, 0, 0]], "segments": [52.0, 40.0], "ends": ("XS1:2", "XS3:1")}


def test_branches_merge_connector_pins_and_shared_points():
    t = topology([W1, W2])
    assert t.nodes == ["XS1", "", "XS2", "XS3"]
    got = {label(t, b): (round(b.length, 3), sorted(b.wires)) for b in t.branches}
    assert got == {"XS1–узел 1": (52.0, ["1", "2"]), "узел 1–XS2": (30.0, ["1"]), "узел 1–XS3": (40.0, ["2"])}


def test_layout_trunk_straight_side_branch_at_45():
    t = topology([dict(W1, segments=[50.0, 29.4]), W2])
    assert [b.drawn for b in t.branches] == [52, 30, 40]
    f = layout(t)
    assert [t.nodes[k] for k in f.trunk] in (["XS1", "", "XS3"], ["XS3", "", "XS1"])
    for b in t.branches:                                  # every branch at its true length
        assert math.dist(f.xy[b.a], f.xy[b.b]) == pytest.approx(b.drawn)
    side = f.xy[2]                                        # XS2 off the trunk at 45°
    hub = f.xy[1]
    assert abs(side[1] - hub[1]) == pytest.approx(30 * math.sqrt(0.5))
    assert f.overlaps == []


def test_a_ring_of_branches_is_refused():
    w3 = {"name": "3", "points": [[80, 30, 0], [90, 0, 0]], "segments": [31.6], "ends": ("XS2:2", "XS3:2")}
    with pytest.raises(ValueError, match="ring"):
        topology([W1, W2, w3])


def test_unread_route_and_jumper():
    with pytest.raises(ValueError, match="not read"):
        topology([{"name": "9", "points": [[0, 0, 0]], "segments": [], "ends": ("XS1:1", None)}])
    j = {"name": "J", "points": [[0, 0, 0], [0, 5, 0]], "segments": [5.0], "ends": ("XS1:1", "XS1:2")}
    assert topology([j]).branches == []


def test_own_route_points_are_no_nodes():
    """pass 67 F-C6: two wires from two pins of XT1 through their own points to shared N, M: one branch XT1–N with
    the length through the own points — not a ring; a wire's length along the развёртка is its branches'."""
    n, m = [50.0, 10.0, 0.0], [80.0, 10.0, 0.0]
    a = {"name": "1", "points": [[0, 0, 0], [10, 5, 0], n, m, [100, 0, 0]], "segments": [11.2, 40.1, 30.0, 22.4],
         "ends": ("XT1:1", "XT2:1")}
    b = {"name": "2", "points": [[0, 5, 0], [10, 15, 0], n, m, [100, 5, 0]], "segments": [11.0, 41.0, 30.0, 21.0],
         "ends": ("XT1:2", "XT2:2")}
    t = topology([a, b])
    got = {label(t, br): (round(br.length, 1), sorted(br.wires)) for br in t.branches}
    assert got == {"XT1–узел 1": (52.0, ["1", "2"]), "узел 1–узел 2": (30.0, ["1", "2"]),
                   "узел 2–XT2": (22.4, ["1", "2"])}
    assert t.wire_mm("1") == t.wire_mm("2") == 52 + 30 + 23
