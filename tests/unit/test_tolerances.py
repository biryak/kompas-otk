"""Tolerance fields resolve against a tolerance.db with KOMPAS's schema (built here, no KOMPAS needed)."""

import sqlite3

import pytest

from kompas_mcp import tolerances
from kompas_mcp.errors import KompasMcpError


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "tolerance.db"
    con = sqlite3.connect(p)
    con.execute("create table HoleToleranceClasses (name text, class text)")
    con.execute("create table ShaftToleranceClasses (name text, class text)")
    con.executemany("insert into HoleToleranceClasses values (?, 'prefer')", [("H7",), ("F8",)])
    con.executemany("insert into ShaftToleranceClasses values (?, 'prefer')", [("h6",), ("k6",)])
    for kind, cols in (("hole", "H text, F text"), ("shaft", "h text, k text")):
        for a, b in ((40, 50), (50, 65)):
            con.execute(f"create table {kind}_{a}_{b} (number text, {cols})")
    con.executemany("insert into hole_40_50 values (?,?,?)", [("7", "25;0", "50;25"), ("8", "39;0", "64;25")])
    con.executemany("insert into hole_50_65 values (?,?,?)", [("7", "30;0", "60;30")])
    con.executemany("insert into shaft_40_50 values (?,?,?)", [("6", "0;-16", "18;2")])
    con.commit()
    con.close()
    return p


@pytest.mark.parametrize("field,d,up,lo", [("H7", 50, 0.025, 0.0), ("H7", 50.001, 0.030, 0.0),
                                           ("F8", 45, 0.064, 0.025), ("h6", 40.5, 0.0, -0.016),
                                           ("k6", 50, 0.018, 0.002)])
def test_resolve(db, field, d, up, lo):
    r = tolerances.resolve(field, d, db=db)
    assert (r["upper_mm"], r["lower_mm"]) == pytest.approx((up, lo))


@pytest.mark.parametrize("field,d", [("H6", 50), ("x7", 50), ("H7", 100), ("7H", 50)])
def test_rejects(db, field, d):
    with pytest.raises(KompasMcpError):
        tolerances.resolve(field, d, db=db)
