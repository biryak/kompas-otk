"""protocol 53 (lesson 2 «Вкладыш», K43): an angle size asking the angle on the OTHER side of a line (55 where the
lines' directions make 124.6°) made KOMPAS turn the line over, ok and fully defined. Refused now; a near value or a
moderate turn is not."""
from types import SimpleNamespace

import pytest

from kompas_mcp.backends import com_sketch_constraints
from kompas_mcp.backends.com_sketch_constraints import SketchConstraintOps
from kompas_mcp.errors import KompasMcpError


@pytest.fixture(autouse=True)
def _plain_segments(monkeypatch):
    monkeypatch.setattr(com_sketch_constraints, "_seg_xy", lambda o: (o.X1, o.Y1, o.X2, o.Y2))


def seg(x1, y1, x2, y2):
    return SimpleNamespace(X1=x1, Y1=y1, X2=x2, Y2=y2)


BASE = seg(0, 65, 80, 65)                         # the base line, to the right


def test_the_supplementary_angle_is_refused():
    side = seg(86, 87.5, 76, 73)                  # «down-left»: 124.6° from it to the base by direction
    with pytest.raises(KompasMcpError, match="other side of a line"):
        SketchConstraintOps._check_angle_orientation(side, BASE, {"a": "t.1", "b": "b", "value": 55})


def test_the_drawn_angle_and_a_moderate_turn_pass():
    side = seg(86, 87.5, 76, 73)
    SketchConstraintOps._check_angle_orientation(side, BASE, {"a": "t.1", "b": "b", "value": 125})
    SketchConstraintOps._check_angle_orientation(side, BASE, {"a": "t.1", "b": "b", "value": 100})
