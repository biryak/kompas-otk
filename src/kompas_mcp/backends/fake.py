"""In-memory fake backend: exercises handles, errors, supervisor and tool plumbing without KOMPAS.
It does NOT compute geometry (critic-dev С10: a mock with metrics is a mini-CAD). Every response is
marked backend="fake" so it can never be mistaken for real data."""

from __future__ import annotations

import base64
import os
import time
from typing import Any

from ..errors import Code, KompasMcpError
from ..handles import DocRef, ObjRef, parse_doc
from . import doc_key

_PNG_1x1 = base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201e2213bc80000000049454e44ae426082")).decode()


class FakeBackend:
    name = "fake"

    def __init__(self, gen: int):
        self.gen = gen
        self.docs: dict[str, dict[str, Any]] = {}
        self.hide_message = 0
        self._add("C:\\fake\\Фланец.m3d", "part")

    def _add(self, path: str, kind: str) -> dict[str, Any]:
        key = doc_key(path)
        d = {"key": key, "path": path, "name": os.path.basename(path), "type": kind, "rev": 1,
             "tree": [{"name": "Начало координат", "type": "origin"}, {"name": "Эск_основание", "type": "sketch"},
                      {"name": "Основание", "type": "extrusion"}]}
        self.docs[key] = d
        return d

    def _doc(self, handle: str) -> dict[str, Any]:
        ref = parse_doc(handle, self.gen)
        if ref.key not in self.docs:
            raise KompasMcpError(Code.NOT_FOUND, f"document {handle} is not open", hint="call doc_list")
        return self.docs[ref.key]

    def _public(self, d: dict[str, Any]) -> dict[str, Any]:
        return {"doc": str(DocRef(self.gen, d["key"])), "name": d["name"], "path": d["path"], "type": d["type"],
                "active": True, "changed": False, "read_only": False}

    # --------------------------------------------------------------- API
    def status(self) -> dict[str, Any]:
        return {"backend": "fake", "connected": True, "gen": self.gen,
                "kompas": {"version": "fake", "build": 0, "pid": os.getpid()}, "modal_dialog": None,
                "documents": len(self.docs), "hide_message": self.hide_message}

    def reset_global_state(self) -> dict[str, Any]:
        self.hide_message = 0
        return {"backend": "fake", "reset": True}

    def doc_list(self) -> dict[str, Any]:
        return {"backend": "fake", "documents": [self._public(d) for d in self.docs.values()]}

    def doc_open(self, path: str, read_only: bool = True) -> dict[str, Any]:
        from .. import importer
        if importer.kind_of(path):
            d = self._add(path + ".m3d", "part")
            return {"backend": "fake", "document": self._public(d), "already_open": False,
                    "import": {"source": path, "format": importer.kind_of(path),
                               "source_units": importer.source_units(path)}}
        key = doc_key(path)
        d = self.docs.get(key) or self._add(path, "part" if path.lower().endswith(".m3d") else "drawing")
        return {"backend": "fake", "document": self._public(d)}

    def inspect_model(self, doc: str, sections: list[str], page: int = 0, sizes: bool = True) -> dict[str, Any]:
        d = self._doc(doc)
        out: dict[str, Any] = {"backend": "fake", "doc": doc, "revision": d["rev"]}
        if "tree" in sections:
            out["tree"] = [{"obj": str(ObjRef(DocRef(self.gen, d["key"]),
                                              '{"version":"0","type":"2","data":{"name":"%d | "}}' % i)),
                            "name": n["name"], "type": n["type"], "valid": True}
                           for i, n in enumerate(d["tree"])]
        if "mass" in sections:
            out["mass"] = {"note": "fake backend does not compute geometry"}
        return out

    def select(self, doc: str, selector: dict[str, Any]) -> dict[str, Any]:
        self._doc(doc)
        raise KompasMcpError(Code.CAPABILITY_MISSING, "fake backend has no geometry")

    def selection_get(self, doc: str) -> dict[str, Any]:
        self._doc(doc)
        return {"backend": "fake", "selected": []}

    def view_capture(self, doc: str, size: int = 800, view: str = "current", fit: bool = False,
                     sheet: int | None = None) -> dict[str, Any]:
        self._doc(doc)
        out = {"backend": "fake", "png_base64": _PNG_1x1, "width": 1, "height": 1}
        if view != "current" or fit:
            out.update({"view": view, "fit": fit, "user_view_restored": True})
        return out

    def material_pick(self, doc: str | None = None, start: str = "", timeout_s: float = 570.0) -> dict[str, Any]:
        if os.environ.get("KOMPAS_MCP_FAKE_PICK") == "cancel":
            return {"backend": "fake", "cancelled": True, "source": "polynom"}
        return {"backend": "fake", "cancelled": False, "source": "polynom", "material": "Сталь 45 ГОСТ 1050-2013",
                "density_g_cm3": 7.81, "location": "BOSimple***Material:00000000-0000-0000-0000-000000000045"}

    def material_apply(self, doc: str, material: str, density_g_cm3: float, location: str = "") -> dict[str, Any]:
        d = self._doc(doc)
        before = {"material": d.get("material", ""), "density_g_cm3": d.get("density", 7.85),
                  "material_location": d.get("location", "")}
        d["material"], d["density"], d["location"] = material, density_g_cm3, location
        d["rev"] += 1
        return {"backend": "fake", "op": "material_apply", "doc": doc,
                "receipt": {"rev_before": d["rev"] - 1, "rev_after": d["rev"],
                            "undo_entries": 0, "undo_supported": False,
                            "verification": "simulated", "before": before,
                            "after": {"material": material, "density_g_cm3": density_g_cm3,
                                      "material_location": location}}}

    # --------------------------------------------------------------- test hooks
    def export_one(self, doc: str, fmt: str, out_path: str, verify: bool = True, author: str = "",
                   organization: str = "", stl: dict[str, float] | None = None) -> dict[str, Any]:
        d = self._doc(doc)
        if fmt == "dxf":
            raise KompasMcpError(Code.CAPABILITY_MISSING, "DXF export is not available yet")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(f"fake {fmt} export of {d['name']}" + chr(10))
        return {"backend": "fake", "doc": doc, "format": fmt,
                "files": [{"path": out_path, "size_bytes": os.path.getsize(out_path)}], "source_unchanged": True}

    def doc_create(self, kind: str, sheet: dict[str, Any] | None = None) -> dict[str, Any]:
        d = self._add(f"unsaved:{len(self.docs) + 1}", kind)
        d["path"] = ""
        return {"backend": "fake", "document": self._public(d)}

    def doc_close(self, doc: str, save: bool = False, discard_changes: bool = False) -> dict[str, Any]:
        d = self._doc(doc)
        del self.docs[d["key"]]
        return {"backend": "fake", "closed": doc, "saved": save}

    def _test_sleep(self, seconds: float, set_hide_message: int | None = None) -> dict[str, Any]:
        if set_hide_message is not None:
            self.hide_message = set_hide_message
        time.sleep(seconds)  # perf-ok: the fake backend's simulated slow call
        return {"slept": seconds}

    def _test_crash(self) -> None:
        os._exit(3)
