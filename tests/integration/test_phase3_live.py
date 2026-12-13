"""Live phase 3: documents, export (G12), review (G13), large tree (G14), title block (G16).
Only NEW documents in temp folders are used; every created document is closed."""

import getpass
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest
from golden_out import results_dir

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]
ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "golden"
sys.path.insert(0, str(ROOT / "spikes"))


@pytest.fixture(scope="module")
def be():
    from kompas_mcp.backends.com import ComBackend
    return ComBackend(gen=41)


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv("KOMPAS_MCP_EXPORT_STAGING", str(tmp_path / "_staging"))
    return tmp_path


@pytest.fixture
def closer(be):
    handles: list[str] = []
    yield handles
    for h in handles:
        try:
            be._resolve(h)[0].Close(0)
        except Exception:  # noqa: BLE001
            pass


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def new_part(be, closer, w=100, h=60, t=20, name="Брусок"):
    r = be.doc_create("part")
    hd = r["document"]["doc"]
    closer.append(hd)
    sk = be.sketch_create(hd, "XY", [{"type": "rect", "x": 0, "y": 0, "w": w, "h": h}], name="Эск")
    be.part_extrude(hd, sk["created"][0], depth=t, name=name)
    return hd


def saved(be, closer, hd, path):
    r = be.doc_save(hd, str(path))
    new = r["document"]["doc"]
    if new != hd:
        closer.remove(hd) if hd in closer else None
        closer.append(new)
    return new


# ------------------------------------------------------------------------------------------- documents
def test_doc_create_save_close(be, work, closer):
    from kompas_mcp.errors import KompasMcpError
    hd = new_part(be, closer)
    r = be.doc_save(hd, str(work / "Брусок.m3d"))
    assert r["saved_to"].endswith("Брусок.m3d") and (work / "Брусок.m3d").stat().st_size > 0
    nh = r["document"]["doc"]
    closer.append(nh)
    sk = be.sketch_create(nh, "XY", [{"type": "circle", "xc": 50, "yc": 30, "r": 5}], name="Эск2")
    be.part_extrude(nh, sk["created"][0], depth=5, direction="reverse", name="Бобышка")
    with pytest.raises(KompasMcpError) as e:
        be.doc_close(nh)
    assert e.value.code.value == "CONFIRMATION_REQUIRED"
    # the boss was added, so the saved file must differ: compare contents, not mtime (no 1.1 s wait; aging the
    # file with os.utime made KOMPAS skip the in-place save, live)
    h0 = hashlib.sha256((work / "Брусок.m3d").read_bytes()).hexdigest()
    be.doc_save(nh)                                     # in place
    assert hashlib.sha256((work / "Брусок.m3d").read_bytes()).hexdigest() != h0
    be.doc_close(nh)
    closer.remove(nh)
    assert all(d["doc"] != nh for d in be.doc_list()["documents"])


# ------------------------------------------------------------------------------------------- export 3D
@pytest.mark.parametrize("fmt", ["step214", "step242", "iges", "stl", "png"])
def test_export_3d(be, work, closer, fmt):
    from kompas_mcp import exchange_privacy as xp
    hd = saved(be, closer, new_part(be, closer), work / "Src.m3d")
    src_hash = sha(work / "Src.m3d")
    ext = {"step214": ".stp", "step242": ".stp", "iges": ".igs", "stl": ".stl", "png": ".png"}[fmt]
    out = work / "out"
    out.mkdir()
    r = be.export_one(hd, fmt, str(out / f"Src{ext}"))
    f = Path(r["files"][0]["path"])
    assert f.exists() and f.stat().st_size > 0 and r["source_unchanged"] and sha(work / "Src.m3d") == src_hash
    if fmt in ("step214", "step242", "iges"):
        assert r["verify"]["ok"], r["verify"]
        leaked = xp.leaks(f, [getpass.getuser(), tempfile.gettempdir(), str(work)])
        assert not leaked, f"header still contains {leaked}"
    assert not (work / "_staging").exists() or not any((work / "_staging").rglob("*.*"))


# ------------------------------------------------------------------------------------------- drawing
def drawing(be, closer, work, sheets=2, name="Чертёж"):
    import _live as L  # noqa: E402
    r = be.doc_create("drawing")
    hd = r["document"]["doc"]
    closer.append(hd)
    d = be._resolve(hd)[0]
    kd = L.cast(d, "IKompasDocument")
    for _ in range(sheets - 1):
        kd.LayoutSheets.Add()
    dc = L.cast(L.cast(d, "IKompasDocument2D").ViewsAndLayersManager.Views.ActiveView, "IDrawingContainer")
    ls = dc.LineSegments.Add()
    ls.X1, ls.Y1, ls.X2, ls.Y2, ls.Style = 20, 20, 150, 20, 1
    ls.Update()
    return saved(be, closer, hd, work / f"{name}.cdw")


def test_export_drawing_pdf_svg(be, work, closer):
    hd = drawing(be, closer, work, sheets=2)
    out = work / "out"
    out.mkdir()
    pdf = be.export_one(hd, "pdf", str(out / "Чертёж.pdf"))
    assert pdf["pages"] == 2 == pdf["sheets"]
    svg = be.export_one(hd, "svg", str(out / "Чертёж.svg"))
    assert len(svg["files"]) == 2
    dxf = be.export_one(hd, "dxf", str(out / "Чертёж.dxf"))
    text = Path(dxf["files"][0]["path"]).read_text(encoding="latin-1")
    lines = [ln.strip() for ln in text.splitlines()]
    i = lines.index("$INSUNITS")
    assert lines[i + 2] == "4"                                     # millimetres
    assert any(lines[k] == "LINE" and lines[k + 1:k + 30].count("20.0") >= 2 for k in range(len(lines) - 30))
    assert be._resolve(hd)[0].PathName.endswith(".cdw")             # the document still lives in its .cdw
    dwg = be.export_one(hd, "dwg", str(out / "Чертёж.dwg"))           # s35
    data = Path(dwg["files"][0]["path"]).read_bytes()
    assert data[:6] == b"AC1032" and dwg["dwg_version"] == "AutoCAD 2018" and "units_note" in dwg
    from kompas_mcp.identity import local_identity_hits
    assert local_identity_hits(data) == []
    assert be._resolve(hd)[0].PathName.endswith(".cdw")


# ------------------------------------------------------------------------------------------- G16
def test_G16_title_block(be, work, closer):
    import _live as L  # noqa: E402

    from kompas_mcp.errors import KompasMcpError
    part = saved(be, closer, new_part(be, closer), work / "Плита.m3d")
    be.part_set_properties(part, marking="АБВГ.711141.001", name="Плита опорная")
    be.doc_save(part)
    r = be.doc_create("drawing")
    hd = r["document"]["doc"]
    closer.append(hd)
    d = be._resolve(hd)[0]
    views = L.cast(L.cast(d, "IKompasDocument2D").ViewsAndLayersManager, "IViewsAndLayersManager").Views
    ok = views.AddStandartViews(str(work / "Плита.m3d"), "#Спереди", [1, 3, 5], 80, 180, 1.0, 20, 20)
    assert ok, "AddStandartViews failed"
    hd = saved(be, closer, hd, work / "Плита.cdw")
    with pytest.raises(KompasMcpError) as e:
        be.drw_set_stamp(hd, {"designation": "ЧУЖОЕ.000000.000"})
    assert e.value.code.value == "VALIDATION"
    r = be.drw_set_stamp(hd, {"developer": "Иванов", "checker": "Петров", "organization": "ООО «Пример»",
                              "developer_date": "14.11.26"})
    assert r["associative_drawing"] and r["after"]["developer"] == "Иванов"
    cells = be.stamp_get(hd)["cells"]
    assert cells["2"] == "АБВГ.711141.001" and cells["1"].startswith("Плита опорная")
    shot = be.view_capture(hd, 1200)
    results_dir()
    import base64
    (results_dir() / "G16_drawing.png").write_bytes(base64.b64decode(shot["png_base64"]))
    (results_dir() / "G16.json").write_text(json.dumps({"id": "G16", "cells": cells}, ensure_ascii=False,
                                                            indent=1), encoding="utf-8")


# ------------------------------------------------------------------------------------------- G13
def test_G13_dirty_model_review(be, work, closer):
    import _live as L  # noqa: E402

    from kompas_mcp import review
    doc = L.new_part(be.app())
    hd = next(x["doc"] for x in be.doc_list()["documents"] if x["active"])
    closer.append(hd)
    part = doc.TopPart
    sk = L.sketch_rect(part, L.o3d_planeXOY, 0, 0, 50, 40, "")       # default names, as a human leaves them
    L.extrude(part, sk, 10.0)
    sk2 = L.sketch_circle(part, L.o3d_planeXOY, 25, 20, 5, "")
    L.extrude(part, sk2, 10.0, cut=True)                              # cut away from the material
    part.SetMaterial("Сталь самодельная", 7.8)                        # free-text material
    part.Update()
    v = L.cast(part.AddVariable("H", 10.0, ""), "IVariable7")         # variable without a note
    part.RebuildModel(True)
    rep = be.inspect_model(hd, review.REVIEW_NEEDS)
    fs = review.findings(rep, {"Сталь 45 ГОСТ 1050-2013"})
    codes = {f["code"] for f in fs}
    assert {"DEFAULT_NAMES", "NO_DESIGNATION", "MATERIAL_UNVERIFIED", "VARIABLES_WITHOUT_NOTE"} <= codes, fs
    (results_dir() / "G13.json").write_text(json.dumps({"id": "G13", "findings": fs, "var": v.Name},
                                                            ensure_ascii=False, indent=1), encoding="utf-8")


# ------------------------------------------------------------------------------------------- G14
def test_G14_large_tree_inspect_speed(be, closer):
    import _live as L  # noqa: E402
    doc = L.new_part(be.app())
    hd = next(x["doc"] for x in be.doc_list()["documents"] if x["active"])
    closer.append(hd)
    part = doc.TopPart
    base = L.sketch_rect(part, L.o3d_planeXOY, 0, 0, 1000, 20, "Эск_основание")
    L.extrude(part, base, 5.0, name="Основание")
    d3 = L.cast(doc, "IKompasDocument3D")
    for i in range(149):                                              # 2 + 149*2 = 300 features
        s = L.sketch_circle(part, L.o3d_planeXOY, 3 + i * 6.6, 10, 2, f"Эск_{i}")
        L.extrude(part, s, 3.0, name=f"Штифт_{i}")
    d3.RebuildDocument()
    t0 = time.perf_counter()
    rep = be.inspect_model(hd, ["tree", "errors", "naming", "mass", "bbox", "properties", "variables"])
    dt = time.perf_counter() - t0
    total = rep["tree_total"]
    res = {"id": "G14", "features": total, "inspect_s": round(dt, 3)}
    results_dir()
    (results_dir() / "G14.json").write_text(json.dumps(res), encoding="utf-8")
    assert total >= 300 and dt <= 5.0, res


# ------------------------------------------------------------------------------------------- G12
def test_G12_batch_export(be, work, closer):
    """10 models + 5 drawings (one multi-sheet) -> STEP + PDF; sources unchanged; STEP re-opens ±0.1 %."""
    spec = json.loads((GOLDEN / "G12.json").read_text(encoding="utf-8"))
    models, drawings = [], []
    for i in range(spec["params"]["models"]):
        hd = new_part(be, closer, w=40 + 5 * i, h=30, t=10 + i, name=f"Деталь_{i}")
        models.append(saved(be, closer, hd, work / f"Деталь_{i:02d}.m3d"))
    for i in range(spec["params"]["drawings"]):
        drawings.append(drawing(be, closer, work, sheets=3 if i == 0 else 1, name=f"Чертёж_{i:02d}"))
    hashes = {p: sha(p) for p in work.glob("*.*") if p.suffix in (".m3d", ".cdw")}
    out = work / "export"
    out.mkdir()
    results = []
    for hd in models:
        name = Path(be._resolve(hd)[0].PathName).stem
        results.append(be.export_one(hd, "step214", str(out / f"{name}.stp")))
    for hd in drawings:
        name = Path(be._resolve(hd)[0].PathName).stem
        results.append(be.export_one(hd, "pdf", str(out / f"{name}.pdf")))
        results.append(be.export_one(hd, "dxf", str(out / f"{name}.dxf")))
    assert all(sha(p) == h for p, h in hashes.items()), "a source file changed"
    steps = [r for r in results if r["format"] == "step214"]
    assert len(steps) == 10 and all(r["verify"]["ok"] for r in steps)
    dxfs = [r for r in results if r["format"] == "dxf"]
    assert len(dxfs) == 5 and all(r["files"][0]["size_bytes"] > 0 for r in dxfs)
    pdfs = [r for r in results if r["format"] == "pdf"]
    assert len(pdfs) == 5 and pdfs[0]["pages"] == 3 and all(r["pages"] == r["sheets"] for r in pdfs)
    (results_dir() / "G12.json").write_text(json.dumps(
        {"id": "G12", "files": len(results), "max_step_rel_error": max(abs(r["verify"]["rel_error"]) for r in steps),
         "pdf_pages": [r["pages"] for r in pdfs], "sources_unchanged": True, "dxf_files": len(dxfs),
         "dxf_units": "mm ($INSUNITS 4, fixed from 1)"},
        ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.rmtree(out, ignore_errors=True)
    assert math.isfinite(len(results))
