"""Plan 09 F30-2 (pass 82): the collision report. KOMPAS answered a whole body's volume for pairs where a copied
surface of one component crosses the other's solid — the server marks those value_impossible; they are not
intersections and go to `suspected`, so `ok` stays true and the note says what to look at."""
from kompas_mcp.backends.com_asm_check import _split_impossible
from kompas_mcp.backends.com_asm_edit import stale_mass_reason


def _c(**kw):
    return {"type": "intersection", "value": 10.0, **kw}


def test_impossible_volumes_are_not_intersections():
    real = _c()
    impossible = _c(value=23701.918, value_impossible=True, box_overlap_mm3=0.5)
    got_real, got_suspected = _split_impossible([real, impossible])
    assert got_real == [real] and got_suspected == [impossible]


def test_a_report_without_impossible_volumes_keeps_everything():
    real = [_c(), _c(value=3.5)]
    got_real, got_suspected = _split_impossible(real)
    assert got_real == real and got_suspected == []
    assert _split_impossible([]) == ([], [])


# ---- pass 85: why a replaced component's mass did not follow its volume
def test_the_stale_mass_reason_names_the_manual_mode_as_a_fact():
    text = stale_mass_reason(1, "")
    assert "set by hand" in text and "MassSettingMode 1" in text


def test_the_stale_mass_reason_does_not_claim_the_file_has_no_material():
    text = stale_mass_reason(0, "Без указания")
    assert "keeps a mass KOMPAS does not recount" in text and "catalogue" in text
    assert "the new file has no material" not in text
    assert "source of truth" in text                  # the component shows none: the file is to be checked


def test_the_stale_mass_reason_with_a_material_says_nothing_about_material():
    text = stale_mass_reason(0, "Сталь 20 ГОСТ 1050-2013")
    assert "catalogue" in text and "no material" not in text and "source of truth" not in text
