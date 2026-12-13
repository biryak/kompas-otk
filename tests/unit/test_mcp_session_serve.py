"""tools/mcp_session.py --serve / --send: one server answers several files in order, keeps the results saved with
"as" between them, survives a file whose reference does not resolve, stops on request and leaves the queue empty;
a send without a server fails at once."""

import asyncio
import sys
from pathlib import Path

from kompas_mcp.policy import Policy
from kompas_mcp.server import build_server
from kompas_mcp.supervisor import Supervisor

sys.path.insert(0, str(Path(__file__).parents[2] / "tools"))
import mcp_session as M  # noqa: E402


def test_serve_answers_files_in_one_session(tmp_path):
    q = tmp_path / "q"

    async def go():
        srv = build_server(Policy(roots=(str(tmp_path),)), Supervisor(backend="fake"))
        task = asyncio.create_task(M.serve(q, idle=60, server=srv, poll=0.01))
        for _ in range(500):
            if (q / M.BEAT).exists():
                break
            await asyncio.sleep(0.01)
        first = await asyncio.to_thread(M.send, q, {"calls": [{"tool": "doc_list", "args": {}, "as": "d"}]},
                                        30, 0.01)
        log = tmp_path / "p.jsonl"
        second = await asyncio.to_thread(
            M.send, q, {"calls": [{"tool": "kompas_status", "args": {}, "note": "${d.backend}"}],
                        "log": str(log)}, 30, 0.01)
        bad = await asyncio.to_thread(M.send, q, {"calls": [{"tool": "doc_list", "args": {"x": "${d.nope}"}}]},
                                      30, 0.01)
        after_bad = await asyncio.to_thread(M.send, q, {"calls": [{"tool": "doc_list", "args": {}}]}, 30, 0.01)
        stop = await asyncio.to_thread(M.send, q, {"stop": True}, 30, 0.01)
        return first, second, bad, after_bad, stop, await task, log

    first, second, bad, after_bad, stop, rc, log = asyncio.run(go())
    assert first[0] == 0 and first[1].startswith("[0] doc_list ok")
    assert second[0] == 0 and "kompas_status ok" in second[1]
    assert log.read_text(encoding="utf-8").count("\n") == 1
    assert bad[0] == 2 and "${d.nope} not found" in bad[1]
    assert after_bad[0] == 0                       # the bad file did not end the session
    assert stop == (0, "stopped\n") and rc == 0
    assert list(q.iterdir()) == []                 # requests, results and the heartbeat are gone


def test_send_without_server_fails_at_once(tmp_path):
    rc, out = M.send(tmp_path, {"calls": []}, 5, 0.01)
    assert rc == 3 and "no server" in out
    assert list(tmp_path.iterdir()) == []


def _fake_repo(root, head):
    (root / ".git" / "refs" / "heads").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (root / ".git" / "refs" / "heads" / "main").write_text(head + "\n", encoding="utf-8")


def test_git_head_reads_a_ref_and_packed_refs(tmp_path):
    _fake_repo(tmp_path, "a" * 40)
    assert M.git_head(tmp_path) == "a" * 40
    (tmp_path / ".git" / "refs" / "heads" / "main").unlink()
    (tmp_path / ".git" / "packed-refs").write_text("# pack\n" + "b" * 40 + " refs/heads/main\n", encoding="utf-8")
    assert M.git_head(tmp_path) == "b" * 40
    assert M.git_head(tmp_path / "nowhere") == ""


def test_a_server_on_old_code_says_so(tmp_path):
    """perf f7c293a: a --serve started before a commit ran the old code for hours (crash B 02.12 02:59). A source file
    saved after the start and a commit other than the one the server started on are both named in the answer."""
    import os
    import time
    q, src, root = tmp_path / "q", tmp_path / "src", tmp_path / "repo"
    src.mkdir()
    (src / "a.py").write_text("x = 1\n", encoding="utf-8")
    old = time.time() - 60
    os.utime(src / "a.py", (old, old))
    _fake_repo(root, "1" * 40)

    async def go():
        srv = build_server(Policy(roots=(str(tmp_path),)), Supervisor(backend="fake"))
        task = asyncio.create_task(M.serve(q, idle=60, server=srv, poll=0.01, src=src, root=root))
        for _ in range(500):
            if (q / M.BEAT).exists() and M._served_head(q):
                break
            await asyncio.sleep(0.01)
        call = {"calls": [{"tool": "doc_list", "args": {}}]}
        clean = await asyncio.to_thread(M.send, q, call, 30, 0.01, root)
        (src / "a.py").write_text("x = 2\n", encoding="utf-8")                    # an edit after the start
        (root / ".git" / "refs" / "heads" / "main").write_text("2" * 40 + "\n", encoding="utf-8")   # a commit
        stale = await asyncio.to_thread(M.send, q, call, 30, 0.01, root)
        stop = await asyncio.to_thread(M.send, q, {"stop": True}, 30, 0.01, root)
        await task
        return clean, stale, stop

    clean, stale, stop = asyncio.run(go())
    assert clean[0] == 0 and "WARNING" not in clean[1]
    assert stale[0] == 0                                                   # a warning, not a failure
    assert "started on 1111111111, the checkout is now 2222222222" in stale[1]
    assert "OLD code" in stale[1] and "a.py" in stale[1] and "doc_list ok" in stale[1]
    assert stop == (0, "stopped\n")


def test_a_refused_argument_prints_its_reason(tmp_path):
    """Protocol 59 (A07): an unknown key is refused by validation with text only — the runner printed «null»."""
    out: list[str] = []

    async def go():
        from mcp.client import Client
        srv = build_server(Policy(roots=(str(tmp_path),)), Supervisor(backend="fake"))
        async with Client(srv) as c:
            return await M.run_calls(M.Session(c), [{"tool": "doc_list", "args": {"orientation": "iso"},
                                                     "allow_error": True}], None, False, out.append)

    assert asyncio.run(go()) == 1
    assert "orientation" in "".join(out) and "null" not in "".join(out)
