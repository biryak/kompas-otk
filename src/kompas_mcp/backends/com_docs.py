"""Documents: create / save / close, the geometry check and measuring, the title block (stamp) and reading a
document set from disk."""

from __future__ import annotations

import os
import re
import time
from typing import Any

import win32con
import win32gui

from ..errors import Code, KompasMcpError
from ..handles import DocRef
from . import doc_key
from .com_base import (
    DOC_TYPES,
    DOCS_2D,
    DOCS_3D,
    cast,
    clean,
    ksDocumentAssembly,
    ksDocumentDrawing,
    ksDocumentFragment,
    ksDocumentPart,
    ksDocumentSpecification,
    ksHideMessageNo,
    ksHideMessageYes,
    pythoncom,
    same_file,
    try_cast,
)

KIND_TO_TYPE = {v: k for k, v in DOC_TYPES.items() if k <= ksDocumentAssembly}


class DocOps:
    """Mixin for ComBackend: documents and the title block."""

    # ---------------------------------------------------------------- create / save / close
    def _orphans(self, want: int) -> list[Any]:
        """Empty, unchanged, unsaved documents of type `want` that appeared after a failed Documents.Add and were
        never handed out (KOMPAS creates them LATE — sometimes > 30 s after the error, live G12)."""
        if want not in self._late_add:
            return []
        known, issued = self._late_add[want], self._issued_docs
        return [kd for kd in self._iter_docs() if kd.DocumentType == want and kd.Reference not in known
                and kd.Reference not in issued and not kd.PathName and not kd.Changed]

    SHEET_FORMATS = {"A0": 0, "A1": 1, "A2": 2, "A3": 3, "A4": 4}

    def doc_create(self, kind: str, sheet: dict[str, Any] | None = None) -> dict[str, Any]:
        """Documents.Add with recovery from KOMPAS's transient failure (RPC_E_SERVERFAULT right after a series of
        saves; the document then appears LATE). Strategy: adopt an orphan from an earlier failed attempt if one
        exists; otherwise Add; on failure wait up to 15 s for the late document, then retry once. Failed attempts
        are remembered so their late documents get adopted by the next call instead of piling up."""
        import time
        self._guard_modal()
        if kind not in KIND_TO_TYPE:
            raise KompasMcpError(Code.VALIDATION,
                                 "kind must be part | assembly | drawing | fragment | specification")
        want = KIND_TO_TYPE[kind]
        warnings: list[str] = []
        d = None
        orphans = self._orphans(want)
        if orphans:
            d = orphans[0]
            warnings.append("reused an empty document KOMPAS created late after an earlier internal error")
        last_err: Exception | None = None
        # dbg_drawing_second: Add(drawing|fragment) FAILS whenever the ACTIVE document is 2D (and leaves a hidden
        # orphan that shows up later). With a part/assembly active it works. So make a 3D document active first
        # (an invisible one does not help); without any, use a visible temporary part and close it afterwards.
        temp = None
        if d is None and want in (1, 2, 3):
            act = self.app().ActiveDocument
            if act is not None and cast(act, "IKompasDocument").DocumentType in DOCS_2D:
                other = next((kd for kd in self._iter_docs() if kd.DocumentType in DOCS_3D), None)
                if other is not None:
                    other.Active = True
                else:
                    temp = cast(self.app().Documents.Add(4, True), "IKompasDocument")
        for attempt in range(2):
            if d is not None:
                break
            before = {kd.Reference for kd in self._iter_docs()}
            try:
                d = self.app().Documents.Add(want, True)
            except pythoncom.com_error as e:
                last_err = e
                self._late_add.setdefault(want, set()).update(before)
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline and not self._orphans(want):
                    pythoncom.PumpWaitingMessages()
                    time.sleep(0.5)  # perf-ok: waits up to 15 s for a component KOMPAS adds late
                found = self._orphans(want)
                if found:
                    d = found[0]
                    warnings.append("KOMPAS reported an internal error but created the document")
                else:
                    warnings.append(f"attempt {attempt + 1}: KOMPAS internal error")
        if temp is not None:
            temp.Close(0)
            if d is not None:
                cast(d, "IKompasDocument").Active = True
        if d is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not create the document: {last_err}",
                                 hint="KOMPAS is busy; retry in a minute (a late document will be reused)",
                                 details=self._kerr())
        kd0 = cast(d, "IKompasDocument")
        self._issued_docs.add(kd0.Reference)
        if not self._orphans(want):
            self._late_add.pop(want, None)
        if kind == "part":                     # what KOMPAS gives a new part (plan 09 П.11 / gap Ж9)
            try:
                from .. import template_material
                p7 = cast(cast(d, "IKompasDocument3D").TopPart, "IPart7")
                template_material.remember(clean(p7.Material), float(p7.Density))
            except (pythoncom.com_error, AttributeError, TypeError):
                pass
        out = {"backend": "com", "document": self._public(kd0),
               "note": "new, unsaved document; save it with doc_save(path=…)"}
        if sheet and kind == "drawing":
            out["sheet"] = self._set_sheet(kd0, sheet)
        if warnings:
            out["warnings"] = warnings
        return out

    def _set_sheet(self, kd: Any, sheet: dict[str, Any]) -> dict[str, Any]:
        """Format of the first sheet (s47: ISheetFormat is writable, ILayoutSheet.Update applies it). ГОСТ 2.301 /
        ГОСТ Р 2.104: an A4 sheet without multiplicity is portrait only."""
        fmt = str(sheet.get("format") or "A4").upper().replace("А", "A")
        if fmt not in self.SHEET_FORMATS:
            raise KompasMcpError(Code.VALIDATION, "format: A0 | A1 | A2 | A3 | A4")
        mult = int(sheet.get("multiplicity") or 1)
        orient = sheet.get("orientation") or ("portrait" if fmt == "A4" else "landscape")
        if fmt == "A4" and mult < 3 and orient == "landscape":
            raise KompasMcpError(Code.VALIDATION, "an A4 sheet is portrait only (the title block along the short "
                                 "side); A4x3 and longer may be landscape", changed="yes",
                                 hint="the drawing was created with the default sheet; ask the user")
        ls = kd.LayoutSheets.Item(0)
        f = ls.Format
        f.Format = self.SHEET_FORMATS[fmt]
        f.FormatMultiplicity = mult
        f.VerticalOrientation = orient == "portrait"
        if not ls.Update():
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS rejected the sheet format", changed="yes")
        f = kd.LayoutSheets.Item(0).Format
        return {"format": f"A{f.Format}" + (f"x{f.FormatMultiplicity}" if f.FormatMultiplicity > 1 else ""),
                "orientation": "portrait" if f.VerticalOrientation else "landscape",
                "width_mm": f.FormatWidth, "height_mm": f.FormatHeight}

    def _refuse_open_target(self, target: str) -> None:
        """pass 67 F-C9: KOMPAS keeps an open file — writing over it «succeeds» without writing."""
        if not os.path.exists(target):
            return
        for other in self._iter_docs():
            op = clean(other.PathName or "")
            if op and same_file(op, target):
                raise KompasMcpError(Code.VALIDATION, f"{target} is open in KOMPAS as a document "
                                     f"({self._public(other)['doc']}): it cannot be written over",
                                     hint="close it first (doc_close, with the user's agreement), then repeat",
                                     changed="no")

    SAVE_EXT = {ksDocumentDrawing: ".cdw", ksDocumentFragment: ".frw", ksDocumentSpecification: ".spw",
                ksDocumentPart: ".m3d", ksDocumentAssembly: ".a3d"}

    def _check_save_extension(self, kd: Any, path: str) -> None:
        """The extension follows the document's kind (acceptance set G-12): KOMPAS writes an assembly saved as .m3d
        without complaint, but its PathName stays empty, so spec_create then says «the assembly has never been saved».
        A suffix of ANOTHER known kind is refused; an unknown suffix is left to KOMPAS."""
        want = self.SAVE_EXT.get(int(kd.DocumentType))
        if want is None:
            return
        ext = os.path.splitext(path)[1].lower()
        other = next((DOC_TYPES.get(d, "document") for d, e in self.SAVE_EXT.items() if e == ext and e != want), None)
        if other is None:
            return
        kind = DOC_TYPES.get(int(kd.DocumentType), "document")
        article = "an" if kind[0] in "aeiou" else "a"
        article_o = "an" if other[0] in "aeiou" else "a"
        raise KompasMcpError(Code.VALIDATION,
                             f"{article} {kind} is saved as {want}, not {ext} ({ext} is {article_o} {other})",
                             hint=f"pass a path with {want}")

    def doc_save(self, doc: str, path: str | None = None) -> dict[str, Any]:
        """path=None: save in place. path: Save As (the document then lives at the new path — new handle).
        Overwrite rules are enforced by the server before this call."""
        self._guard_modal()
        d, _ = self._resolve(doc)
        self._guard_user_busy(d)
        kd = cast(d, "IKompasDocument")
        if kd.DocumentType in DOCS_3D:
            self._models_touched = True           # a saved model is what an open drawing asks about
        old_path = kd.PathName or None
        if path is None:
            if not old_path:
                raise KompasMcpError(Code.VALIDATION, "the document has never been saved", hint="pass path=")
            if kd.ReadOnly:
                raise KompasMcpError(Code.VALIDATION, "the document is open read-only")
            target = old_path
        else:
            target = path
            self._check_save_extension(kd, target)
            if not (old_path and same_file(old_path, target)):
                self._refuse_open_target(target)
        app = self.app()
        before = os.path.getmtime(target) if os.path.exists(target) else None
        with self._answering(app, ksHideMessageNo):   # no «file write error» box may block KOMPAS (finding 5)
            try:
                if path is None:
                    kd.Save()
                else:
                    kd.SaveAs(target)
            except pythoncom.com_error as e:
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not save: {e}",
                                     details=self._kerr()) from None
        ok = os.path.exists(target) and os.path.getsize(target) > 0 and (
            before is None or os.path.getmtime(target) > before)
        if not ok:
            raise KompasMcpError(Code.VERIFY_FAILED, "KOMPAS reported success but the file was not written",
                                 hint="check the folder permissions / free space and retry", details=self._kerr())
        out = {"backend": "com", "document": self._public(kd), "saved_to": target, "previous_path": old_path,
               "size_bytes": os.path.getsize(target),
               "note": "the handle changed" if path and (old_path or "").lower() != target.lower() else None}
        if kd.DocumentType in DOCS_3D:
            # pass 90 (F38-1): doc_create names an assembly «Сборка» and a part «Деталь» — several such documents give
            # specification/BOM rows nobody can tell apart; the file has just got a name, say it
            try:
                top = try_cast(kd, "IKompasDocument3D").TopPart
                nm = clean(cast(top, "IPart7").Name)
                if nm and re.fullmatch(r"(Сборка|Деталь)( \(\d+\))?", nm, re.IGNORECASE):
                    out.setdefault("warnings", []).append(
                        f"the document keeps its default name «{nm}»: rows of several such documents read alike in a "
                        "specification — set part_set_properties(name=…) before it goes into one")
            except (pythoncom.com_error, AttributeError, TypeError):
                pass
            drw = self._drawings_of(target)
            if drw:
                out["open_drawings"] = [x["doc"] for x in drw]
                out["warnings"] = ["open drawing(s) show this model and are now out of date: call drw_rebuild on "
                                   "each; KOMPAS may also ask «Перестроить чертеж?» when the user switches to one"]
        return out

    def doc_close(self, doc: str, save: bool = False, discard_changes: bool = False) -> dict[str, Any]:
        self._guard_modal()
        d, ref = self._resolve(doc)
        kd = cast(d, "IKompasDocument")
        info = self._public(kd)
        if kd.Changed and not save and not discard_changes:
            raise KompasMcpError(Code.CONFIRMATION_REQUIRED, "the document has unsaved changes",
                                 hint="ask the user: save (save=true) or discard (discard_changes=true)?",
                                 details=info)
        if save:
            self.doc_save(doc)
        shown_by: list[dict[str, Any]] = []
        if kd.DocumentType in DOCS_3D and kd.PathName:
            try:                                       # protocol 37: the open drawings that show this model
                shown_by = self._drawings_of(kd.PathName)
            except pythoncom.com_error:
                pass
        elif kd.DocumentType == ksDocumentSpecification:
            try:        # s195c: a specification closed while a drawing of its assembly is open — KOMPAS asks
                for a in self._attached(d):                # «Перестроить чертеж?» about that drawing a moment later
                    if str(a.get("file", "")).lower().endswith((".a3d", ".m3d")):
                        shown_by += self._drawings_of(a["file"])
            except pythoncom.com_error:
                pass
        held_by: list[str] = []
        if kd.DocumentType == ksDocumentPart and kd.Changed and not save:
            try:       # protocol 37 / false success: an open assembly keeps its component's changes in memory
                held_by = self._held_by_assemblies(kd.PathName)
            except pythoncom.com_error:
                pass
        closed, rebuilt = self._close_answering(kd)    # already saved above when save=True
        if closed is False:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS refused to close the document", details=self._kerr())
        # perf 3647802 P2: the faces / edges `select` kept for this document are COM references into a closed model
        for k in [k for k in self._topo if k[0] == ref.key]:
            del self._topo[k]
        out: dict[str, Any] = {"backend": "com", "closed": info}
        box = self.modal_dialog()
        if box:                               # said, not left behind silently
            out["warning"] = "KOMPAS shows a dialog after the close: ask the user to answer it"
            texts = " ".join(t for w in box.get("windows", []) for t in w.get("text", []))
            if "Сохранить изменения" in texts:
                # protocol 55 (lesson 7 steps 43, 50): it was «Сохранить изменения в …a3d?» — the assembly that
                # holds the part; saving the assembly BEFORE closing the part shows no box (probe A32)
                out["warning"] = ("KOMPAS asks to save an open document changed with this one (" + texts[:200] +
                                  "): the answer is the user's; next time doc_save that document before the close")
            out["modal_dialog"] = box
        if held_by:
            out["changes_kept_in_memory"] = True
            out["warnings"] = [f"the changes were NOT discarded: the open assembly {held_by} holds this part in "
                               "memory with them (doc_open shows them again, the file on disk is unchanged) — "
                               "close the assembly without saving, then open the part"]
        elif shown_by and not box and not rebuilt:
            # protocol 37 / false success: ok without a word, and «Перестроить чертеж?» appeared a moment later
            out["warnings"] = ["a drawing of this model is open: KOMPAS may ask «Перестроить чертеж?» a moment after "
                               "the close (kompas_status shows modal_dialog; the next call answers it)"]
            out["open_drawings"] = [x["doc"] for x in shown_by]
        if rebuilt:
            out["rebuilt_in_memory"] = rebuilt
            out["note"] = ("KOMPAS rebuilt these drawings to the changed model when they became active; their files "
                           "are not changed — save them or close them without saving")
        return out

    def _held_by_assemblies(self, path: str) -> list[str]:
        """Names of the open assemblies that have the file `path` as a top-level component."""
        want = os.path.normcase(os.path.abspath(path)) if path else ""
        out: list[str] = []
        if not want:
            return out
        for o in self._iter_docs():
            if o.DocumentType != ksDocumentAssembly:
                continue
            parts = cast(cast(o, "IKompasDocument3D").TopPart, "IPart7").Parts
            if any(os.path.normcase(os.path.abspath(clean(cast(parts.Part(i), "IPart7").FileName) or "?")) == want
                   for i in range(parts.Count)):
                out.append(clean(o.Name))
        return out

    def _close_tracked(self, d: Any) -> None:
        """Closes a document THROUGH doc_close (backlog-next A4, perf d41dc8b): the topology stores kept for it are
        dropped, «Перестроить чертеж?» is answered, a dialog left behind is said. For a document the server opened
        itself or one it is about to replace: whatever is unsaved is discarded."""
        self.doc_close(str(DocRef(self.gen, doc_key(self._identity(d)))), discard_changes=True)

    def _frames(self, kd: Any) -> list[int]:
        """The window handles of a document's frames (IDocumentFrame.GetHWND)."""
        try:
            frs = kd.DocumentFrames
            return [int(frs.Item(i).GetHWND()) for i in range(frs.Count)]
        except (pythoncom.com_error, AttributeError, TypeError):
            return []

    def _next_window(self, kd: Any) -> Any | None:
        """The document KOMPAS makes active when `kd` closes: the next one of its windows' siblings in z-order
        (they are children of «mdihost», the most recently active first — probe 24.11)."""
        mine = set(self._frames(kd))
        if not mine:
            return None
        by_hwnd = {h: o for o in self._iter_docs() for h in self._frames(o) if h not in mine}
        c = win32gui.GetWindow(win32gui.GetParent(next(iter(mine))), win32con.GW_CHILD)
        while c:
            if c in by_hwnd:
                return by_hwnd[c]
            c = win32gui.GetWindow(c, win32con.GW_HWNDNEXT)
        return None

    def _close_answering(self, kd: Any) -> tuple[Any, list[str]]:
        """Close a document without saving; «Да» to «Перестроить чертеж?» of the drawing KOMPAS makes active after
        it (Т.6, lesson 7, gap 9; the user's decisions 24.11 / 26.11.2026: the views follow the model IN MEMORY, the
        file is not touched). The question comes asynchronously, after Close returned — HideMessage around the
        call, activating or rebuilding the drawing first each missed some cases (probes 24–26.11) — so when the
        window made active next is a drawing, a box that appears within 0.5 s is answered through UI Automation
        (com_uia); one that comes later is answered by the next call's modal guard. Returns Close's answer and the
        drawings rebuilt in memory."""
        app = self.app()
        me = self._identity(kd)
        act = app.ActiveDocument
        nxt = self._next_window(kd) if act is not None and self._identity(act) == me else None
        start = len(self._rebuild_answered)
        with self._answering(app, ksHideMessageYes):
            closed = kd.Close(0)
        # perf 7f4dbfc P3: no wait when no model was changed or saved through the server and none open is changed
        changed = self._models_touched or any(o.Changed for o in self._iter_docs() if o.DocumentType in DOCS_3D)
        if closed is not False and changed and nxt is not None and nxt.DocumentType == ksDocumentDrawing:
            main = app.MainWindowHandle
            t0 = time.monotonic()
            while time.monotonic() - t0 < 0.5:
                if not win32gui.IsWindowEnabled(main):
                    self._answer_rebuild_boxes()
                    break
                time.sleep(0.05)   # perf-ok: KOMPAS asks «Перестроить чертеж?» from its queue after Close
        return closed, self._rebuild_answered[start:]
