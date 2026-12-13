"""Phase 4 without KOMPAS: enterprise redaction round-trip, confirmation flows, tool budget."""

import asyncio

import pytest
from mcp.client import Client

from kompas_mcp.policy import Policy
from kompas_mcp.redact import Redactor
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor


def test_redactor_masks_people_designations_paths_and_restores_them():
    r = Redactor(enabled=True)
    resp = {"properties": {"marking": "АБВГ.711141.001", "name": "Плита"},
            "after": {"developer": "Иванов", "organization": "ООО Пример"}, "cells": {"2": "АБВГ.711141.001",
                                                                                     "110": "Иванов", "6": "1:1"},
            "files": [{"path": r"C:\Users\ivanov\CAD\Плита.stp"}], "saved_to": r"C:\Users\ivanov\CAD\Плита.m3d"}
    out = r.redact(resp)
    flat = str(out)
    assert "Иванов" not in flat and "АБВГ" not in flat and "ivanov" not in flat
    assert out["properties"]["name"] == "Плита" and out["cells"]["6"] == "1:1"  # not personal: kept
    assert out["cells"]["2"] == out["properties"]["marking"]                   # same value -> same token
    back = r.unredact({"cells": {"developer": out["after"]["developer"]}, "path": out["saved_to"]})
    assert back == {"cells": {"developer": "Иванов"}, "path": r"C:\Users\ivanov\CAD\Плита.m3d"}


def _call(policy, name, args):
    server = build_server(policy, Supervisor(backend="fake"))

    async def main():
        async with Client(server) as c:
            docs = (await c.call_tool("doc_list", {})).structured_content["documents"]
            args2 = {k: (docs[0]["doc"] if v == "$doc" else v) for k, v in args.items()}
            return (await c.call_tool(name, args2)).structured_content
    return asyncio.run(main())


def test_require_human_confirm_blocks_delete():
    p = Policy(roots=(r"C:\fake",), require_human_confirm=True)
    r = _call(p, "feature_edit", {"doc": "$doc", "obj": "obj:1:abcd1234:eyJ4IjoxfQ", "delete": True})
    assert r["error"]["code"] == "CONFIRMATION_REQUIRED"


def test_delete_cannot_be_combined_with_rename():
    r = _call(Policy(roots=(r"C:\fake",)), "feature_edit",
              {"doc": "$doc", "obj": "obj:1:abcd1234:eyJ4IjoxfQ", "delete": True, "rename": "X"})
    assert r["error"]["code"] == "VALIDATION"


def test_tool_budget():
    server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))

    async def main():
        async with Client(server) as c:
            return [t.name for t in (await c.list_tools()).tools]
    names = asyncio.run(main())
    # MVP 26 + material_pick + v1: assemblies 4, embodiment, drawings 6, spec + v1.5: asm_edit, part_sweep_loft
    # (camera, measure and feature parameters went into view_capture / inspect_check / feature_edit) + v1.6:
    # drw_view_edit (drawing reading went into inspect_model, sketch parametrics into sketch_create),
    # part_thread_rib_draft, spec_edit, part_body (aux axes/points went into aux_plane), project_check +
    # plan 09 Л.2: part_sheet_metal (the customer chose a tool of its own, 24.11.2026) + П.29: drw_draw (2D geometry
    # and text on a sheet, the customer's choice 26.11.2026)
    # plan 11 G-4: drw_add_base and drw_add_geom_tolerance (the semantic datum / tolerance frame, 12.12.2026)
    assert len(names) <= 50, names
    ro = build_server(Policy(roots=(r"C:\fake",), profile="read-only"), Supervisor(backend="fake"))

    async def main_ro():
        async with Client(ro) as c:
            return {t.name for t in (await c.list_tools()).tools}
    assert asyncio.run(main_ro()) == {"kompas_status", "doc_list", "doc_open", "job_status", "inspect_model",
                                      "select", "selection_get", "view_capture"}


def test_diag_bundle_masks_identity(tmp_path, monkeypatch):
    import json as _json
    import zipfile

    from kompas_mcp import diag
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("USERPROFILE", r"C:\Users\ivanov")
    monkeypatch.setenv("USERNAME", "ivanov")
    monkeypatch.setenv("COMPUTERNAME", "WS-KB-017")
    audit = tmp_path / "audit"
    audit.mkdir()
    monkeypatch.setenv("KOMPAS_MCP_AUDIT_DIR", str(audit))
    (audit / "audit-20261114.jsonl").write_text(_json.dumps(
        {"method": "drw_set_stamp", "params": {"cells": {"developer": "Иванов"}},
         "result": {"saved_to": r"C:\Users\ivanov\CAD\x.cdw", "marking": "АБВГ.711141.001"}},
        ensure_ascii=False) + "\n", encoding="utf-8")
    logs = tmp_path / "local" / "kompas-mcp" / "logs"
    logs.mkdir(parents=True)
    (logs / "server.log").write_text(r"opened C:\Users\ivanov\CAD\x.m3d on WS-KB-017 by ivanov" + "\n",
                                     encoding="utf-8")
    out = diag.collect(tmp_path / "d.zip")
    with zipfile.ZipFile(out) as z:
        blob = "".join(z.read(n).decode("utf-8") for n in z.namelist())
    for secret in ("ivanov", "WS-KB-017", "Иванов", "АБВГ"):
        assert secret.lower() not in blob.lower(), secret
    assert "<USERPROFILE>" in blob and "<HOST>" in blob


def test_packaged_tlb_fingerprints_match_contract_snapshots():
    import json as _json
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    packaged = _json.loads((root / "src" / "kompas_mcp" / "data" / "tested_tlb.json").read_text(encoding="utf-8"))
    snaps = {p.stem: _json.loads(p.read_text(encoding="utf-8"))["tlb_fingerprint"]
             for p in (root / "tests" / "contracts").glob("v*.json")}
    if not snaps:
        pytest.skip("no TLB snapshots in tests/contracts")
    assert packaged == snaps, "regenerate src/kompas_mcp/data/tested_tlb.json from tests/contracts"


def test_no_personal_paths_in_tracked_files():
    """The repository is public: no user-profile paths of a real machine in tracked text files."""
    import re
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.split()
    allowed = {"me", "ivanov", "user", "name", "public", "default", "<user>", "guest", "петров", "иванов"}
    pat = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+([^\\/\"'\s<>%`]+)", re.IGNORECASE)
    bad = []
    for f in files:
        p = root / f
        if p.suffix.lower() in (".png", ".lock", ".dll", ".exe") or not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for m in pat.finditer(text):
            if m.group(1).lower() not in allowed:
                bad.append(f"{f}: …{m.group(0)}")
    assert not bad, "personal paths in tracked files:\n" + "\n".join(bad[:20])


def test_xlsx_lite_roundtrip(tmp_path):
    import zipfile

    from kompas_mcp.xlsx_lite import write_xlsx
    p = write_xlsx(tmp_path / "bom.xlsx", ["Раздел", "Обозначение", "Кол."],
                   [["Детали", "АБВГ.711141.001 <&>", 2], ["Детали", "", 1.5]], sheet_name="Состав")
    with zipfile.ZipFile(p) as z:
        names = set(z.namelist())
        sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
        wb = z.read("xl/workbook.xml").decode("utf-8")
    assert {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/styles.xml"} <= names
    assert "АБВГ.711141.001 &lt;&amp;&gt;" in sheet and "<v>2</v>" in sheet and "<v>1.5</v>" in sheet
    assert 'name="Состав"' in wb and 's="1"' in sheet           # bold header
