"""export: pre-release check and transfer manifest (engineer lifecycle review, item 3) — with a stubbed backend."""

import asyncio
import json
import zipfile

from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor


def _server(tmp_path, docs, review_errors=()):
    server = build_server(Policy(roots=(str(tmp_path),)), Supervisor(backend="fake"))
    app = server.kompas_app

    async def fake_call(name, args=None, **kw):
        if name == "doc_list":
            return {"documents": docs}
        if name == "inspect_model":
            if "review" in args["sections"]:
                return {"type": "drawing", "views": [], "review": {"findings": list(review_errors)}}
            return {"properties": {"marking": "АБВГ.711141.001", "name": "Плита"}, "tree": [], "errors": []}
        if name == "export_one":
            p = args["out_path"]
            with open(p, "wb") as f:
                f.write(b"data")
            return {"files": [{"path": p, "size_bytes": 4}]}
        if name == "stamp_get":
            return {"cells": {"1": "Плита", "2": "АБВГ.711141.001"}}
        raise AssertionError(name)
    app.call = fake_call
    return server, app


async def _export(server, app, **kw):
    async with Client(server) as c:
        r = await c.call_tool("export", kw)
        return json.loads(r.content[0].text)


def test_release_check_refuses_with_the_list(tmp_path):
    g = Supervisor(backend="fake").gen
    docs = [{"doc": f"doc:{g}:0a1b2c3d", "name": "Чертёж", "type": "drawing", "path": str(tmp_path / "d.cdw"),
             "changed": True}]
    server, app = _server(tmp_path, docs, [{"severity": "error", "code": "DIM_TEXT_OVERRIDDEN", "message": "m"}])
    docs[0]["doc"] = f"doc:{app.sup.gen}:0a1b2c3d"
    res = asyncio.run(_export(server, app, sources=[docs[0]["doc"]], formats=["pdf"], out_dir=str(tmp_path),
                              release_check=True, wait_s=10))
    # the check is the first job step: nothing is exported, the job carries the list
    assert res["status"] == "failed" and res["results"][0]["format"] == "release_check"
    err = res["results"][0]["error"]
    assert err["code"] == "CONFIRMATION_REQUIRED" and res["results"][1]["error"]["message"].startswith("skipped")
    probs = err["details"]["problems"]
    assert {p.get("code") for p in probs} >= {"DIM_TEXT_OVERRIDDEN"} and any("unsaved" in p["problem"] for p in probs)


def test_manifest_lists_files_with_sha256(tmp_path):
    docs = [{"doc": "x", "name": "Плита", "type": "part", "path": str(tmp_path / "p.m3d"), "changed": False}]
    server, app = _server(tmp_path, docs)
    docs[0]["doc"] = f"doc:{app.sup.gen}:0a1b2c3d"
    res = asyncio.run(_export(server, app, sources=[docs[0]["doc"]], formats=["step214"], out_dir=str(tmp_path),
                              manifest=True, verify=False, wait_s=10))
    assert res["status"] == "done" and res["manifest"]["files"] == 1
    with zipfile.ZipFile(res["manifest"]["path"]) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    import hashlib
    assert hashlib.sha256(b"data").hexdigest() in sheet and "АБВГ.711141.001" in sheet


def test_names_by_designation(tmp_path):
    docs = [{"doc": "x", "name": "Деталь", "type": "part", "path": str(tmp_path / "p.m3d"), "changed": False}]
    server, app = _server(tmp_path, docs)
    docs[0]["doc"] = f"doc:{app.sup.gen}:0a1b2c3d"
    res = asyncio.run(_export(server, app, sources=[docs[0]["doc"]], formats=["step214"], out_dir=str(tmp_path),
                              name_by="designation", verify=False, wait_s=10))
    assert res["status"] == "done"
    assert (tmp_path / "АБВГ.711141.001 Плита.stp").is_file() or any(
        p.name.startswith("АБВГ.711141.001 Плита") for p in tmp_path.iterdir())


def test_file_names_win_over_the_document_name(tmp_path):
    """Г7 / И6: a name wrapped onto the title block's second line is cut at the break — file_names says it whole."""
    docs = [{"doc": "x", "name": "Деталь", "type": "part", "path": str(tmp_path / "p.m3d"), "changed": False}]
    server, app = _server(tmp_path, docs)
    docs[0]["doc"] = f"doc:{app.sup.gen}:0a1b2c3d"
    res = asyncio.run(_export(server, app, sources=[docs[0]["doc"]], formats=["step214"], out_dir=str(tmp_path),
                              file_names={docs[0]["doc"]: "Корпус редуктора цилиндрического"}, verify=False,
                              wait_s=10))
    assert res["status"] == "done"
    assert any(p.name.startswith("Корпус редуктора цилиндрического") for p in tmp_path.iterdir())
    bad = asyncio.run(_export(server, app, sources=[docs[0]["doc"]], formats=["step214"], out_dir=str(tmp_path),
                              file_names={"doc:0:ffffffff": "x"}, verify=False, wait_s=10))
    assert "not among sources" in str(bad), bad
