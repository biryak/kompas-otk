"""Backends run INSIDE the worker process. They receive plain JSON params and return JSON-able dicts."""

from __future__ import annotations

import hashlib
from typing import Any, Protocol


def doc_key(identity: str) -> str:
    """Deterministic 8-hex key: same document -> same key across worker restarts (needs_review survives)."""
    return hashlib.sha1(identity.lower().encode("utf-8")).hexdigest()[:8]


class Backend(Protocol):
    """The methods every backend has (fake, replay, com). The COM backend has many more: the worker calls any
    public method by name, so a public method IS part of the RPC surface and helpers start with an underscore."""
    name: str
    gen: int

    def status(self) -> dict[str, Any]: ...
    def doc_list(self) -> dict[str, Any]: ...
    def doc_open(self, path: str, read_only: bool = True) -> dict[str, Any]: ...
    def inspect_model(self, doc: str, sections: list[str], page: int = 0) -> dict[str, Any]: ...
    def select(self, doc: str, selector: dict[str, Any]) -> dict[str, Any]: ...
    def selection_get(self, doc: str) -> dict[str, Any]: ...
    def view_capture(self, doc: str, size: int = 800, view: str = "current", fit: bool = False) -> dict[str, Any]: ...
    def reset_global_state(self) -> dict[str, Any]: ...


def make_backend(name: str, gen: int) -> Backend:
    if name == "fake":
        from .fake import FakeBackend
        return FakeBackend(gen)
    if name == "replay":
        from .replay import ReplayBackend
        return ReplayBackend(gen)
    if name == "com":
        from .com import ComBackend
        return ComBackend(gen)
    raise ValueError(f"unknown backend {name!r}")
