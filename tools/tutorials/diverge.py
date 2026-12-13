"""Т.6 helper: replay a lesson (as the live test does) recording every answer, then align it with the pass's
protocol.jsonl and print the first calls whose outcome differs (error / count / volume / created).

    python diverge.py 02-vkladysh [--from NN]
"""
import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("KOMPAS_MCP_LAUNCH", "own")
sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))
HERE = ROOT / "tests" / "integration" / "tutorials"
TUT = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Tutorials")
lesson = sys.argv[1]
LIMIT = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 25


def key(res):
    if not isinstance(res, dict):
        return {}
    k = {}
    if "error" in res:
        k["err"] = (res["error"] or {}).get("code")
    for f in ("count",):
        if f in res:
            k[f] = res[f]
    rc = res.get("receipt") or {}
    v = (rc.get("after") or {}).get("volume_mm3") if isinstance(rc, dict) else None
    v = v or (res.get("mass") or {}).get("volume_mm3") if isinstance(res.get("mass"), dict) else v
    if v is not None:
        k["vol"] = round(float(v), 1)
    if "created" in res:
        k["created"] = len(res["created"] or [])
    if "tree" in res:
        k["tree"] = len(res["tree"])
    return k


async def replay(be, work):
    import mcp_session as M
    from mcp.client import Client
    from test_p09_tutorials import _DirectSup

    from kompas_mcp.policy import Policy
    from kompas_mcp.server import build_server
    man = json.loads((HERE / lesson / "lesson.json").read_text(encoding="utf-8"))
    (work / "calls").mkdir()
    for n in man.get("folders", []):
        (work / n).mkdir(parents=True)
    for rel in man["inputs"]:
        shutil.copy2(TUT / rel, work / Path(rel).name)
    server = build_server(Policy(roots=(str(work), str(TUT))), _DirectSup(be))
    subst = {"${work}": str(work).replace("\\", "/"), "${tutorials}": str(TUT).replace("\\", "/")}
    log = []
    async with Client(server) as c:
        for f in sorted((HERE / lesson).glob("[0-9]*.json")):
            text = f.read_text(encoding="utf-8")
            for a, b in subst.items():
                text = text.replace(a, b)
            s = M.Session(c)
            for i, call in enumerate(json.loads(text)):
                try:
                    args = await s.resolve(call.get("args") or {})
                except SystemExit as e:
                    log.append((f.name, i, call["tool"], {"err": "REF"}, str(e)[:120]))
                    if call.get("allow_error"):
                        continue
                    break
                if call.get("pass_failed") is True:
                    break
                r = await c.call_tool(call["tool"], args)
                if call.get("as"):
                    s.saved[call["as"]] = r.structured_content
                if f"{f.name}[{i}]" in sys.argv:
                    print("DUMP", f.name, i, json.dumps(r.structured_content, ensure_ascii=False)[:6000])
                log.append((f.name, i, call["tool"], key(r.structured_content) if r.is_error is False else
                            {"err": ((r.structured_content or {}).get("error") or {}).get("code", "ERR")},
                            json.dumps(r.structured_content, ensure_ascii=False)[:160]))
                if call.get("pass_failed") == "run" or (r.is_error and not call.get("allow_error")):
                    break                              # "run": the pass's failed call that did something (test)
    return log


def pass_runs():
    base = Path(os.environ["TEMP"]) / "kompas-mcp-tutorials" / lesson
    pp = base / "protocol.jsonl" if (base / "protocol.jsonl").is_file() else base / "calls" / "protocol.jsonl"
    rows = [json.loads(x) for x in open(pp,
                                          encoding="utf-8")]
    runs, cur = [], []
    for r in rows:
        if r["step"] == 0 and cur:
            runs.append(cur)
            cur = []
        cur.append(r)
    if cur:
        runs.append(cur)
    return runs


def main():
    from kompas_mcp.backends.com import ComBackend
    be = ComBackend(gen=111)
    work = Path(tempfile.mkdtemp(prefix=f"div-{lesson[:2]}-"))
    man = json.loads((HERE / lesson / "lesson.json").read_text(encoding="utf-8"))
    if man.get("needs"):                               # as the live test: the lesson it builds on is replayed first
        from test_p09_tutorials import _replay  # (its own event loop: before this replay's)
        prev = work.parent / f"{work.name}-{man['needs']}"
        prev.mkdir()
        bad, _ = _replay(be, man["needs"], prev)
        print(f"needed lesson {man['needs']}: {'ok' if not bad else bad}")
        for n in man["from_needed"]:
            shutil.copy2(prev / n, work / n)
    log = asyncio.run(replay(be, work))
    runs = pass_runs()
    # align each file with the LAST pass run whose tools match the file's calls
    by_file = {}
    for f, i, tool, k, txt in log:
        by_file.setdefault(f, []).append((i, tool, k, txt))
    shown = 0
    for f in sorted(by_file):
        calls = json.loads((HERE / lesson / f).read_text(encoding="utf-8"))
        # a remark added to a note when the call list was brought up to date (« [Т.6: …]») is not the pass's
        sig = [(c["tool"], re.sub(r"\s*\[Т\.6:.*\]$", "", c["note"]) or None if c.get("note") else None)
               for c in calls]
        match = full = None                            # the last run with the file's (tool, note) pairs, a whole
        for run in runs:                               # one first (as annotate.py: tools alone matched other files)
            if [(r["tool"], r.get("note")) for r in run] == sig[:len(run)] and len(run) >= 1:
                match = run
                if len(run) == len(sig):
                    full = run
        match = full or match
        if match is None:
            print(f"{f}: no run of the pass matches its calls")
        for i, tool, k, txt in by_file[f]:
            pk = {}
            if match and i < len(match):
                pr = match[i]
                pk = {"err": ((pr.get("result") or {}).get("error") or {}).get("code", "ERR")} if pr["error"] \
                    else key(pr.get("result"))
            diff = {x: (pk.get(x), k.get(x)) for x in set(pk) | set(k) if pk.get(x) != k.get(x)}
            if diff:
                print(f"{f}[{i}] {tool}: pass vs now {diff}  {txt[:120]}")
                shown += 1
                if shown > LIMIT:
                    return
    print("done; work", work)


main()
