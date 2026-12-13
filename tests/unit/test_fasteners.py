"""Plan 09 item 3.2: the fastener audit's logic (fasteners.py); the live joint is in tests/integration/
test_p09_asm_checks.py."""

from kompas_mcp import fasteners as fa
from kompas_mcp.findings_ru import TEXTS


def test_names_of_standard_products():
    assert fa.parse("Болт М12x40 ГОСТ 15589-70") == {"kind": "болт", "d": 12, "pitch": None, "length": 40}
    assert fa.parse("Винт А2.М8-6gx25 ГОСТ 17475-80")["d"] == 8
    assert fa.parse("Шпилька М10x1,25x60 ГОСТ 22032-76")["pitch"] == 1.25
    assert fa.parse("Шайба 12 ГОСТ 6402-70") is None and fa.parse("Болт без размера") is None
    assert fa.is_nut("Гайка М12 ГОСТ 5915-70") and not fa.is_nut("Болт М12x40")


def _f(shank=25):
    return {"name": "Винт М8x25", "d": 8, "shank_mm": shank, "headed": True}


def _h(comp, dia, t0, t1, nut=False):
    return {"component": comp, "diameter": dia, "t0": t0, "t1": t1, "nut": nut}


def test_engagement_and_its_norm():
    holes = [_h("Плита", 9, 0, 10), _h("Основание", 6.647, 10, 26)]
    r = fa.audit(_f(), holes, d1=6.647, pitch=1.25, engage_min_d=1)
    assert r["engagement_mm"] == 15 and r["findings"] == []
    assert [h["kind"] for h in r["holes"]] == ["clearance", "threaded"]
    r = fa.audit(_f(12), holes, d1=6.647, pitch=1.25, engage_min_d=1)
    assert [f["code"] for f in r["findings"]] == ["FASTENER_ENGAGEMENT_SHORT"] and r["engagement_mm"] == 2
    assert fa.audit(_f(12), holes, d1=6.647, pitch=1.25)["findings"] == []      # no norm, no finding


def test_off_its_holes_not_engaged_and_too_small():
    r = fa.audit(_f(), [_h("Плита", 9, 40, 50)], d1=6.647, pitch=1.25)
    assert [f["code"] for f in r["findings"]] == ["FASTENER_NO_HOLE"] and r["holes"][0]["off_shank"]
    r = fa.audit(_f(), [_h("Плита", 9, 0, 10), _h("Основание", 10, 10, 26)], d1=6.647, pitch=1.25)
    assert [f["code"] for f in r["findings"]] == ["FASTENER_NOT_ENGAGED"]
    r = fa.audit(_f(), [_h("Основание", 5, 0, 20)], d1=6.647, pitch=1.25)
    assert "FASTENER_HOLE_TOO_SMALL" in [f["code"] for f in r["findings"]]


def test_bolt_and_nut_protrusion():
    holes = [_h("Плита 1", 9, 0, 10), _h("Плита 2", 9, 10, 20), _h("Гайка М8", 6.647, 20, 26.5, nut=True)]
    r = fa.audit(_f(30), holes, d1=6.647, pitch=1.25, protrusion_min_p=2)
    assert r["protrusion_mm"] == 3.5 and r["findings"] == []
    r = fa.audit(_f(25), holes, d1=6.647, pitch=1.25)
    assert [f["code"] for f in r["findings"]] == ["FASTENER_SHORT_FOR_NUT"]
    r = fa.audit(_f(28), holes, d1=6.647, pitch=1.25, protrusion_min_p=2)
    assert [f["code"] for f in r["findings"]] == ["FASTENER_PROTRUSION_SHORT"]
    for code in ("FASTENER_NO_HOLE", "FASTENER_NOT_ENGAGED", "FASTENER_HOLE_TOO_SMALL", "FASTENER_ENGAGEMENT_SHORT",
                 "FASTENER_SHORT_FOR_NUT", "FASTENER_PROTRUSION_SHORT"):
        assert TEXTS[code][0]
