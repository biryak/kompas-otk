"""Long-running jobs (PLAN §5 #7, #25): a job is a list of items run one by one in the background; every finished
item is a checkpoint (kept even if a later item fails or the worker restarts). Polled with job_status."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .errors import Code, KompasMcpError

MAX_JOBS = 50


@dataclass
class Job:
    id: str
    kind: str
    items: list[dict[str, Any]]
    status: str = "queued"  # queued | running | done | failed | partial
    created: float = field(default_factory=time.time)
    finished: float | None = None
    results: list[dict[str, Any]] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)     # said at the start, in every view (job_status too)
    task: asyncio.Task | None = None

    def view(self) -> dict[str, Any]:
        done = [r for r in self.results if r.get("ok")]
        failed = [r for r in self.results if not r.get("ok")]
        return {"job_id": self.id, "kind": self.kind, "status": self.status, "total": len(self.items),
                "done": len(done), "failed": len(failed), "pending": len(self.items) - len(self.results),
                "results": self.results, "elapsed_s": round((self.finished or time.time()) - self.created, 2),
                **self.extra, **({"warnings": [*self.warnings, *self.extra.get("warnings", [])]}
                                 if self.warnings else {})}


class Jobs:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}

    def start(self, kind: str, items: list[dict[str, Any]],
              run_item: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]],
              on_done: Callable[[Job], Awaitable[dict[str, Any] | None]] | None = None,
              warnings: list[str] | None = None) -> Job:
        if len(self._jobs) >= MAX_JOBS:  # forget the oldest finished jobs
            for jid in [j.id for j in sorted(self._jobs.values(), key=lambda j: j.created) if j.finished]:
                self._jobs.pop(jid)
                if len(self._jobs) < MAX_JOBS:
                    break
        if len(self._jobs) >= MAX_JOBS:  # plan 09 Х.8: all unfinished — the table grew without a bound
            raise KompasMcpError(Code.BUSY, f"{MAX_JOBS} jobs are still running",
                                 hint="wait for them (job_status) before starting another")
        job = Job(id=f"job-{uuid.uuid4().hex[:10]}", kind=kind, items=items, warnings=list(warnings or []))
        self._jobs[job.id] = job

        async def runner() -> None:
            job.status = "running"
            for it in items:
                try:
                    res = await run_item(it)
                    job.results.append({"ok": True, **it, **res})
                except KompasMcpError as e:
                    job.results.append({"ok": False, **it, "error": e.to_dict()})
                except Exception as e:  # noqa: BLE001
                    job.results.append({"ok": False, **it, "error": {"code": "INTERNAL", "message": str(e)}})
            ok_n = sum(1 for r in job.results if r["ok"])
            if on_done is not None:                      # e.g. the transfer manifest of an export
                try:
                    job.extra = await on_done(job) or {}
                except Exception as e:  # noqa: BLE001
                    job.extra = {"on_done_error": str(e)}
            job.status = "done" if ok_n == len(items) else ("failed" if ok_n == 0 else "partial")
            job.finished = time.time()

        job.task = asyncio.get_running_loop().create_task(runner())
        return job

    def get(self, job_id: str) -> Job:
        j = self._jobs.get(job_id)
        if j is None:
            raise KompasMcpError(Code.NOT_FOUND, f"unknown job {job_id!r}",
                                 hint="job ids live only as long as the server process")
        return j

    async def wait(self, job_id: str, timeout: float) -> Job:
        j = self.get(job_id)
        if j.task is not None and not j.task.done():
            try:
                await asyncio.wait_for(asyncio.shield(j.task), timeout)
            except TimeoutError:
                pass
        return j
