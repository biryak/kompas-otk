"""Thread designations resolve against a thread.db with KOMPAS's schema (built here, no KOMPAS needed)."""

import sqlite3

import pytest

from kompas_mcp import threads
from kompas_mcp.errors import KompasMcpError


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "thread.db"
    con = sqlite3.connect(p)
    con.execute("create table description (n smallint, displayname text, koeff real, cone real, tablename text "
                "primary key, note integer default 0)")
    con.executemany("insert into description values (?,?,?,?,?,0)", [
        (1, "Метрическая резьба с крупным шагом ГОСТ 24705-2004", 1.08, 0, "cil0_24705-2004 coarse"),
        (3, "Метрическая резьба ГОСТ 24705-2004 (ISO 724:1993)", 1.08, 0, "cil1_24705-2004"),
        (6, "Резьба трубная цилиндрическая ГОСТ 6357-81", 1.28, 0, "cil2_6357-81")])
    con.execute('create table "cil0_24705-2004 coarse" (d real, p real, d1 real, row smallint, title text)')
    con.execute('create table "cil1_24705-2004" (d real, p real, d1 real, row smallint, title text)')
    con.execute('create table "cil2_6357-81" (d real, p real, d1 real, row smallint, title text)')
    con.executemany('insert into "cil0_24705-2004 coarse" values (?,?,?,1,?)',
                    [(8, 1.25, 6.647, "M8"), (20, 2.5, 17.294, "M20")])
    con.executemany('insert into "cil1_24705-2004" values (?,?,?,1,?)',
                    [(8, 1.25, 6.647, "M8"), (8, 1.0, 6.917, "M8x1"), (20, 2.5, 17.294, "M20"),
                     (20, 1.5, 18.376, "M20x1.5")])
    con.execute('insert into "cil2_6357-81" values (33.249, 2.309, 30.291, 1, \'G1\')')
    con.commit()
    con.close()
    return p


@pytest.mark.parametrize("text,title,p", [("M8", "M8", 1.25), ("м8", "M8", 1.25), ("M20x1.5", "M20x1.5", 1.5),
                                          ("М20×1,5", "M20x1.5", 1.5), ("M8x1.25", "M8", 1.25)])
def test_metric(db, text, title, p):
    r = threads.resolve(text, db=db)
    assert (r["designation"], r["p"], r["table"]) == (title, p, threads.METRIC)


def test_other_standard_by_title(db):
    r = threads.resolve("G1", "cil2_6357-81", db=db)
    assert r["d"] == pytest.approx(33.249) and r["standard"].startswith("Резьба трубная")


def test_unknown_pitch_lists_available(db):
    with pytest.raises(KompasMcpError) as e:
        threads.resolve("M8x0.3", db=db)
    assert "M8x1" in e.value.hint


def test_unknown_standard(db):
    with pytest.raises(KompasMcpError) as e:
        threads.resolve("M8", "nope", db=db)
    assert "cil1_24705-2004" in e.value.hint


def test_env_override(db, monkeypatch):
    monkeypatch.setenv("KOMPAS_MCP_THREAD_DB", str(db))
    assert threads.find_db() == db
