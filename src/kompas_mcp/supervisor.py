"""Supervisor (server process): owns the killable worker (PLAN §2).

- one request at a time (the worker is a single STA thread);
- per-call deadline; on deadline the worker is KILLED (KOMPAS is never touched), the connection
  generation is bumped (old handles -> STALE_REF) and, for mutating calls, the document is flagged
  needs_review until inspect_model is called on it;
- the worker is restarted lazily on the next call; after a restart, global KOMPAS state
  (HideMessage, UndoContainer) is reset first (spike s06: HideMessage=2 survives a killed client).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Any

from .errors import Code, KompasMcpError

log = logging.getLogger("kompas_mcp.supervisor")


@dataclass
class SupervisorState:
    gen: int
    restarts: int = 0
    needs_review: dict[str, dict[str, Any]] = field(default_factory=dict)  # doc key -> info
    last_error: dict[str, Any] | None = None
    current_call: dict[str, Any] | None = None


class Supervisor:
    def __init__(self, backend: str = "com", default_timeout: float = 30.0, start_timeout: float = 60.0):
        self.backend = backend
        self.default_timeout = default_timeout
        self.start_timeout = start_timeout
        # gen is unique per server process so handles from a previous server run are STALE too.
        self.state = SupervisorState(gen=(os.getpid() % 10000) * 1000 + 1)
        self._proc: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._next_id = 0
        self._needs_reset = False

    # ------------------------------------------------------------------ lifecycle
    @property
    def gen(self) -> int:
        return self.state.gen

    async def _start(self) -> None:
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        self._proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "kompas_mcp.worker", "--backend", self.backend, "--gen", str(self.gen),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=None, env=env,
            limit=64 * 1024 * 1024,  # screenshots travel as base64 lines
        )
        try:
            line = await asyncio.wait_for(self._proc.stdout.readline(), self.start_timeout)
        except asyncio.TimeoutError:
            await self._kill()
            raise KompasMcpError(Code.INTERNAL, "worker did not start in time") from None
        hello = json.loads(line or b"{}")
        if not hello.get("ready"):
            await self._kill()
            raise KompasMcpError(Code.INTERNAL, f"worker failed to start: {line!r}")
        log.info("worker started pid=%s gen=%s backend=%s", hello.get("pid"), self.gen, self.backend)

    async def _kill(self) -> None:
        p, self._proc = self._proc, None
        if p and p.returncode is None:
            try:
                p.kill()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(p.wait(), 10)
            except asyncio.TimeoutError:
                log.error("worker pid=%s did not exit after kill", p.pid)

    async def _restart_after_failure(self, reason: str) -> None:
        await self._kill()
        self.state.gen += 1
        self.state.restarts += 1
        self._needs_reset = True
        log.warning("worker restarted (%s); new gen=%s", reason, self.gen)

    async def close(self) -> None:
        p = self._proc
        if p and p.returncode is None and p.stdin:
            try:
                p.stdin.close()  # EOF -> worker resets global state and exits
                await asyncio.wait_for(p.wait(), 10)
            except (asyncio.TimeoutError, OSError):
                pass
        await self._kill()

    # ------------------------------------------------------------------ calls
    async def call(self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None,
                   mutating: bool = False, doc_key: str | None = None) -> dict[str, Any]:
        params = params or {}
        if mutating and doc_key and doc_key in self.state.needs_review:
            raise KompasMcpError(Code.NEEDS_REVIEW, "the previous operation on this document has an unknown "
                                 "outcome", hint="call inspect_model on the document, compare with what you "
                                 "expected, then retry", details=self.state.needs_review[doc_key])
        async with self._lock:
            if self._proc is None or self._proc.returncode is not None:
                if self._proc is not None:  # died on its own
                    await self._restart_after_failure("worker exited")
                await self._start()
            if self._needs_reset and self.backend == "com":
                self._needs_reset = False
                try:
                    await self._roundtrip("reset_global_state", {}, 15.0)
                except KompasMcpError as e:
                    log.warning("reset_global_state after restart failed: %s", e)
            self.state.current_call = {"method": method, "since": time.time()}
            try:
                return await self._roundtrip(method, params, timeout or self.default_timeout,
                                             mutating=mutating, doc_key=doc_key)
            finally:
                self.state.current_call = None

    async def _roundtrip(self, method: str, params: dict[str, Any], timeout: float, *, mutating: bool = False,
                         doc_key: str | None = None) -> dict[str, Any]:
        assert self._proc and self._proc.stdin and self._proc.stdout
        self._next_id += 1
        rid = self._next_id
        payload = json.dumps({"id": rid, "method": method, "params": params}, ensure_ascii=False) + "\n"
        try:
            self._proc.stdin.write(payload.encode("utf-8"))
            await self._proc.stdin.drain()
            while True:
                line = await asyncio.wait_for(self._proc.stdout.readline(), timeout)
                if not line:
                    await self._restart_after_failure("worker EOF")
                    raise KompasMcpError(Code.KOMPAS_DISCONNECTED, "worker process exited unexpectedly",
                                         hint="retry; if it repeats, check that KOMPAS-3D is running")
                msg = json.loads(line)
                if msg.get("id") == rid:
                    break
        except asyncio.TimeoutError:
            op_id = f"{self.gen}-{rid}"
            if mutating and doc_key:
                self.state.needs_review[doc_key] = {"operation_id": op_id, "method": method,
                                                    "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
            await self._restart_after_failure(f"deadline {timeout}s exceeded in {method}")
            err = KompasMcpError(Code.TIMEOUT_UNKNOWN_OUTCOME,
                                 f"{method} did not finish in {timeout:.0f}s; the worker was restarted",
                                 hint="do not retry blindly: call doc_list and inspect_model first",
                                 details={"operation_id": op_id})
            self.state.last_error = err.to_dict()
            raise err from None
        except (BrokenPipeError, ConnectionResetError) as e:
            await self._restart_after_failure(f"pipe error {e}")
            raise KompasMcpError(Code.KOMPAS_DISCONNECTED, "lost connection to worker") from e
        if "error" in msg:
            err = KompasMcpError.from_dict(msg["error"])
            self.state.last_error = err.to_dict()
            if err.code is Code.KOMPAS_DISCONNECTED:
                await self._restart_after_failure("KOMPAS disconnected")
            raise err
        return msg["result"]

    def clear_review(self, doc_key: str) -> bool:
        return self.state.needs_review.pop(doc_key, None) is not None

    def info(self) -> dict[str, Any]:
        p = self._proc
        return {"worker_pid": p.pid if p and p.returncode is None else None, "gen": self.gen,
                "restarts": self.state.restarts, "needs_review": self.state.needs_review,
                "busy": self.state.current_call, "last_error": self.state.last_error}
