"""The session change log (engineer lifecycle review, item 2): mutations only, before/after, how to revert."""

import asyncio
import json

from mcp.client import Client

from kompas_mcp.audit import Audit
from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor


def test_records_mutations_with_revert_info(tmp_path):
    a = Audit(folder=tmp_path)
    a.write(method="inspect_model", params={"doc": "d1"}, mutating=False, gen=1, duration_s=0.1, outcome="ok")
    a.write(method="part_extrude", params={"doc": "d1", "depth": 10}, mutating=True, gen=1, duration_s=0.2,
            outcome="ok", result={"created": ["obj:1"], "receipt": {"undo_entries": 1, "volume_delta_mm3": 6000,
                                                                   "new_features": ["Плита"]}})
    a.write(method="spec_edit", params={"doc": "d2", "add": [{"name": "x"}]}, mutating=True, gen=1,
            duration_s=0.2, outcome="ok", result={"added": ["5"], "receipt": {"undo_supported": False,
                                                                            "before": []}})
    a.write(method="feature_set", params={"doc": "d1"}, mutating=True, gen=1, duration_s=0.1, outcome="error",
            error={"code": "VERIFY_FAILED", "message": "m"})
    short = a.session_log()
    assert "args" not in short["changes"][0] and short["changes"][0]["undo"] == "ctrl_z"
    assert a.session_log(limit=1)["shown"] == 1 and a.session_log(limit=1)["count"] == 3
    log = a.session_log(full=True)
    assert [r["method"] for r in log["changes"]] == ["part_extrude", "spec_edit", "feature_set"]
    ext, spec, failed = log["changes"]
    assert ext["undo"] == "ctrl_z" and ext["volume_delta_mm3"] == 6000 and ext["args"] == {"depth": 10}
    assert spec["undo"].startswith("explicit") and spec["before"] == [] and spec["added"] == ["5"]
    assert failed["outcome"] == "error" and failed["error"] == "VERIFY_FAILED"
    assert a.session_log("d2")["count"] == 1


def test_status_returns_the_log():
    server = build_server(Policy(roots=(r"C:\fake",)), Supervisor(backend="fake"))

    async def main():
        async with Client(server) as c:
            r = await c.call_tool("kompas_status", {"changes": True})
            return json.loads(r.content[0].text)
    res = asyncio.run(main())
    assert "changes" in res and "note" in res


def test_changes_persist_with_attribution_and_export(tmp_path):
    import zipfile
    a = Audit(folder=tmp_path)
    a.attribution.update({"server": "0.6.x", "client": "Claude Code 2.1"})
    a.write(method="part_extrude", params={"doc": "d1"}, mutating=True, gen=1, duration_s=0.1, outcome="ok",
            result={"receipt": {"undo_entries": 1}}, confirmed_by="elicitation")
    b = Audit(folder=tmp_path)                       # a new server process reads what the old one wrote
    rows = b.read_changes()
    assert len(rows) == 1 and rows[0]["session"] == a.session_id != b.session_id
    assert rows[0]["client"] == "Claude Code 2.1" and rows[0]["confirmed_by"] == "elicitation"
    assert b.read_changes(session=b.session_id) == [] and b.read_changes(date_from="2099-01-01") == []
    out = b.changes_xlsx(rows, tmp_path / "changes.xlsx")
    with zipfile.ZipFile(out) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "part_extrude" in sheet and "elicitation" in sheet
