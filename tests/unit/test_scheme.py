"""Schemes on a sheet (plan 10-И П7) without KOMPAS: pins text, placement of pins, nets from wires."""
import pytest

from kompas_mcp.scheme import Element, check_pin_name, nets, pins_parse, pins_text, place

R_PINS = {"1": (-8.0, 0.0), "2": (8.0, 0.0)}


def test_pins_text_round_trip():
    t = pins_text({"1": (-8, 0), "A": (2.5, -1.25)})
    assert t == "1:-8,0;A:2.5,-1.25"
    assert pins_parse(t) == {"1": (-8.0, 0.0), "A": (2.5, -1.25)}
    with pytest.raises(ValueError):
        pins_parse("1-8,0")
    with pytest.raises(ValueError):
        check_pin_name("1:2")


@pytest.mark.parametrize(("angle", "mirror", "want"), [(0, False, (108, 50)), (90, False, (100, 58)),
                                                       (180, False, (92, 50)), (90, True, (100, 58))])
def test_place_turns_then_moves(angle, mirror, want):
    assert place((8, 0), 100, 50, angle, mirror, 1.0) == pytest.approx(want)


def test_mirror_flips_y_before_turning():
    assert place((0, 3), 0, 0, 0, True, 2.0) == pytest.approx((0, -6))


def _el(ref, x, y, angle=0.0):
    return Element(ref, "", "R", x, y, angle, {k: place(p, x, y, angle, False, 1.0) for k, p in R_PINS.items()})


def test_two_resistors_in_series_and_a_junction():
    r1, r2, r3 = _el("R1", 100, 100), _el("R2", 140, 100), _el("R3", 120, 80, 90)   # R3 vertical: pins (120,72/88)
    wires = [((108, 100), (132, 100)),          # R1:2 — R2:1
             ((120, 100), (120, 88)),           # a branch from the middle of that wire to R3:2 (a junction)
             ((92, 100), (80, 100))]            # R1:1 to nothing
    n = nets([r1, r2, r3], wires)
    assert n.nets == [["R1:2", "R2:1", "R3:2"]]
    assert n.unconnected == ["R2:2", "R3:1"]
    assert n.single == ["R1:1"] and n.open_ends == [(80, 100)]


def test_crossing_without_an_end_is_not_a_connection():
    a, b = _el("R1", 50, 50), _el("R2", 70, 90, 90)          # R2 vertical: pins (70, 82), (70, 98)
    wires = [((58, 50), (90, 50)), ((70, 82), (70, 30))]     # cross at (70, 50), neither ends there
    n = nets([a, b], wires)
    assert n.nets == [] and sorted(n.single) == ["R1:2", "R2:1"]


def test_two_thousand_wires_in_well_under_a_second():
    import time
    els, wires = [], []
    for k in range(400):                         # 400 resistors in rows, each pin to the next by a 3-wire path
        x, y = 40 + (k % 20) * 30, 40 + (k // 20) * 12
        els.append(_el(f"R{k + 1}", x, y))
        wires += [((x + 8, y), (x + 11, y)), ((x + 11, y), (x + 11, y + 0.0)), ((x + 11, y), (x + 14, y)),
                  ((x + 14, y), (x + 22, y)), ((x + 22, y), (x + 22, y))]
    t0 = time.perf_counter()
    n = nets(els, wires)
    assert time.perf_counter() - t0 < 1.0 and len(wires) == 2000
    assert len(n.nets) == 380                    # in each row of 20 the last pin leads to nothing


def test_a_wire_end_just_short_of_a_pin_joins_it():
    """pass 67 F-B67-4: an end 0.01 mm from a pin (within TOL_MM) is on it — for the nets as for open ends."""
    from kompas_mcp.scheme import Element, nets
    a = Element("VD7", "", "", 0, 0, 0, {"1": (250.0, 150.0)})
    b = Element("VD8", "", "", 0, 0, 0, {"1": (290.0, 150.0)})
    n = nets([a, b], [((250.01, 150.0), (290.0, 150.0))])
    assert n.nets == [["VD7:1", "VD8:1"]] and n.open_ends == [] and n.single == []
