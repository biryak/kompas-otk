"""STEP/IGES source units and staging (no KOMPAS needed)."""

import pytest

from kompas_mcp import importer

STEP_MM = "#9=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));\n"
STEP_M = "#9 = ( LENGTH_UNIT ( ) NAMED_UNIT ( * ) SI_UNIT ( $, .METRE. ) );\n"
STEP_INCH = ("#20=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));\n"
             "#21=DIMENSIONAL_EXPONENTS(1.,0.,0.,0.,0.,0.,0.);"
             "\n#22=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),#20);\n"
             "#9=( CONVERSION_BASED_UNIT('INCH',#22) LENGTH_UNIT() NAMED_UNIT(#21) );\n")


@pytest.mark.parametrize("text,unit,mm", [(STEP_MM, "mm", 1.0), (STEP_M, "m", 1000.0)])
def test_step_si(text, unit, mm):
    assert importer.step_units(text) == [{"unit": unit, "mm_per_unit": mm}]


def test_step_inch_ignores_the_conversion_base():
    # the mm unit that INCH is defined through is a LENGTH_UNIT too, but not the file's unit
    assert importer.step_units(STEP_INCH) == [{"unit": "inch", "mm_per_unit": 25.4}]


def _iges(global_params: str) -> str:
    lines = [f"{'':72}S      1"]
    for i in range(0, len(global_params), 72):
        lines.append(f"{global_params[i:i + 72]:72}G{i // 72 + 1:7d}")
    return "\n".join(lines) + "\n"


KOMPAS_G = ("1H,,1H;,7H Деталь,8Hpart.igs,0H,3H1.0,32,38,6,308,15,7Hunknown,1,{flag},{name},1000,1,"
            "16H-17741013:141942,1E-6,50000,4Huser,7Hunknown,0,0,13H261113:141942;")


@pytest.mark.parametrize("flag,name,unit", [(2, "2HMM", "mm"), (1, "4HINCH", "inch"), (3, "2HIN", "inch"),
                                            (6, "1HM", "m")])
def test_iges_units(flag, name, unit):
    assert importer.iges_units(_iges(KOMPAS_G.format(flag=flag, name=name)))[0]["unit"] == unit


def test_iges_custom_delimiters():
    g = "1H//1H#/5Hx,y;z/8Hpart.igs/0H/3H1.0/32/38/6/308/15/7Hunknown/1/1/4HINCH/1000#"
    assert importer.iges_units(_iges(g)) == [{"unit": "inch", "mm_per_unit": 25.4}]


def test_stage_copies_and_never_touches_source(tmp_path, monkeypatch):
    src = tmp_path / "src" / "box.STP"
    src.parent.mkdir()
    src.write_text(STEP_MM)
    monkeypatch.setenv("KOMPAS_MCP_IMPORT_DIR", str(tmp_path / "staging"))
    staged = importer.stage(src)
    assert staged.read_text() == STEP_MM and staged.parent.parent == tmp_path / "staging"
    assert sorted(p.name for p in src.parent.iterdir()) == ["box.STP"]
    assert importer.kind_of(src) == "step" and importer.kind_of("a.m3d") is None


def test_fake_backend_reports_units(tmp_path):
    from kompas_mcp.backends.fake import FakeBackend
    p = tmp_path / "x.step"
    p.write_text(STEP_INCH)
    r = FakeBackend(gen=1).doc_open(str(p))
    assert r["import"]["format"] == "step"
    assert r["import"]["source_units"] == [{"unit": "inch", "mm_per_unit": 25.4}]
