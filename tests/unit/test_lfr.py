"""The catalogue of a KOMPAS fragment library (.lfr, plan 10-И П7, s273) without KOMPAS: records made here."""
import pytest

from kompas_mcp import lfr


def _rec(parent, kind, name):
    raw = name.encode("cp1251")
    return b"\x06\x01" + parent.to_bytes(2, "little") + bytes([kind]) + b"\x01" + len(raw).to_bytes(2, "little") + raw


def _lib():
    return (b"KF2\0 body of the fragments \x06\x01" + b"\0" * 40
            + _rec(0, 4, "Элементы") + b"\x01\x05\0\0" + _rec(502, 1, "Comments file") + b"\0" * 9
            + _rec(502, 8, "Амперметр") + b"\0" * 30
            + _rec(502, 4, "Контакты") + _rec(512, 1, "Comments file")
            + _rec(512, 8, "Замкнутый") + _rec(512, 8, "Разомкнутый")
            + _rec(0, 8, "Сам по себе") + _rec(777, 8, "Без папки"))


def test_folders_and_fragments_by_path():
    es = lfr.catalogue(_lib())
    assert [(e.path, e.kind) for e in es] == [
        ("Элементы", 4), ("Элементы|Амперметр", 8), ("Элементы|Контакты", 4), ("Элементы|Контакты|Замкнутый", 8),
        ("Элементы|Контакты|Разомкнутый", 8), ("Сам по себе", 8)]          # an unknown parent is left out


def test_resolve_and_search_in_a_libs_folder(tmp_path, monkeypatch):
    (tmp_path / "MY.LFR").write_bytes(_lib())
    monkeypatch.setenv("KOMPAS_MCP_LIBS", str(tmp_path))
    p, inner = lfr.resolve("my.lfr| Элементы |Контакты|Замкнутый")
    assert p == tmp_path / "MY.LFR" and inner == "Элементы|Контакты|Замкнутый"
    with pytest.raises(ValueError, match="the same name"):
        lfr.resolve("MY.LFR|Замкнутый")
    with pytest.raises(ValueError, match="not among"):
        lfr.resolve("OTHER.LFR|Элементы|Амперметр")
    with pytest.raises(ValueError, match="«<library>.lfr"):
        lfr.resolve("MY.LFR")
    r = lfr.search("контакты")
    assert r["candidates"] == ["MY.LFR|Элементы|Контакты|Замкнутый", "MY.LFR|Элементы|Контакты|Разомкнутый"]


def test_the_catalogue_is_read_once_per_file_version(tmp_path, monkeypatch):
    p = tmp_path / "MY.LFR"
    p.write_bytes(_lib())
    calls = []
    real = lfr.catalogue
    monkeypatch.setattr(lfr, "catalogue", lambda data: calls.append(1) or real(data))
    first = lfr.catalogue_of(p)
    assert lfr.catalogue_of(p) == first and len(calls) == 1
    import os
    os.utime(p, (1, 1))
    lfr.catalogue_of(p)
    assert len(calls) == 2
