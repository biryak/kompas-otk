"""The УГО record of the KOMPAS-Электрик base (plan 10-И П7, s272) decoded without KOMPAS and without the base: the
records here are made by struct.pack from invented numbers — no data of the base in the repository."""
import sqlite3
import struct
from contextlib import closing

import pytest

from kompas_mcp.ecad import ugo_ke
from kompas_mcp.ecad.ugo_ke import UgoUnsupported, decode

GUID = bytes(range(16))


def _line(x1, y1, x2, y2, style=1):
    return 1, struct.pack("<ddddi", x1, y1, x2, y2, style)


def _circle(xc, yc, r, style=1):
    return 2, struct.pack("<dddi", xc, yc, r, style)


def _arc(xc, yc, r, a1, a2, d=1, style=1):
    return 3, struct.pack("<5d", xc, yc, r, a1, a2) + b"JUNKJUNK" + struct.pack("<hi", d, style)


def _text(lines, x=0.0, y=0.0, font=b"GOST type A"):
    """lines: [(kind, text, height)]; the 8 orientation points: the first is (x, y)."""
    head = struct.pack("<dd", 3.0, 5.0) + struct.pack("<i", lines[0][0]) + bytes(16) + struct.pack("<i", len(lines))
    body = b""
    for k, (kind, txt, h) in enumerate(lines):
        body += struct.pack("<iiii", kind, 1, 50 + k, 0) + txt.encode("cp1251") + b"\0" + bytes(4) + font + b"\0"
        body += struct.pack("<3d", h, 1.0, 0.0) + struct.pack("<i", 0x1000)
    tail = struct.pack("<dd", x, y) + bytes(ugo_ke.TEXT_TAIL - 16)
    return 4, struct.pack("<i", 99) + head + body + tail


def _blob(pins, recs, count=None):
    b = struct.pack("<i", 4) + GUID + struct.pack("<ii", 0, len(pins))
    for k, (x, y) in enumerate(pins):
        b += struct.pack("<ddi", x, y, 10001 + k)
    b += bytes(16) + struct.pack("<dd", 12.5, -40.0) + b"\0" + struct.pack("<ii", 6, len(recs) if count is None
                                                                             else count)
    for i, (t, body) in enumerate(recs, 1):
        if t == 4:                       # a text: [4][index][0] then its own id first in the body
            b += struct.pack("<ii", 4, i) + b"\0" + body
        else:
            b += struct.pack("<ii", t, i) + b"\0" + body
    return b + b"TAIL-OF-THE-RECORD"


def test_a_capacitor_like_symbol_lines_and_fields():
    u = decode(_blob([(0, 10), (0, 0)], [_line(0, 10, 0, 5.5), _line(-3, 5.5, 3, 5.5), _line(-3, 4.5, 3, 4.5, 2),
                                         _line(0, 4.5, 0, 0), _text([(1, "З1", 2.5)], 7, 7),
                                         _text([(1, "БЦО", 2.5), (1, "ПС", 2.5)])]))
    assert u.guid == GUID.hex() and u.pins == {"1": (0.0, 10.0), "2": (0.0, 0.0)}
    assert [o["type"] for o in u.objects] == ["line"] * 4 and u.fields == 3      # Electric's fields: not drawn
    assert u.objects[2]["style"] == "thin" and u.objects[0] == {"type": "line", "x1": 0.0, "y1": 10.0, "x2": 0.0,
                                                               "y2": 5.5, "style": "main"}


def test_circle_arc_direction_and_a_literal_text():
    u = decode(_blob([(0, 0)], [_circle(5, 5, 2, 4), _arc(0, 4, 2, 270, 90, -1), _arc(1, 1, 3, 0, 90, 1, 7),
                                _text([(0x8000, "G", 3.5)], 4.5, 1.0)]))
    c, a1, a2, t = u.objects
    assert c == {"type": "circle", "xc": 5.0, "yc": 5.0, "r": 2.0, "style": "dashed"}
    assert a1["ccw"] is False and (a1["a1"], a1["a2"]) == (270.0, 90.0) and a2["ccw"] is True
    assert a2["style"] == "thick"
    assert t == {"type": "text", "x": 4.5, "y": 1.0, "text": "G", "height": 3.5}


@pytest.mark.parametrize(("recs", "why"), [
    ([(35, b"\0" * 40)], "kind 35"),
    ([_line(0, 0, 1, 1, 5)], "line style 5"),
    ([_arc(0, 0, 1, 0, 90, 0)], "arc direction 0"),
    ([_text([(0x8000, "W", 3.5)], font=b"Symbol")], "font 'Symbol'"),
    ([_text([(0x8000, "D", 3.5), (0x8001, "Q", 3.5)])], "over 2 lines"),
    ([_text([(0x8000, "x", 3.5)], 1e300, 0)], "no size"),
    ([_circle(0, 0, 0)], "radius"),
])
def test_anything_unknown_refuses_the_whole_symbol(recs, why):
    with pytest.raises(UgoUnsupported, match=why):
        decode(_blob([(0, 0)], [_line(0, 0, 5, 0), *recs]))


def test_an_index_out_of_order_or_a_short_record_is_refused():
    b = _blob([(0, 0)], [_line(0, 0, 5, 0), _line(5, 0, 5, 5)])
    with pytest.raises(UgoUnsupported, match="object 2 is not where"):
        decode(_blob([(0, 0)], [_line(0, 0, 5, 0)], count=3))
    with pytest.raises(UgoUnsupported, match="short"):
        decode(b[:80])
    with pytest.raises(UgoUnsupported, match="version"):
        decode(struct.pack("<i", 5) + b[4:])


def test_search_and_load_by_section_and_name(tmp_path, monkeypatch):
    db = tmp_path / "bdk_SQLite.db"
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("create table BUGO (ID integer, PARENT_ID integer, NAME text)")
        con.execute("create table UGO (ID text, UGO blob, BUGO_ID integer, NAME text)")
        con.executemany("insert into BUGO values (?, ?, ?)", [(3, 0, "Конденсаторы"), (23, 0, "Резисторы")])
        good = _blob([(0, 20), (0, 0)], [_line(0, 20, 0, 0)])
        con.executemany("insert into UGO values (?, ?, ?, ?)", [
            ("a", good, 3, "Постоянный"), ("b", good, 23, "Постоянный"),
            ("c", _blob([(0, 0)], [(35, b"\0" * 40)]), 23, "Варистор")])
    monkeypatch.setenv("KOMPAS_MCP_ELECTRIC_DB", str(db))
    assert ugo_ke.find_db() == db
    r = ugo_ke.search("резист", db)
    assert [c["ugo"] for c in r["candidates"]] == ["Резисторы: Варистор", "Резисторы: Постоянный"]
    assert "kind 35" in r["candidates"][0]["not_drawn"] and r["candidates"][1]["pins"]["1"] == [0.0, 20.0]
    u, full = ugo_ke.load("Резисторы: Постоянный", db)
    assert full == "Резисторы: Постоянный" and u.objects[0]["type"] == "line"
    with pytest.raises(ValueError, match="several sections"):
        ugo_ke.load("Постоянный", db)
    with pytest.raises(ValueError, match="not drawn"):
        ugo_ke.load("Варистор", db)
    with pytest.raises(ValueError, match="not in the"):
        ugo_ke.load("Нет такого", db)
    rows = ugo_ke._rows(db)
    assert ugo_ke._rows(db) is rows                   # read once while the file is the same
