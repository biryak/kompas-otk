"""Plan 09 item 4.1: the closing link by maximum-minimum (dimchain.py), checked against a hand calculation."""
import pytest

from kompas_mcp.dimchain import closing_link


def test_closing_link_matches_the_hand_calculation():
    r = closing_link([{"name": "A1", "nominal": 100, "upper": 0.1, "lower": 0, "dir": 1},
                      {"name": "A2", "nominal": 40, "upper": 0, "lower": -0.1, "dir": -1},
                      {"name": "A3", "nominal": 50, "upper": 0.05, "lower": -0.05, "dir": -1}])
    c = r["closing"]
    # A0 = 100 - 40 - 50 = 10; ES0 = 0.1 - (-0.1) - (-0.05) = 0.25; EI0 = 0 - 0 - 0.05 = -0.05
    assert (c["nominal"], c["upper"], c["lower"]) == (10, 0.25, -0.05)
    assert c["tolerance"] == pytest.approx(0.3) and (c["max"], c["min"]) == (10.25, 9.95)
    assert r["check"].endswith("0.3")


def test_bad_chains_are_refused():
    with pytest.raises(ValueError, match="two links"):
        closing_link([{"nominal": 1, "dir": 1}])
    with pytest.raises(ValueError, match="below"):
        closing_link([{"name": "A", "nominal": 1, "upper": -0.1, "lower": 0.1, "dir": 1}, {"nominal": 1, "dir": -1}])
