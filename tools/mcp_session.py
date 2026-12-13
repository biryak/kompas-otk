"""Run a list of MCP tool calls against THIS checkout's server (in-process client, COM backend, the machine's policy)
and print every result. For reference builds and tutorial walk-throughs (plan 09, waves 0 and T): the same tools,
schemas and checks a client sees — no direct COM.

    uv run python tools/mcp_session.py calls.json [--log protocol.jsonl] [--full]

calls.json: [{"tool": "doc_create", "args": {"kind": "part"}, "as": "p", "note": "step 1 of the lesson"}, ...]
Inside args a string may refer to earlier results and to open documents:
    "${p.doc}"            a field of the result saved as "p" (dots and [i] indexes); a whole-string reference keeps
                          the value's type, inside a longer string it is formatted in
    "${doc:Вал.m3d}"      the handle of the open document with this file name (or its unsaved name), from doc_list
A call with "allow_error": true does not stop the run when it fails.

Persistent session (one process, one server, one worker for a whole walk-through). A one-shot run pays ≈2.3 s per
file — Python start, the server import, the worker and the KOMPAS connection — and an own KOMPAS
(KOMPAS_MCP_LAUNCH=own) dies with the process, so the lesson's documents with it:

    uv run python tools/mcp_session.py --serve QUEUE_DIR [--idle 7200]      # once, in the background, with the
                                                                            # environment the runs need
    python tools/mcp_session.py --send QUEUE_DIR calls.json [--log p.jsonl] [--full]   # per file: plain Python,
                                                                            # no imports, same output and exit code
    python tools/mcp_session.py --send QUEUE_DIR --stop

The server takes the queued files one at a time in the order they came. Results saved with "as" stay for the later
files of the same server. It stops on --stop, after --idle seconds with nothing queued, or on Ctrl+C. A --send
without a live server (no heartbeat in QUEUE_DIR/serve.json for 15 s) fails at once rather than waiting.
The server loads the code once: after a commit or an edit of src/ the answers start with «WARNING: … OLD code»
(the commit the server started on, kept in serve.json, against the checkout; source files newer than its start) —
restart it then. The exit code does not change.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

REF = re.compile(r"\$\{([^}]+)\}")
BEAT = "serve.json"
BEAT_EVERY = 1.0          # seconds between heartbeats of a serving process
STALE_QUEUED = 15.0       # a queued file nobody took and no heartbeat this long: no server
STALE_RUNNING = 300.0     # a taken file and no heartbeat this long: the server died in the middle


def _dig(value: Any, path: str) -> Any:
    for part in re.findall(r"[^.\[\]]+", path):
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


class Session:
    def __init__(self, client: Any) -> None:
        self.c = client
        self.saved: dict[str, Any] = {}

    async def _lookup(self, ref: str) -> Any:
        if ref.startswith("doc:"):
            want = ref[4:].lower()
            docs = (await self.c.call_tool("doc_list", {})).structured_content["documents"]
            hits = [d for d in docs if (d.get("name") or "").lower() == want
                    or Path(d.get("path") or "").name.lower() == want]
            if len(hits) != 1:
                raise SystemExit(f"${{{ref}}}: {len(hits)} open documents match; open: "
                                 f"{[d.get('name') for d in docs]}")
            return hits[0]["doc"]
        name, _, path = ref.partition(".")
        try:
            return _dig(self.saved[name], path) if path else self.saved[name]
        except (KeyError, IndexError, TypeError) as e:
            raise SystemExit(f"${{{ref}}} not found ({type(e).__name__}: {e}); saved "
                             f"{ {k: _short(v, 300) for k, v in self.saved.items()} }") from None

    async def resolve(self, x: Any) -> Any:
        if isinstance(x, dict):
            return {k: await self.resolve(v) for k, v in x.items()}
        if isinstance(x, list):
            return [await self.resolve(v) for v in x]
        if not isinstance(x, str):
            return x
        whole = REF.fullmatch(x)
        if whole:
            return await self._lookup(whole.group(1))
        for m in list(REF.finditer(x)):
            x = x.replace(m.group(0), str(await self._lookup(m.group(1))))
        return x


def _short(obj: Any, limit: int) -> str:
    text = json.dumps(obj, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f" …(+{len(text) - limit} chars)"


async def run_calls(s: Session, calls: list[dict[str, Any]], log: Path | None, full: bool,
                    emit: Callable[[str], Any]) -> int:
    """The calls of one file through an open session; every line goes to `emit`. 1 when a call failed."""
    failed = 0
    for i, call in enumerate(calls):
        args = await s.resolve(call.get("args") or {})
        t0 = time.monotonic()
        r = await s.c.call_tool(call["tool"], args)
        dt = round(time.monotonic() - t0, 2)
        res = r.structured_content
        if res is None:     # protocol 59 (A07): a refused argument (validation) has text only — it printed «null»
            res = {"text": chr(10).join(getattr(x, "text", "") for x in r.content if getattr(x, "type", "") == "text")}
        if call.get("as"):
            s.saved[call["as"]] = res
        images = sum(getattr(x, "type", "") == "image" for x in r.content)
        head = f"[{i}] {call['tool']} {'ERROR' if r.is_error else 'ok'} {dt}s"
        emit(head + (f" — {call['note']}" if call.get("note") else "") + "\n")
        emit("    " + _short(res, 10 ** 9 if full or r.is_error else 1500)
             + (f" [+{images} image]" if images else "") + "\n")
        if log:
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"step": i, "note": call.get("note"), "tool": call["tool"], "args": args,
                                     "error": bool(r.is_error), "seconds": dt, "result": res},
                                    ensure_ascii=False, default=str) + "\n")
        if r.is_error:
            failed += 1
            if not call.get("allow_error"):
                break
    return 1 if failed else 0


async def run(calls: list[dict[str, Any]], log: Path | None, full: bool, server: Any = None) -> int:
    from mcp.client import Client
    if server is None:
        from kompas_mcp.server import build_server
        server = build_server()
    async with Client(server) as c:
        return await run_calls(Session(c), calls, log, full, sys.stdout.write)


# --- persistent session ------------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "kompas_mcp"


def git_head(root: Path = ROOT) -> str:
    """The commit checked out, read from .git without running git (--send stays a plain, fast Python): "" if unknown."""
    try:
        head = (root / ".git" / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head
        ref = head[5:]
        p = root / ".git" / ref
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
        for line in (root / ".git" / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split(" ", 1)[0]
    except OSError:
        pass
    return ""


def src_newer_than(t: float, src: Path = SRC) -> list[str]:
    """Source files of the server changed after `t` (perf f7c293a: a --serve started before a commit ran the old code
    for hours — crash B 02.12 02:59 came from a fix it never loaded)."""
    out = []
    for p in src.rglob("*.py"):
        try:
            if p.stat().st_mtime > t:
                out.append(p.relative_to(src).as_posix())
        except OSError:
            continue
    return sorted(out)


def stale_note(files: list[str]) -> str:
    return (f"WARNING: the server's code changed after this --serve started ({', '.join(files[:5])}"
            f"{' …' if len(files) > 5 else ''}): it still runs the OLD code — restart it (--send QUEUE --stop, then "
            "--serve)\n")

def _write_atomic(path: Path, text: str, tries: int = 50) -> None:
    """Write via a temp file and a rename. On Windows the rename fails (PermissionError) while another process reads
    the target — protocol 53: the heartbeat task died of it silently and every --send answered «no server»; the
    unit test of the queue failed the same way under load. Tried again for up to ~0.5 s."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    for k in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if k == tries - 1:
                raise
            time.sleep(0.01)


def _read_text(path: Path, tries: int = 50) -> str:
    """read_text that waits out a rename in progress (PermissionError on Windows), as _write_atomic does."""
    for k in range(tries):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            if k == tries - 1:
                raise
            time.sleep(0.01)
    return ""


async def serve(queue: Path, idle: float = 7200.0, server: Any = None, poll: float = 0.05,
                src: Path = SRC, root: Path = ROOT) -> int:
    """Take QUEUE/*.req one at a time (oldest name first) until a stop request or `idle` seconds without one. Every
    answer starts with a warning when the server's sources changed after this process loaded them."""
    from mcp.client import Client
    queue.mkdir(parents=True, exist_ok=True)
    started = time.time()                 # before the import: a file saved during it counts as changed
    head = git_head(root)
    if server is None:
        from kompas_mcp.server import build_server
        server = build_server()
    beat_path = queue / BEAT
    served = 0

    async def heartbeat() -> None:
        while True:
            try:
                _write_atomic(beat_path, json.dumps({"pid": os.getpid(), "started": started, "beat": time.time(),
                                                     "served": served, "head": head}))
            except OSError:          # one missed beat is no harm; a dead beater makes every --send fail (protocol 53)
                pass
            await asyncio.sleep(BEAT_EVERY)

    beater = asyncio.create_task(heartbeat())
    try:
        async with Client(server) as c:
            s = Session(c)
            last = time.monotonic()
            while True:
                reqs = sorted(queue.glob("*.req"))
                if not reqs:
                    if time.monotonic() - last > idle:
                        return 0
                    await asyncio.sleep(poll)
                    continue
                req = reqs[0]
                running = req.with_suffix(".run")
                os.replace(req, running)
                try:
                    body = json.loads(running.read_text(encoding="utf-8"))
                except (OSError, ValueError) as e:
                    _finish(running, f"unreadable request: {e}\n", 2)
                    continue
                if body.get("stop"):
                    _finish(running, "stopped\n", 0)
                    return 0
                changed = src_newer_than(started, src)
                lines: list[str] = [stale_note(changed)] if changed else []
                try:
                    rc = await run_calls(s, body.get("calls") or [], Path(body["log"]) if body.get("log") else None,
                                         bool(body.get("full")), lines.append)
                except SystemExit as e:          # a ${ref} that does not resolve: this file fails, the server stays
                    lines.append(f"{e}\n")
                    rc = 2
                except Exception as e:  # noqa: BLE001 — one bad file must not end a walk-through's session
                    lines.append(f"{type(e).__name__}: {e}\n")
                    rc = 2
                served += 1
                _finish(running, "".join(lines), rc)
                last = time.monotonic()
    finally:
        beater.cancel()
        try:
            beat_path.unlink()
        except OSError:
            pass


def _finish(running: Path, text: str, rc: int) -> None:
    _write_atomic(running.with_suffix(".out"), text)
    _write_atomic(running.with_suffix(".rc"), str(rc))      # last: the sender waits for this one


def _beat_age(queue: Path) -> float:
    for _ in range(3):           # a beat being renamed reads as missing or half-written: read again before «no server»
        try:
            return time.time() - json.loads(_read_text(queue / BEAT))["beat"]
        except (OSError, ValueError, KeyError):
            time.sleep(0.05)
    return float("inf")


def _served_head(queue: Path) -> str:
    try:
        return str(json.loads(_read_text(queue / BEAT)).get("head") or "")
    except (OSError, ValueError):
        return ""


def send(queue: Path, body: dict[str, Any], timeout: float | None = None, poll: float = 0.05,
         root: Path = ROOT) -> tuple[int, str]:
    """Queue one request and wait for its result: (exit code, output). Plain Python, nothing heavy imported. A server
    started on another commit than the one checked out now is named at the top of the output."""
    if _beat_age(queue) > STALE_QUEUED:
        return 3, f"no server serves {queue} (start: uv run python tools/mcp_session.py --serve {queue})\n"
    served, now = _served_head(queue), git_head(root)
    head_note = (f"WARNING: this --serve was started on {served[:10]}, the checkout is now {now[:10]}: it runs the OLD "
                 "code — restart it (--send QUEUE --stop, then --serve)\n"
                 if served and now and served != now and not body.get("stop") else "")
    rid = f"{time.time_ns():020d}-{os.getpid()}"
    req = queue / f"{rid}.req"
    _write_atomic(req, json.dumps(body, ensure_ascii=False))
    rc_path, out_path, run_path = req.with_suffix(".rc"), req.with_suffix(".out"), req.with_suffix(".run")
    t0 = time.monotonic()
    while not rc_path.exists():
        age = _beat_age(queue)
        if req.exists() and age > STALE_QUEUED or run_path.exists() and age > STALE_RUNNING:
            for p in (req, run_path):
                try:
                    p.unlink()
                except OSError:
                    pass
            return 3, f"the server of {queue} stopped (no heartbeat for {age:.0f} s)\n"
        if timeout is not None and time.monotonic() - t0 > timeout:
            return 4, f"no result in {timeout:.0f} s; the request stays queued as {req.name}\n"
        time.sleep(poll)
    rc = int(_read_text(rc_path) or 2)
    out = _read_text(out_path) if out_path.exists() else ""
    for p in (rc_path, out_path, run_path):
        try:
            p.unlink()
        except OSError:
            pass
    return rc, head_note + out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("calls", type=Path, nargs="?")
    ap.add_argument("--log", type=Path, help="append every call and result to this .jsonl protocol")
    ap.add_argument("--full", action="store_true", help="print whole results (default: first 1500 characters)")
    ap.add_argument("--serve", type=Path, metavar="QUEUE_DIR", help="stay up and run the files sent to this folder")
    ap.add_argument("--idle", type=float, default=7200.0, help="--serve: stop after this many seconds without work")
    ap.add_argument("--send", type=Path, metavar="QUEUE_DIR", help="run the file on the server of this folder")
    ap.add_argument("--stop", action="store_true", help="--send: stop that server")
    ap.add_argument("--timeout", type=float, help="--send: give up waiting after this many seconds")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.serve:
        return asyncio.run(serve(a.serve, a.idle))
    if a.send:
        if a.stop:
            body: dict[str, Any] = {"stop": True}
        elif a.calls is None:
            ap.error("--send needs a calls file or --stop")
        else:
            body = {"calls": json.loads(a.calls.read_text(encoding="utf-8")),
                    "log": str(a.log.resolve()) if a.log else None, "full": a.full}
        rc, out = send(a.send, body, a.timeout)
        sys.stdout.write(out)
        return rc
    if a.calls is None:
        ap.error("a calls file is needed")
    return asyncio.run(run(json.loads(a.calls.read_text(encoding="utf-8")), a.log, a.full))


if __name__ == "__main__":
    raise SystemExit(main())
