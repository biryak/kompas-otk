"""Materials picked from KOMPAS's own handbook (source of truth, spike s07). Persisted per user so the
agent can re-assign them without the dialog. Only values that came out of KOMPAS are stored here."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from . import density_table
from .com.genpath import _Lock

LOCK_TIMEOUT_S = 10.0         # held for ~2 ms per add: poll every 20 ms, not gen_py's 0.2 s (perf b88bd8a)


def _default_path() -> Path:
    if os.environ.get("KOMPAS_MCP_MATERIALS_SEEN"):
        return Path(os.environ["KOMPAS_MCP_MATERIALS_SEEN"])
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "kompas-mcp" / "materials_seen.json"



def _replace(tmp: Path, path: Path, tries: int = 40) -> None:
    """os.replace with retries: on Windows it fails with PermissionError while another process is reading the
    file (a server starting up, select(kind='material')); such reads take milliseconds."""
    for i in range(tries):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.025)  # perf-ok: retries a file another process holds open


class SeenMaterials:
    def __init__(self, path: Path | None = None, table: Path | None = None):
        self.path = path or _default_path()
        self._table = table                     # None: the install's Sys/GRAPHIC.DNS (env KOMPAS_MCP_DENSITY_TABLE)
        self._items: dict[str, dict[str, Any]] = {}
        self._stamp: tuple[int, int] | None = None
        self._mu = threading.RLock()            # add runs in a thread, select in the event loop (perf 2cb828f)
        self._refresh()

    def _refresh(self, force: bool = False) -> None:
        """Re-read the file when another server process changed it: one server per AI session, and a material
        the user picked in one session must be selectable in the others without a restart."""
        with self._mu:
            self._refresh_locked(force)

    def _refresh_locked(self, force: bool) -> None:
        try:
            st = self.path.stat()
        except OSError:
            return
        stamp = (st.st_mtime_ns, st.st_size)
        if stamp == self._stamp and not force:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self._items = data
            self._stamp = stamp

    @staticmethod
    def make_id(name: str, density: float | None = None, source: str = "kompas_handbook") -> str:
        """Handbook entries are keyed by name ('kh-'); values read back from a model ('md-') are keyed by
        name AND density, so they can never overwrite or shadow a handbook entry."""
        if source == "kompas_handbook":
            return "kh-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
        return "md-" + hashlib.sha1(f"{name}|{density!r}".encode()).hexdigest()[:8]

    def add(self, name: str, density: float, source: str = "kompas_handbook", location: str = "") -> dict[str, Any]:
        """`location` — the ПОЛИНОМ handbook object (IMassInertiaParam7.MaterialLocation): assigning the material
        again restores the part's link to the handbook, as KOMPAS's own button does (s44)."""
        mid = self.make_id(name, density, source)
        item = {"material_id": mid, "kompas_name": name, "density_g_cm3": density, "source": source,
                "status": "kompas_handbook" if source == "kompas_handbook" else source,
                "seen_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        if location:
            item["polynom_location"] = location
        try:                                        # read-merge-write under a cross-process lock: two sessions
            lock = _Lock(self.path.parent, LOCK_TIMEOUT_S, 0.02)   # picking at once must not drop either
            self.path.parent.mkdir(parents=True, exist_ok=True)        # pick (perf cd42cc2)
            lock.__enter__()
        except (OSError, TimeoutError):
            lock = None                             # never fail a user's pick over the lock: merge without it
        self._mu.acquire()
        try:
            self._refresh(force=lock is not None)   # keep what other sessions picked meanwhile
            prev = self._items.get(mid)
            if prev and prev.get("density_g_cm3") != density:
                item["previous_density_g_cm3"] = prev.get("density_g_cm3")
            items = dict(self._items)               # copy, then swap: never change a dict search may iterate
            items[mid] = item
            self._items = items
            try:
                tmp = self.path.with_suffix(f".{os.getpid()}.tmp")      # several servers write it
                tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
                _replace(tmp, self.path)
                st = self.path.stat()
                self._stamp = (st.st_mtime_ns, st.st_size)
            except OSError:
                with contextlib.suppress(OSError):  # the file keeps its previous content
                    tmp.unlink(missing_ok=True)
        finally:
            self._mu.release()
            if lock is not None:
                lock.__exit__(None, None, None)
        return item

    def last_location(self) -> str:
        """The ПОЛИНОМ object picked last: the handbook opens there when the part has no handbook material."""
        self._refresh()
        items = [m for m in self._items.values() if m.get("polynom_location")]
        return max(items, key=lambda m: m.get("seen_at", ""))["polynom_location"] if items else ""

    def table(self) -> density_table.Table:
        """KOMPAS's density table (owner decision Р7): read on demand, cached by mtime, never stored in the file."""
        return density_table.load(self._table)

    def get(self, mid: str) -> dict[str, Any] | None:
        self._refresh()
        item = self._items.get(mid)
        if item is None and mid.startswith("gd-"):
            item = self.table().by_id.get(mid)
        return item

    def search(self, query: str, include_table: bool = True) -> list[dict[str, Any]]:
        """Seen materials first, then the density table's rows not already seen with the same name and density."""
        self._refresh()
        q = density_table.norm(query)
        items = self._items                         # a snapshot: add swaps the dict, never changes it in place
        out = [m for m in items.values()
               if not q or q in density_table.norm(m["kompas_name"]) or (query or "") == m["material_id"]]
        if include_table:
            have = {(m["kompas_name"], m["density_g_cm3"]) for m in items.values()}
            out += [m for m in self.table().search(query or "") if (m["kompas_name"], m["density_g_cm3"]) not in have]
        return out

    def verified_names(self) -> set[str]:
        """Names a material may carry without «MATERIAL_UNVERIFIED»: taken from a handbook or the density table.
        What was only READ off a model (source «model») proves nothing: it may have been typed by hand."""
        self._refresh()
        return {m["kompas_name"] for m in self._items.values() if m.get("source") != "model"} | self.table().names

    def knows(self, name: str, density: float) -> dict[str, Any] | None:
        """The entry with exactly this name and density (a seen one first), or None."""
        self._refresh()
        for m in self._items.values():
            if m["kompas_name"] == name and abs(float(m["density_g_cm3"]) - density) < 1e-9:
                return m
        for m in self.table().search(name):
            if m["kompas_name"] == name and abs(m["density_g_cm3"] - density) < 1e-9:
                return m
        return None
