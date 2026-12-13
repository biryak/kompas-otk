# ruff: noqa: F811  (the fixture imported from p09_common is the tests' parameter)
"""Live, plan 09 item Т.6: every tutorial passed through the server (protocols docs/research/09-designer-quality/
tutorials/01–12) is replayed as it was passed — the same tool calls, in the same order, through the server's own tool
layer (in process, on this test's KOMPAS: an own one under -n). A call the pass marked allow_error may fail; any other
failure is a regression of a lesson that once went through. The call lists are in tests/integration/tutorials/<lesson>/
(the pass's work folder is ${work}, ASCON's Tutorials folder ${tutorials}); lesson.json names the files a lesson starts
from (copies of ASCON's sample parts) and the lesson whose results it builds on. Reading ASCON's samples and the probe
copies of a pass are left out: they were the pass's look-around, not the lesson.

Speed-up А (02.12.2026) — the lesson's verdict without an agent's pass:
- lesson.json "density_table": true — the replay reads this PC's GRAPHIC.DNS (materials by id);
- lesson.json "result": [{"built": "<file the lesson saves>", "sample": "<path under Tutorials>", "keys"?, "tol_pct"?}]
  — after the replay both are opened and their inspect_model(mass) numbers compared (tutorial_result.py, 0.001 %);
- KOMPAS_TUTORIAL_RETRY=1 — a call the pass failed on (pass_failed: true) is RUN instead of stopping the file: when the
  server was fixed since, the lesson goes further than the pass did. The later recorded calls never saw that model, so
  the mode is judged by the result check, not by the calls; off by default;
- every replay appends a line to %LOCALAPPDATA%/kompas-mcp/live-tests/lesson-status.jsonl (lesson, commit, replay,
  retried, result rows, verdict) — the recount table is read from there, not from protocols."""

import asyncio
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

import pytest
from p09_common import be  # noqa: F401  (the fixture)
from tutorial_result import TOL_PCT, compare_mass, verdict

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]

HERE = Path(__file__).parent / "tutorials"
TUT = Path(r"C:\Program Files\ASCON\KOMPAS-3D v25\Tutorials")
LESSONS = sorted(p.name for p in HERE.iterdir() if p.is_dir())
STATUS = Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "kompas-mcp" / "live-tests" / "lesson-status.jsonl"
RETRY = os.environ.get("KOMPAS_TUTORIAL_RETRY") == "1"


class _DirectSup:
    """The server's supervisor without a worker process: this test's backend (as test_p09_asm_checks)."""
    def __init__(self, be):
        self.be, self.gen = be, be.gen

    async def call(self, method, params=None, **_kw):
        return getattr(self.be, method)(**(params or {}))

    async def close(self):
        pass

    def clear_review(self, doc_key):
        return False

    def info(self):
        return {"worker_pid": None, "gen": self.gen, "restarts": 0, "needs_review": {}, "busy": None,
                "last_error": None}


# results of the lessons this process has replayed (perf 30172b4 P3: lesson 12 replayed lesson 11 again, ≈70 s):
# lesson -> a folder with what it left. One module-wide store per worker; a lesson that failed is not kept.
_KEPT: dict[str, Path] = {}


def _dump_state(be, call, r) -> None:
    """A selection that did not match: the tree, the volume and the candidates found (lesson 05: 11 edges, not 12)."""
    try:
        for d in be.doc_list()["documents"]:
            if d["type"] in ("part", "assembly"):
                info = be.inspect_model(d["doc"], ["tree", "mass"])
                print(f"STATE at {call['tool']} {call.get('note', '')}: volume {info['mass'].get('volume_mm3')}, tree "
                      + json.dumps([(t.get("name"), t.get("valid")) for t in info["tree"]], ensure_ascii=False))
        det = (r.structured_content or {}).get("error", {}).get("details", {}).get("candidates", [])
        rows = [(c.get("curve_type"), round(c.get("length_mm", 0), 3), c.get("start")) for c in det]
        print("candidates:", json.dumps(rows, ensure_ascii=False))
    except Exception as e:  # noqa: BLE001
        print("dump failed:", e)


def _replay(be, lesson: str, work: Path, store: Path | None = None,
            slow: list[tuple[float, str]] | None = None,
            retried: list[str] | None = None) -> tuple[list[str], dict[str, Any]]:
    """Runs a lesson's call lists in order; returns the failures nobody allowed and the open documents left. With
    `store`, a lesson others build on is kept there and not replayed twice; `slow` collects (seconds, call)."""
    import sys
    sys.path.insert(0, str(Path(__file__).parents[2] / "tools"))
    import mcp_session as M
    from mcp.client import Client

    from kompas_mcp.policy import Policy
    from kompas_mcp.server import build_server
    man = json.loads((HERE / lesson / "lesson.json").read_text(encoding="utf-8"))
    if os.environ.get("KOMPAS_TUTORIAL_TRACE"):
        sys.stdout.reconfigure(errors="replace")       # «Ø» in a trace on a cp1251 console
    if man.get("needs"):
        prev = _KEPT.get(man["needs"])
        if prev is None:
            prev = work.parent / man["needs"]
            prev.mkdir()
            bad, _ = _replay(be, man["needs"], prev, store, slow, retried)
            assert not bad, f"{man['needs']} (the lesson {lesson} builds on): {bad}"
        for n in man["from_needed"]:
            shutil.copy2(prev / n, work / n)      # kompas-closed: the lesson before closed its documents
    (work / "calls").mkdir()                       # the passes saved their pictures there
    for n in man.get("folders", []):               # folders the pass had made by hand (probes, the release set)
        (work / n).mkdir(parents=True)
    for rel in man["inputs"]:
        shutil.copy2(TUT / rel, work / Path(rel).name)   # kompas-closed: copies of ASCON's samples, not open
    server = build_server(Policy(roots=(str(work), str(TUT))), _DirectSup(be))
    subst = {"${work}": str(work).replace("\\", "/"), "${tutorials}": str(TUT).replace("\\", "/")}
    bad: list[str] = []

    async def go() -> None:
        async with Client(server) as c:
            for f in sorted((HERE / lesson).glob("[0-9]*.json")):
                text = f.read_text(encoding="utf-8")
                for a, b in subst.items():
                    text = text.replace(a, b)
                s = M.Session(c)
                for i, call in enumerate(json.loads(text)):
                    try:
                        args = await s.resolve(call.get("args") or {})
                    except SystemExit as e:              # a ${…} the run does not have
                        if os.environ.get("KOMPAS_TUTORIAL_TRACE"):
                            print(f"   {lesson} {f.name}[{i}] {call['tool']} REF {str(e)[:300]}", flush=True)
                            print("      open:", [d.get("path") for d in be.doc_list()["documents"]], flush=True)
                        if call.get("allow_error"):
                            continue
                        bad.append(f"{f.name}[{i}] {call['tool']}: {str(e)[:300]}")
                        break
                    again = RETRY and call.get("pass_failed") is True
                    if call.get("pass_failed") is True and not again:
                        # the pass stopped this file here (and went on with the next): so does the replay — without
                        # the call, which may work now and leave the model the pass never had (lesson 11: a fillet)
                        break
                    if os.environ.get("KOMPAS_TUTORIAL_TRACE"):
                        print(f"   {lesson} {f.name}[{i}] {call['tool']}", flush=True)
                    t_call = time.monotonic()
                    r = await c.call_tool(call["tool"], args)
                    if slow is not None:
                        slow.append((time.monotonic() - t_call, f"{lesson}/{f.name}[{i}] {call['tool']}"))
                    if os.environ.get("KOMPAS_TUTORIAL_TRACE") and be.modal_dialog():
                        print("      MODAL after this call:", be.modal_dialog(), flush=True)
                    if r.is_error and os.environ.get("KOMPAS_TUTORIAL_TRACE"):
                        print("      ERROR", json.dumps(r.structured_content, ensure_ascii=False)[:400], flush=True)
                    if call.get("as"):
                        s.saved[call["as"]] = r.structured_content
                    if again:
                        # the pass failed here; the server may do it now. Still an error: the file stops as the
                        # pass's did. Done: the file goes on (the result check judges what comes of it)
                        if retried is not None:
                            retried.append(f"{lesson}/{f.name}[{i}] {call['tool']}: "
                                           + ("still fails" if r.is_error else "done now"))
                        if r.is_error:
                            break
                        continue
                    if call.get("pass_failed") == "run":
                        # the failed call of the pass DID something the next files need (lesson 6: doc_open timed out
                        # and the drawing opened anyway): it runs, then the file stops as the pass's did
                        break
                    if r.is_error and not call.get("allow_error") and "SELECTION_MISMATCH" in json.dumps(
                            r.structured_content):
                        _dump_state(be, call, r)          # backlog-next A1: the model as it was (printed on failure)
                    if r.is_error and not call.get("allow_error"):
                        bad.append(f"{f.name}[{i}] {call['tool']}: "
                                   f"{json.dumps(r.structured_content, ensure_ascii=False)[:400]}")
                        break
    asyncio.run(go())
    if store is not None and not bad and not RETRY and lesson not in _KEPT and any(
            json.loads((HERE / x / "lesson.json").read_text(encoding="utf-8")).get("needs") == lesson
            for x in LESSONS):
        keep = store / lesson
        shutil.copytree(work, keep)           # kompas-closed: the lesson closed its documents; the copy is not open
        _KEPT[lesson] = keep
    return bad, be.doc_list()


def _mass_of(be, path: Path) -> dict[str, Any]:
    """inspect_model(mass) of a file opened for the look and closed again (it was not open: the lesson closed its
    documents, the sample is this run's copy)."""
    doc = be.doc_open(str(path))["document"]["doc"]
    try:
        return be.inspect_model(doc, ["mass"])["mass"]
    finally:
        try:
            be._resolve(doc)[0].Close(0)
        except Exception:  # noqa: BLE001
            pass


def _result_check(be, lesson: str, work: Path) -> list[dict[str, Any]]:
    """The lesson's «result» entries: the built file against a copy of ASCON's sample, number by number."""
    man = json.loads((HERE / lesson / "lesson.json").read_text(encoding="utf-8"))
    out: list[dict[str, Any]] = []
    for k, e in enumerate(man.get("result") or []):
        row: dict[str, Any] = {"built": e["built"], "sample": e["sample"]}
        try:
            built = work / e["built"]
            if not built.is_file():
                raise FileNotFoundError(f"the replay did not leave {e['built']}")
            copy = work / f"_sample{k}{Path(e['sample']).suffix}"
            shutil.copy2(TUT / e["sample"], copy)             # kompas-closed: a fresh copy of ASCON's sample
            row["rows"] = compare_mass(_mass_of(be, built), _mass_of(be, copy), float(e.get("tol_pct", TOL_PCT)),
                                       e.get("keys"))
            row["verdict"] = verdict(row["rows"])
        except Exception as ex:  # noqa: BLE001
            row["verdict"], row["error"] = "failed", f"{type(ex).__name__}: {str(ex)[:300]}"
        out.append(row)
    return out


def _commit() -> str:
    import subprocess
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HERE, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def _write_status(lesson: str, bad: list[str], retried: list[str], results: list[dict[str, Any]]) -> None:
    line = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "lesson": lesson, "commit": _commit(),
            "replay": "failed" if bad else "ok", "retry": RETRY, "retried": retried, "results": results,
            "verdict": ("failed" if bad or any(r["verdict"] == "failed" for r in results)
                        else "passed" if results and all(r["verdict"] == "passed" for r in results) else "no result")}
    try:
        STATUS.parent.mkdir(parents=True, exist_ok=True)
        with STATUS.open("a", encoding="utf-8") as f:       # kompas-closed: a log of the run, not a document
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        pass
    print(f"lesson status {lesson}: {line['verdict']} " + json.dumps(
        [(r["built"], r["verdict"], [(x["key"], x["diff_pct"]) for x in r.get("rows", []) if not x["ok"]],
          r.get("error")) for r in results], ensure_ascii=False), flush=True)


@pytest.fixture(scope="module")
def kept_store(tmp_path_factory):
    return tmp_path_factory.mktemp("kept")


@pytest.mark.parametrize("lesson", LESSONS)
def test_tutorial_replays(be, lesson, tmp_path, kept_store, monkeypatch):  # noqa: F811
    man = json.loads((HERE / lesson / "lesson.json").read_text(encoding="utf-8"))
    if man.get("density_table"):  # material from KOMPAS's own table (conftest hides it)
        monkeypatch.delenv("KOMPAS_MCP_DENSITY_TABLE", raising=False)
    pending = man.get("pending")
    if pending and not os.environ.get("KOMPAS_TUTORIAL_ALL"):      # =1 runs them while they are fixed
        # the server is stricter than when the lesson was passed (wave П turned false successes into errors):
        # the lesson's calls are being brought up to it one lesson at a time
        pytest.skip(f"the call list is not yet updated to the server: {pending}")
    work = tmp_path / lesson
    work.mkdir()
    t0 = time.monotonic()
    slow: list[tuple[float, str]] = []
    before = {d["doc"] for d in be.doc_list()["documents"]}
    retried: list[str] = []
    bad: list[str] = ["the replay did not finish"]
    try:
        bad, _docs = _replay(be, lesson, work, kept_store, slow, retried)
    finally:
        top = sorted(slow, reverse=True)[:5]          # perf 30172b4 P3: what to speed up, the server or the pass
        print(f"slowest calls of {lesson}: " + "; ".join(f"{t:.1f} s {n}" for t, n in top), flush=True)
        for d in be.doc_list()["documents"]:        # a lesson stopped half-way leaves ITS documents open
            if d["doc"] not in before:
                try:
                    be._resolve(d["doc"])[0].Close(0)
                except Exception:  # noqa: BLE001
                    pass
    results = [] if bad else _result_check(be, lesson, work)
    _write_status(lesson, bad, retried, results)
    assert not bad, f"{lesson} ({time.monotonic() - t0:.0f} s): {bad}"
    if json.loads((HERE / lesson / "lesson.json").read_text(encoding="utf-8")).get("result_required"):
        # a lesson the owner counts as passed: its result must stay within the tolerance
        assert all(r["verdict"] == "passed" for r in results), f"{lesson}: {results}"
