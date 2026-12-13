"""COM backend for KOMPAS-3D (API7, early binding). Runs on the worker's STA thread only.

Encodes phase-0 findings (docs/phase0/REPORT.md):
- attach-only via GetActiveObject; never Dispatch (would start a hidden, licence-consuming instance);
- reset HideMessage / open UndoContainers on attach (they survive a killed client);
- МЦХ cache freezes after the first read -> refresh via SetMaterial(same) with EnableUndo=False and
  restore the Changed flag, so read-only inspection leaves no Undo entry and no dirty flag;
- units are set explicitly (0 = centimetres / grams!);
- never call FindObjectById with an empty/garbage id (C++ exception inside KOMPAS).
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ..errors import Code, KompasMcpError
from ..handles import DocRef, parse_doc
from . import doc_key
from .api_uses import API_USES
from .com_asm import AsmOps, EmbodimentOps
from .com_asm_check import AsmCheckOps
from .com_asm_edit import AsmEditOps
from .com_base import (
    DOC_TYPES,
    DOCS_3D,
    GEN_PATH,
    INSTALL,
    MODS,
    as_list,
    cast,
    clean,
    ksCMEditUndo,
    ksHideMessageNo,
    ksHideMessageYes,
    pythoncom,
    same_file,
    try_cast,
)
from .com_display import DisplayOps
from .com_docs import DocOps
from .com_dof import DofOps
from .com_drawing_dims import DrawingDimOps
from .com_drawing_draw import DrawingDrawOps
from .com_drawing_edit import DrawingEditOps
from .com_drawing_model_dims import DrawingModelDimOps
from .com_drawing_notes import DrawingNoteOps
from .com_drawing_read import DrawingReadOps
from .com_drawing_refdes import DrawingRefdesOps
from .com_drawing_sections import DrawingSectionOps
from .com_drawing_views import DrawingViewOps
from .com_ecad import EcadOps
from .com_ecad_export import EcadExportOps
from .com_electrical import ElectricalOps
from .com_export import ExportOps
from .com_fasteners import FastenerOps
from .com_feature import FeatureOps
from .com_gost import GostOps
from .com_harness import HarnessOps
from .com_inspect import InspectOps
from .com_layout import LayoutOps
from .com_material import MaterialOps
from .com_measure import MeasureOps
from .com_own import _created as own_created
from .com_own import launch_mode, launching_since, own_instance, own_pids
from .com_part import PartOps
from .com_part_edges import PartEdgeOps
from .com_part_extrude import PartExtrudeOps
from .com_part_hole import PartHoleOps
from .com_part_pattern import PartPatternOps
from .com_part_read import PartReadOps
from .com_part_sketch import PartSketchOps
from .com_part_surface import PartSurfaceOps
from .com_pe3 import Pe3Ops
from .com_recalc import RecalcOps
from .com_review import ReviewOps
from .com_scheme import SchemeOps
from .com_select import SelectOps
from .com_sheet import SheetOps
from .com_sketch import SketchOps
from .com_sketch_constraints import SketchConstraintOps
from .com_sketch_state import SketchStateOps
from .com_spec import SpecOps
from .com_stage import StageOps
from .com_stamp import StampOps
from .com_te4 import Te4Ops
from .com_tech import TechOps
from .com_variables import VariableOps
from .com_vp import VpOps

# re-exported: tests and spikes take the cast helpers from here
__all__ = ["API_USES", "ComBackend", "as_list", "cast", "clean", "try_cast"]

# after .com_base: it isolates gen_py before pywin32's COM client is loaded
import win32api  # noqa: E402
import win32com.client  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
import win32process  # noqa: E402


def user_kompas(read_since: Any, read_owned: Any, read_procs: Any, created: Any) -> tuple[list[dict[str, Any]],
                                                                                        set[int], float | None]:
    """The KOMPAS processes that are not a parallel live run's own: read in the order launch mark -> notes ->
    processes (perf 137910a P2). The launcher writes the pid note BEFORE it removes the launch mark, so a launch
    that ends between two reads is still seen in one of them; read the other way round (notes first) it could end
    after the notes were read and before the marks were, and show up only as a process."""
    since = read_since()                           # the one a test is starting right now
    owned = read_owned()                           # instances of parallel live tests are not the user's
    procs = [p for p in read_procs() if p["pid"] not in owned]
    if since is not None and len(procs) > 1:
        fresh = {p["pid"] for p in procs if (created(p["pid"]) or 0) >= since - 1}
        procs = [p for p in procs if p["pid"] not in fresh] or procs
    return procs, owned, since

class _ComCore:
    name = "com"

    def __init__(self, gen: int):
        self.gen = gen
        self._app: Any = None
        self._topo: dict[tuple[str, int], list[Any]] = {}  # (doc key, rev) -> faces/edges
        # (doc key, sketch name) -> (revision, state) of a re-solved sketch (perf a69d15c P2)
        self._resolved_states: dict[tuple[str, str], tuple[Any, str]] = {}
        self._backed_up: dict[str, str] = {}  # doc key -> backup path (one backup per doc per worker)
        self._revs: dict[str, dict[str, Any]] = {}  # doc key -> {"fp": tree fingerprint, "n": revision}
        self._mass_stamps: dict[str, Any] = {}  # model path -> UpdateStamp the МЦХ cache holds (plan 09 П.8)
        # drawings KOMPAS rebuilt while doc_open opened them -> their fingerprint then (views, objects per view)
        self._rebuilt_on_open: dict[str, Any] = {}
        # doc_create: documents KOMPAS made LATE after a failed Documents.Add (type -> references known before
        # the attempt) and the ones already handed out
        self._late_add: dict[int, set] = {}
        self._issued_docs: set = set()
        self._k5_cache: tuple[Any, Any] | None = None   # (IApplication, API5 KompasObject)
        self._rebuild_answered: list[str] = []   # drawings «Перестроить чертеж?» was answered «Да» for (com_uia)
        self._assembly_not_opened: list[str] = []   # a specification's «Открыть сборку?» answered «Нет» (com_uia)
        self._not_rebuild_box: set[int] = set()  # owned windows read through UI Automation that were not it
        self._box_text: dict[int, str] = {}      # …and what they said, so MODAL_DIALOG can name the question
        self._library_error_answered = 0       # «Материалы и Сортаменты / класс не зарегистрирован» boxes answered OK
        self._models_touched = False             # a model was changed or saved through the server (perf 7f4dbfc P3)

    # ================================================================= connection
    def _kompas_processes(self) -> list[dict[str, Any]]:
        wmi = win32com.client.GetObject("winmgmts:")
        rows = wmi.ExecQuery("SELECT ProcessId, ParentProcessId, ExecutablePath FROM Win32_Process "
                             "WHERE Name='KOMPAS.exe'")
        procs = [{"pid": int(r.ProcessId), "parent": int(r.ParentProcessId), "exe": r.ExecutablePath} for r in rows]
        # KOMPAS spawns helper KOMPAS.exe children (seen during export, phase 3): they are not separate instances
        pids = {p["pid"] for p in procs}
        return [{"pid": p["pid"], "exe": p["exe"]} for p in procs if p["parent"] not in pids]

    def app(self) -> Any:
        if self._app is not None:
            return self._app
        if launch_mode() == "own":                     # tests in parallel: this process's own KOMPAS (s76)
            raw, k5raw, _pid = own_instance()
            app = cast(raw, "IApplication")
            try:
                cls = MODS["api5"].KompasObject
                k5 = cls(k5raw._oleobj_.QueryInterface(cls.CLSID, pythoncom.IID_IDispatch))
            except Exception:  # noqa: BLE001
                k5 = k5raw
            self._app = app
            self._k5_cache = (app, k5)                 # not GetActiveObject: that is the user's KOMPAS
            self.reset_global_state()
            return app
        procs, owned, since = user_kompas(launching_since, own_pids, self._kompas_processes, own_created)
        if len(procs) > 1 and any(time.time() - (own_created(p["pid"]) or 0) < 60 for p in procs):
            # perf 137910a P2: a parallel run's own KOMPAS that finished launching between the reads was neither
            # a launch mark nor a note — a young extra process: read once more after its note is written
            time.sleep(1.5)   # perf-ok: an own KOMPAS being launched writes its note
            procs, owned, since = user_kompas(launching_since, own_pids, self._kompas_processes, own_created)
        if not procs:
            raise KompasMcpError(Code.KOMPAS_NOT_RUNNING, "KOMPAS-3D is not running",
                                 hint="start KOMPAS-3D yourself; the server never starts it implicitly")
        if len(procs) > 1:
            raise KompasMcpError(Code.MULTIPLE_INSTANCES, f"{len(procs)} KOMPAS-3D processes are running (pids "
                                 f"{', '.join(str(p['pid']) for p in procs)}; own {sorted(owned)}, launching since "
                                 f"{since})",
                                 hint="close extra KOMPAS-3D windows so exactly one remains",
                                 details={"processes": procs})
        raw = win32com.client.GetActiveObject("KOMPAS.Application.7")
        app = cast(raw, "IApplication")
        pid = win32process.GetWindowThreadProcessId(app.MainWindowHandle)[1]
        if pid in owned:                               # s76: not in the ROT, so it should not come here at all
            raise KompasMcpError(Code.KOMPAS_NOT_RUNNING, "only a KOMPAS of a parallel live test is running",
                                 hint="start KOMPAS-3D yourself")
        exe = next((p["exe"] for p in procs if p["pid"] == pid), None)
        if exe and exe.lower() != str(INSTALL.exe).lower():
            raise KompasMcpError(Code.CAPABILITY_MISSING, f"running KOMPAS ({exe}) differs from the registered "
                                 f"one ({INSTALL.exe}) whose type libraries were loaded",
                                 hint="run the KOMPAS version registered for automation")
        self._app = app
        self.reset_global_state()
        return app

    def reset_global_state(self) -> dict[str, Any]:
        """PLAN §2: run on every attach. Returns what had to be fixed."""
        app = self._app
        if app is None:
            return {"reset": False, "reason": "not attached"}
        fixed: dict[str, Any] = {}
        if app.HideMessage != 0:
            fixed["HideMessage"] = app.HideMessage
            app.HideMessage = 0
        docs = app.Documents
        for i in range(docs.Count):
            d = docs.Item(i)
            for iface in ("IKompasDocument3D", "IKompasDocument2D1"):
                x = try_cast(d, iface)
                try:
                    if x is not None and x.UndoContainer:
                        x.UndoContainer = False
                        fixed.setdefault("UndoContainer", []).append(clean(x.Name if hasattr(x, "Name") else i))
                except pythoncom.com_error:
                    pass
        return {"reset": True, "fixed": fixed}

    def modal_dialog(self) -> dict[str, Any] | None:
        app = self.app()
        main = app.MainWindowHandle
        if win32gui.IsWindowEnabled(main):
            return None
        pid = win32process.GetWindowThreadProcessId(main)[1]
        found: list[dict[str, Any]] = []

        def texts(h: int) -> list[str]:
            """Static texts of a message box: the question itself (plan 09 П.8 — «Изменена модель … Перестроить
            чертеж?» read only as «КОМПАС-3D» in every answer). Read-only; nothing is clicked or sent."""
            out: list[str] = []

            def child(c: int, _: Any) -> bool:
                try:
                    if win32gui.GetClassName(c) == "Static":
                        t = clean(win32gui.GetWindowText(c)).strip()
                        if t and len(out) < 4:
                            out.append(t[:300])
                except win32gui.error:
                    pass
                return True
            try:
                win32gui.EnumChildWindows(h, child, None)
            except win32gui.error:
                pass
            return out

        def cb(h: int, _: Any) -> bool:
            cls = win32gui.GetClassName(h) if h != main else ""
            # user 11.12.2026: a fresh own KOMPAS gets a HIDDEN #32770 («Ошибка в приложении», the materials
            # library's «Класс не зарегистрирован») that disables the main window; an invisible modal box is still
            # a modal box and has to be described (and answered)
            if (h != main and (win32gui.IsWindowVisible(h) or cls == "#32770")
                    and win32process.GetWindowThreadProcessId(h)[1] == pid
                    and win32gui.GetWindow(h, win32con.GW_OWNER) == main):
                w = {"title": clean(win32gui.GetWindowText(h)), "class": cls}
                if not win32gui.IsWindowVisible(h):
                    w["hidden"] = True
                if w["class"] == "#32770":                       # a standard message box / dialog
                    t = texts(h)
                    if t:
                        w["text"] = t
                elif self._box_text.get(h):          # a WPF box: Win32 cannot read it, UI Automation did
                    w["text"] = [self._box_text[h]]
                found.append(w)
            return True

        win32gui.EnumWindows(cb, None)
        # «RoamingWindow» is KOMPAS's own transient WPF window shown while it converts/exports (spike s13). It is
        # not a dialog: NEVER close it — closing it crashed KOMPAS 30 s later (WPF Window.VerifyCanShow).
        dialogs = [w for w in found if w["title"] != "RoamingWindow"]
        if found and not dialogs:
            return {"open": True, "transient_busy": True, "windows": found,
                    "note": "KOMPAS is busy (internal progress window); retry shortly"}
        return {"open": True, "windows": found}

    @staticmethod
    def _answer_library_box(hwnd: int) -> str | None:
        """«Материалы и Сортаменты»: «Ошибка загрузки Справочника / Класс не зарегистрирован» — a NOTICE that the
        install's materials library cannot start (GUID 97315517-2996-4AE6-8820-FABF92A4A9AF, its .NET class no longer
        loads). It disables KOMPAS and stopped every call, so it is answered «OK»; nothing is changed by answering it
        and the server does not use that library. A ~#32770 box keeps its static texts and buttons as REAL child
        windows, so Win32 reads and clicks it even when the box is hidden (an own instance starts minimised, user
        11.12.2026). Returns the box's title when it was this box and the button was pressed, else None."""
        try:
            if win32gui.GetClassName(hwnd) != "#32770":
                return None
            texts: list[str] = []
            buttons: list[tuple[int, str]] = []

            def child(c: int, _: Any) -> bool:
                cls = win32gui.GetClassName(c)
                t = clean(win32gui.GetWindowText(c)).strip()
                if cls == "Static" and t:
                    texts.append(t)
                elif cls == "Button" and t:
                    buttons.append((c, t))
                return True
            win32gui.EnumChildWindows(hwnd, child, None)
            said = " ".join(texts)
            if "Ошибка загрузки Справочника" not in said:      # the specific box, not any COM "class not registered"
                return None
            for c, t in buttons:
                if t.upper() in ("OK", "ОК"):
                    # perf 9cd8414 P2: a cross-process SendMessage waits for KOMPAS's UI thread and would hang the
                    # worker forever exactly when that thread is stuck (the case this box comes from); 2 s at most
                    win32api.SetLastError(0)
                    res = win32gui.SendMessageTimeout(c, win32con.BM_CLICK, 0, 0, win32con.SMTO_ABORTIFHUNG, 2000)
                    if not click_sent(res, win32api.GetLastError()):
                        # not delivered (a stuck UI thread: ERROR_TIMEOUT) — the caller retries
                        from ..audit import write_ui_event
                        write_ui_event("library_error_box_click_timeout")
                        return None
                    return clean(win32gui.GetWindowText(hwnd)) or said[:160]
        except win32gui.error:
            return None
        return None

    def _answer_rebuild_boxes(self) -> list[str]:
        """«Да» to every «Перестроить чертеж?» KOMPAS shows now (com_uia; the user's decision 26.11.2026) and «Нет»
        to a specification's «Открыть сборку?» (it opens and changes nothing): the windows of this KOMPAS's process
        owned by its main window, read through UI Automation; any other window is left as it is. Returns the drawings
        answered for; the specification's question is counted in _assembly_not_opened."""
        app = self.app()
        main = app.MainWindowHandle
        if win32gui.IsWindowEnabled(main):
            return []
        from .com_uia import answer_rebuild_prompts, drawing_of
        pid = win32process.GetWindowThreadProcessId(main)[1]
        hs: list[int] = []
        # perf fd6806c P3: Windows gives a gone window's handle to a new one — forget the gone ones
        self._not_rebuild_box = {h for h in self._not_rebuild_box if win32gui.IsWindow(h)}
        self._box_text = {h: t for h, t in self._box_text.items() if h in self._not_rebuild_box}

        def cb(h: int, _: Any) -> bool:
            # perf 7f4dbfc P2: Win32 first — floating panels (the tree, «Параметры», libraries) are owned windows
            # too, and walking them through UI Automation took seconds. The question is an ENABLED window (a modal
            # box disables the rest) of a dialog's class and size; one read that was not it is not read again
            cls = win32gui.GetClassName(h) if h != main else ""
            if (h != main and h not in self._not_rebuild_box
                    and (win32gui.IsWindowVisible(h) or cls == "#32770")
                    and win32gui.IsWindowEnabled(h) and win32process.GetWindowThreadProcessId(h)[1] == pid
                    and win32gui.GetWindow(h, win32con.GW_OWNER) == main
                    and win32gui.GetWindowText(h) != "RoamingWindow"):     # never touch RoamingWindow (spike s13)
                left, top, right, bottom = win32gui.GetWindowRect(h)
                if (cls.startswith("HwndWrapper[") or cls == "#32770") and right - left < 900 and bottom - top < 600:
                    hs.append(h)
            return True
        win32gui.EnumWindows(cb, None)
        done = []
        declined = []
        libraries = []
        rest: list[int] = []
        for h in hs:                                         # the materials box first: Win32 clicks it even hidden
            said = self._answer_library_box(h)
            if said:
                libraries.append(said)
            else:
                rest.append(h)
        for r in answer_rebuild_prompts(rest):               # one PowerShell for all of them
            if r.get("pressed") and r.get("answer") == "no":
                declined.append(str(r.get("text") or "").strip()[:300])
            elif r.get("pressed") and r.get("answer") == "ok":
                # perf/user 11.12.2026: this install's «Материалы и Сортаменты» library fails at start («Класс не
                # зарегистрирован», GUID 97315517-…); the box disables KOMPAS and stopped every call. It is a
                # notice, nothing is changed by answering it; the server does not use that library.
                libraries.append(str(r.get("text") or "").strip()[:300])
            elif r.get("pressed"):
                done.append(drawing_of(r.get("text", "")) or "?")
            elif r.get("hwnd") and (r.get("text") or "").strip():
                # only a window that HAD text: one read before WPF drew it may still be the question (perf fd6806c)
                self._not_rebuild_box.add(int(r["hwnd"]))
                self._box_text[int(r["hwnd"])] = str(r["text"]).strip()[:300]
        self._rebuild_answered.extend(done)
        if libraries:
            self._library_error_answered += len(libraries)
            from ..audit import write_ui_event
            write_ui_event("library_error_box_answered_ok", count=len(libraries),
                           text=libraries[0][:120])
        if declined:
            self._assembly_not_opened.extend(declined)
        if done or declined:
            from ..audit import write_ui_event
            if done:
                write_ui_event("rebuild_box_answered_yes", drawings=done)
            if declined:
                write_ui_event("open_assembly_box_answered_no", count=len(declined))
        return done

    def _guard_modal(self) -> None:
        dlg = self.modal_dialog()
        if dlg:
            # «Перестроить чертеж?» is answered «Да», a specification's «Открыть сборку?» «Нет»; the rest stops the
            # call. The windows are read again whatever was answered: the second question rebuilds no drawing
            self._answer_rebuild_boxes()
            dlg = self.modal_dialog()
            if dlg:
                # A fresh own KOMPAS disables its main window while it starts up, and the install's materials box
                # («Материалы и Сортаменты / Ошибка загрузки Справочника») appears HIDDEN a few seconds in (user
                # 11.12.2026): sometimes it is there but empty at the first call. Answer it while it fills in.
                deadline = time.monotonic() + 10.0           # perf 9cd8414 P3: 30 s was the worst case per call
                while dlg and time.monotonic() < deadline:
                    ours = [w for w in dlg.get("windows", []) if w.get("class") == "#32770"]
                    if not ours or any(w.get("text") and "Ошибка загрузки Справочника" not in " ".join(w["text"])
                                       for w in ours):
                        break                                    # a box that is not this one: do not wait for it
                    time.sleep(0.4)  # perf-ok: waits for a starting KOMPAS's hidden box, only while it is disabled
                    self._answer_rebuild_boxes()
                    dlg = self.modal_dialog()
                if dlg and time.monotonic() >= deadline:
                    from ..audit import write_ui_event
                    write_ui_event("modal_wait_library_box")
        if dlg and any(str(w.get("class", "")).startswith("HwndWrapper[") and not w.get("text")
                       for w in dlg.get("windows", [])):
            # protocol 52 (Y58 [2]): MODAL_DIALOG named no text — UI Automation read the WPF box before WPF drew its
            # question (an empty read is not kept). One more read a moment later: a rebuild prompt is answered, any
            # other box is named
            time.sleep(0.4)  # perf-ok: only with a WPF box open whose text read empty
            self._answer_rebuild_boxes()
            dlg = self.modal_dialog()
        if dlg:
            said = " / ".join(t for w in dlg.get("windows", []) for t in w.get("text", []))
            rebuild = "ерестроить" in said
            # protocol 63 (lesson 30): «Перестроить сборку?» got the drawing's hint
            assembly = rebuild and "сборк" in said.lower()
            open_assembly = "Открыть сборку" in said
            raise KompasMcpError(
                Code.MODAL_DIALOG,
                "a modal dialog is open in KOMPAS-3D" + (f": «{said[:200]}»" if said else ""),
                hint=("KOMPAS asks whether to open the assembly a specification is linked to (its data need the "
                      "assembly rebuilt and saved): ask the user to answer it (Нет keeps the specification as it "
                      "is), then retry" if open_assembly else
                      "KOMPAS asks whether to rebuild an assembly whose components changed: ask the user to answer "
                      "it (Да takes the changed components in, Нет keeps the assembly as it is), then retry"
                      if assembly else
                      "KOMPAS asks whether to rebuild a drawing whose model changed: ask the user to answer it (Да "
                      "updates the views to the model, Нет keeps them), then retry" if rebuild
                      else "ask the user to close the dialog, then retry"), details=dlg)

    # ================================================================= documents
    def _identity(self, d: Any) -> str:
        path = d.PathName
        return path if path else f"unsaved:{d.Reference}"

    def _iter_docs(self):
        docs = self.app().Documents
        for i in range(docs.Count):
            d = docs.Item(i)
            if d is not None:          # closed meanwhile (by the user or another client): the list moved on
                yield cast(d, "IKompasDocument")

    def _public(self, d: Any) -> dict[str, Any]:
        app = self.app()
        active = app.ActiveDocument
        return {"doc": str(DocRef(self.gen, doc_key(self._identity(d)))), "name": clean(d.Name),
                "path": d.PathName or None, "type": DOC_TYPES.get(d.DocumentType, str(d.DocumentType)),
                "active": active is not None and active.Reference == d.Reference,
                "changed": bool(d.Changed), "read_only": bool(d.ReadOnly)}

    def _resolve(self, handle: str) -> tuple[Any, DocRef]:
        ref = parse_doc(handle, self.gen)
        for d in self._iter_docs():
            if doc_key(self._identity(d)) == ref.key:
                return d, ref
        raise KompasMcpError(Code.NOT_FOUND, f"document {handle} is not open (closed or saved under a new name?)",
                             hint="call doc_list to get current handles")

    def _top_part(self, d: Any) -> Any:
        d3 = try_cast(d, "IKompasDocument3D")
        if d3 is None:
            raise KompasMcpError(Code.VALIDATION, "this operation needs a part or assembly document")
        return d3, d3.TopPart

    def _rev(self, part: Any, key: str = "_", names: list[str] | None = None) -> int:
        """Model revision as seen by this worker. NOT IFeature7.UpdateStamp: it moves on every rebuild and on
        our own МЦХ refresh (spike dbg_stamp). Revision = counter that increases when the tree structure
        changes (external edits) and on every mutation we make (_bump). `names`: the cleaned tree names when the
        caller has just read them (the stage snapshot) — saves a walk over the tree, ≈0,4–1,3 s on G14."""
        import hashlib
        if names is None:
            names = [clean(cast(f, "IFeature7").Name)
                     for f in as_list(cast(part, "IFeature7").SubFeatures(0, False, False))]
        fp = hashlib.sha1("".join(names).encode("utf-8")).hexdigest()[:12]
        st = self._revs.setdefault(key, {"fp": fp, "n": 1})
        if st["fp"] != fp:
            st["fp"], st["n"] = fp, st["n"] + 1
        return st["n"]

    def _rev_restore(self, part: Any, key: str, n: int) -> None:
        """Pass 72 (A08, A12): a refused call whose features were deleted again left the tree as it was, yet the
        revision had moved twice (the snapshot with them, the one without) - answered changed "no", the caller's
        topo: handles were STALE_REF. The tree back as it was: its revision back too (the fingerprint read as _rev
        reads it)."""
        self._revs.pop(key, None)
        self._rev(part, key)
        self._revs[key]["n"] = n

    def _bump(self, key: str) -> None:
        st = self._revs.setdefault(key, {"fp": "", "n": 1})
        st["n"] += 1
        st["fp"] = ""  # force recompute of the fingerprint on next _rev

    # ================================================================= API
    def status(self) -> dict[str, Any]:
        app = self.app()
        ok, major, minor, release, build = app.GetSystemVersion()
        lm = try_cast(app, "IApplicationLicenseManager")
        pid = win32process.GetWindowThreadProcessId(app.MainWindowHandle)[1]
        return {"backend": "com", "connected": True, "gen": self.gen,
                "kompas": {"version": f"{major}.{minor}.{release}", "build": app.BuildNumber, "pid": pid,
                           "exe": str(INSTALL.exe), "variant": lm.KompasVariant if lm else None},
                "tlb_fingerprint": INSTALL.tlb_fingerprint()[:12], "gen_py": str(GEN_PATH),
                "modal_dialog": self.modal_dialog(), "documents": app.Documents.Count,
                "hide_message": app.HideMessage}

    def doc_list(self) -> dict[str, Any]:
        docs = [self._public(d) for d in self._iter_docs()]
        # perf caebf94: a document closed by the user or by Close(0) left its faces / edges in the topo cache; the
        # list is read anyway, so the cache keeps only the documents still open (no extra COM call)
        open_keys = {parse_doc(x["doc"], self.gen).key for x in docs}
        for k in [k for k in self._topo if k[0] not in open_keys]:
            del self._topo[k]
        return {"backend": "com", "documents": docs}

    def doc_open(self, path: str, read_only: bool = True) -> dict[str, Any]:
        self._guard_modal()
        from .. import importer
        if importer.kind_of(path):
            return self._import(path)
        for d in self._iter_docs():
            if d.PathName and d.PathName.lower() == path.lower():
                return {"backend": "com", "document": self._public(d), "already_open": True}
        is_2d = path.lower().endswith((".cdw", ".spw", ".frw"))
        try:
            if is_2d:
                # plan 09 П.8 / gap Б2: a drawing whose model changed asks «Перестроить чертеж?» while opening;
                # the call hung for 120 s (TIMEOUT_UNKNOWN_OUTCOME) until a human answered. «Да» here, as
                # drw_rebuild does (s18b): the views follow the model in memory, the file is not touched.
                # perf 665edd9 P2 (crash B 02.12 01:36: OpenDocumentEx WITH a window → OnMDIActivate →
                # DrawViewFromCache, inside this call): an own KOMPAS has no user to look — the drawing opens
                # invisible (s88: 40 opens, no fault, ×30 faster; s206: read, dimension, review, capture, save,
                # rebuild all work on it)
                visible = launch_mode() != "own"
                with self._answering(self.app(), ksHideMessageYes):
                    d = self.app().Documents.Open(path, visible, bool(read_only))
            else:
                d = self.app().Documents.Open(path, True, bool(read_only))
        except pythoncom.com_error as e:
            # plan 09 П.5 / gap А12 (protocol 09): COM error 0x80010105 while the document did open — later, and
            # read-only — and the answer was an error with changed=unknown. Look for it before saying anything.
            found = self._find_open(path, wait_s=5.0)
            if found is None:
                serverfault = (e.args[0] & 0xFFFFFFFF) == 0x80010105
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not open {path}: COM error {e.args[0]:#x}",
                                     hint=("an exception inside KOMPAS (RPC_E_SERVERFAULT): ask the user to save "
                                           "the work and restart KOMPAS, then open the file again" if serverfault else
                                           "KOMPAS may still be opening it: doc_list in a few seconds before trying "
                                           "again"), details=self._kerr(), changed="unknown") from None
            res = {"backend": "com", "document": self._public(found), "already_open": False,
                   "warning": f"KOMPAS answered with COM error {e.args[0]:#x}, but the document is open"}
            if (e.args[0] & 0xFFFFFFFF) == 0x80010105:      # RPC_E_SERVERFAULT (CRASHES.md item 4, crash B)
                res["warning"] += ("; 0x80010105 means an exception inside KOMPAS while it opened the file: the "
                                   "process survived but its state may be damaged — tell the user to save the "
                                   "work and restart KOMPAS soon")
            return self._read_only_note(res, found, read_only)
        if d is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not open {path}", details=self._kerr())
        kd = cast(d, "IKompasDocument")
        res = {"backend": "com", "document": self._public(kd), "already_open": False}
        if is_2d:
            try:
                rebuilt = bool(kd.Changed)
            except pythoncom.com_error:
                rebuilt = False
            if rebuilt:
                # gap Б3: drw_rebuild then refused this drawing for «unsaved changes» nobody made
                self._rebuilt_on_open[os.path.normcase(path)] = self._sheet_print(d)
                res["rebuilt_on_open"] = True
                res["note"] = ("KOMPAS rebuilt the drawing to its changed model while opening (answered «Да»): "
                               "the views are up to date in memory, the file is not saved")
        if path.lower().endswith(".a3d"):
            self._warn_foreign_components(d, path, res)
        return self._read_only_note(res, kd, read_only)

    def _warn_foreign_components(self, d: Any, path: str, res: dict[str, Any]) -> None:
        """Protocol 41 / false success: a COPY of an assembly opened with the components of the ORIGINAL (KOMPAS found
        the same names elsewhere) — ok and no word. A component whose file is not the same-named file next to the
        assembly, while that one exists, is named. Top level, at most 300 components."""
        here = os.path.dirname(path)
        try:
            parts = cast(d, "IKompasDocument3D").TopPart.Parts
            odd = []
            dirs: set[str] = set()                # folders the components were found in
            for i in range(min(int(parts.Count), 300)):
                f = clean(cast(parts.Part(i), "IPart7").FileName)
                if f and not f.startswith(">"):
                    dirs.add(os.path.dirname(f))
                near = os.path.join(here, os.path.basename(f))
                if f and os.path.isfile(near) and not same_file(f, near):
                    odd.append(f"{os.path.basename(f)} <- {f}")
        except (pythoncom.com_error, AttributeError):
            return
        # protocol 50 (lesson 30): a copy of an assembly in a folder WITHOUT its parts opened with the parts of the
        # original, ok and no word. Sign of a copy: the folders the parts came from hold an assembly of the SAME NAME
        # that is another file (a layout Project\Assemblies + Project\Parts has no such file and stays quiet)
        twin = next((os.path.join(dr, os.path.basename(path)) for dr in sorted(dirs)
                     if os.path.normcase(os.path.abspath(dr)) != os.path.normcase(os.path.abspath(here))
                     and os.path.isfile(os.path.join(dr, os.path.basename(path)))
                     and not same_file(os.path.join(dr, os.path.basename(path)), path)), None)
        if twin and not odd:
            res.setdefault("warnings", []).append(
                f"this assembly is a copy of {twin}: its {len(dirs)} component folder(s) lie elsewhere, the parts "
                "come from the original — a copy of an assembly must come with its parts")
        if odd:
            res.setdefault("warnings", []).append(
                f"{len(odd)} component(s) were taken from another folder although a file of the same name lies next "
                f"to the assembly: {'; '.join(odd[:5])}. A copy of an assembly must come with its parts; check the "
                "paths in inspect_model(sections=['components'])")

    def _find_open(self, path: str, wait_s: float = 0.0) -> Any:
        """The open document with this path, waiting up to wait_s for KOMPAS to finish opening it."""
        import time
        end = time.monotonic() + wait_s
        while True:
            for d in self._iter_docs():
                try:
                    if d.PathName and d.PathName.lower() == path.lower():
                        return d
                except pythoncom.com_error:
                    continue
            if time.monotonic() >= end:
                return None
            time.sleep(0.5)  # perf-ok: polls for the document KOMPAS opens, up to its deadline

    @staticmethod
    def _read_only_note(res: dict[str, Any], kd: Any, read_only: bool) -> dict[str, Any]:
        try:
            ro = bool(kd.ReadOnly)
        except pythoncom.com_error:
            return res
        if not read_only and ro:
            res["read_only_note"] = ("asked for editing, but KOMPAS opened it read-only (the file is locked by "
                                     "another program or user, or is write-protected): edits will be refused")
        return res

    def _import(self, path: str) -> dict[str, Any]:
        """STEP/IGES -> new KOMPAS part from a staging copy (spike s10b). The source file is only read."""
        from .. import importer
        if not os.path.isfile(path):              # pass 67 F67-A5: was INTERNAL FileNotFoundError
            raise KompasMcpError(Code.NOT_FOUND, f"no file {path}", changed="no",
                                 hint="check the path and the file name")
        units = importer.source_units(path)
        staged = importer.stage(path)
        d = self.app().Documents.Open(str(staged), True, False)
        if d is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not import {Path(path).name}",
                                 details=self._kerr())
        kd = cast(d, "IKompasDocument")
        pub = self._public(kd)
        info: dict[str, Any] = {"source": path, "format": importer.kind_of(path), "source_units": units,
                                "kompas_copy": kd.PathName or None,
                                "note": "a new model converted to mm; the source file was not modified. The copy "
                                        "lives in a temporary folder: ask the user where to save it."}
        try:
            rep = self.inspect_model(pub["doc"], ["tree", "bbox", "mass"])
            info.update({"bbox_mm": rep.get("bbox_mm"), "volume_mm3": rep.get("mass", {}).get("volume_mm3"),
                         "bodies": [t["name"] for t in rep.get("tree", [])][1:]})
        except KompasMcpError as e:  # assemblies etc.: report the import anyway
            info["inspect_error"] = e.message
        if not units:
            info["warning"] = "length units not found in the file header; KOMPAS defaults were used"
        self._clear_translator_marking(kd, info)
        return {"backend": "com", "document": pub, "already_open": False, "import": info}

    _TRANSLATOR_RE = re.compile(r"translator|open\s*cascade|step\s+processor|ST-DEVELOPER", re.I)

    def _clear_translator_marking(self, kd: Any, info: dict[str, Any]) -> None:
        """A STEP written by FreeCAD / Open CASCADE carries «Open CASCADE STEP translator …» where KOMPAS reads the
        designation (seen on a 47-part import): clear it in the NEW model — a designation is never invented."""
        try:
            if kd.DocumentType not in DOCS_3D:
                return
            part = cast(cast(kd, "IKompasDocument3D").TopPart, "IPart7")
            mark = clean(part.Marking)
            if mark and self._TRANSLATOR_RE.search(mark):
                part.Marking = ""
                part.Update()
                info["cleared_marking"] = mark[:80]
                info["note"] += " The designation held the exporter's name and was cleared: take it from the user."
        except pythoncom.com_error:
            pass

    def _kerr(self) -> dict[str, Any]:
        try:
            e = self.app().KompasError
            if not e.Code:
                # protocol 60 (B75): a refusal showed KOMPAS's «Успешное завершение» — its last error is not set
                return {"code": 0, "description": "KOMPAS gave no reason (its last error reads «success»)"}
            return {"code": e.Code, "description": clean(e.Description)}
        except Exception:  # noqa: BLE001
            return {}

    def _guard_user_busy(self, d: Any) -> None:
        # Live-verified with the user (spike s08, 13.11.2026): IsActiveProcessRunning turns True while the user
        # is in a sketch, has an operation's parameter panel open, or runs any command; EditObject is set only
        # when an existing feature is being edited. Both clear immediately on finish/cancel.
        kd1 = cast(d, "IKompasDocument1")
        if kd1.IsActiveProcessRunning:
            raise KompasMcpError(Code.USER_BUSY, "the user is running a command in this document",
                                 hint="ask the user to finish or cancel the current command, then retry")
        act = self.app().ActiveDocument
        if act is not None and act.Reference != d.Reference:
            ak1 = try_cast(act, "IKompasDocument1")
            if ak1 is not None and ak1.IsActiveProcessRunning:
                raise KompasMcpError(Code.USER_BUSY, "the user is running a command in another document",
                                     hint="ask the user to finish or cancel the current command, then retry")
        d31 = try_cast(d, "IKompasDocument3D1")
        if d31 is not None and d31.EditObject is not None:
            raise KompasMcpError(Code.USER_BUSY, "the user is editing a sketch/feature in this document",
                                 hint="ask the user to finish editing, then retry")

    @staticmethod
    def _backup_dirs() -> list[Any]:
        import os
        import tempfile
        from pathlib import Path
        dirs = []
        if os.environ.get("KOMPAS_MCP_BACKUP_DIR"):
            dirs.append(Path(os.environ["KOMPAS_MCP_BACKUP_DIR"]))
        dirs.append(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "kompas-mcp" / "backup")
        dirs.append(Path(tempfile.gettempdir()) / "kompas-mcp-backup")
        return dirs

    def _backup_once(self, d: Any, part: Any, key: str) -> str | None:
        """PLAN §4: copy of the document FROM MEMORY (incl. unsaved edits) before the first mutation.

        Spike dbg_backup*: IPart7.SaveAs returns True even when KOMPAS failed to write the file, and the
        failure is a MODAL dialog («Ошибка записи файла») that blocks KOMPAS. Hence: HideMessage around the
        call, verify the file on disk, fall back to the next folder, refuse to mutate if nothing worked."""
        if key in self._backed_up:
            return self._backed_up[key]
        import datetime
        from pathlib import Path
        stem = re.sub(r"[^\w\-]+", "_", Path(d.PathName).stem if d.PathName else "unsaved")[:60]
        ext = ".a3d" if DOC_TYPES.get(cast(d, "IKompasDocument").DocumentType) == "assembly" else ".m3d"
        name = f"{stem}-{key}-{datetime.datetime.now():%Y%m%d-%H%M%S}{ext}"
        app = self.app()
        tried = []
        for folder in self._backup_dirs():
            target = folder / name
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                tried.append({"folder": str(folder), "error": str(e)})
                continue
            with self._answering(app, ksHideMessageNo):   # never leave KOMPAS blocked by an error box
                api_ok = bool(part.SaveAs(str(target)))  # PathName of the user's doc is not changed
            if target.is_file() and target.stat().st_size > 0:
                self._backed_up[key] = str(target)
                return str(target)
            tried.append({"folder": str(folder), "api_result": api_ok, "file_written": False})
        raise KompasMcpError(Code.KOMPAS_ERROR, "could not write a backup copy of the document; refusing to modify "
                             "the model", hint="set KOMPAS_MCP_BACKUP_DIR to a folder KOMPAS-3D can write to",
                             details={"tried": tried, "kompas_error": self._kerr()})

    @staticmethod
    def _views(d: Any) -> Any:
        """The views collection (IViews) of a drawing / fragment."""
        return cast(cast(d, "IKompasDocument2D").ViewsAndLayersManager, "IViewsAndLayersManager").Views

    @staticmethod
    @contextmanager
    def _answering(app: Any, answer: int) -> Iterator[None]:
        """While this runs KOMPAS answers its own message boxes itself (ksHideMessageYes / ksHideMessageNo), so a
        question or an error box cannot block it; the previous setting comes back afterwards."""
        prev = app.HideMessage
        app.HideMessage = answer
        try:
            yield
        finally:
            app.HideMessage = prev

    @staticmethod
    @contextmanager
    def _undo_2d(d: Any) -> Iterator[None]:
        """Everything done inside is ONE Ctrl+Z in a drawing / fragment (IKompasDocument2D1.UndoContainer). A
        document without that interface is left as it is."""
        d2 = try_cast(d, "IKompasDocument2D1")
        if d2 is not None:
            d2.UndoContainer = True
        try:
            yield
        finally:
            if d2 is not None:
                d2.UndoContainer = False

    @staticmethod
    def _undo_barrier(part: Any) -> None:
        """Net-zero UNDOABLE change. Call it inside the same UndoContainer as an edit that KOMPAS does not record
        in Undo (SetMaterial, renaming, variable values): the user's next Ctrl+Z then consumes this barrier instead
        of silently undoing their PREVIOUS operation (spikes dbg_edit_undo/dbg_undo_barrier).
        A temporary auxiliary plane is created and deleted (both recorded). The former Marking -> temp -> original
        toggle rewrote the BASE marking of a part with embodiments to '…-01' (phase 5, G17)."""
        ag = cast(part, "IAuxiliaryGeomContainer")
        pl = cast(ag.Planes3D.Add(14), "IPlane3DByOffset")  # o3d_planeOffset
        pl.BasePlane = part.DefaultObject(1)                # XY
        pl.Offset = 0.0
        cast(pl, "IModelObject").Update()
        cast(pl, "IFeature7").Delete()

    def _undo_once(self, d: Any) -> None:
        frame = d.DocumentFrames(0)
        frame.ExecuteKompasCommand(ksCMEditUndo, False)


ERROR_TIMEOUT = 1460                        # winerror ERROR_TIMEOUT (a SendMessageTimeout that nobody answered)


def click_sent(result: Any, last_error: int) -> bool:
    """Whether a cross-process SendMessageTimeout really delivered the click. pywin32 returns (ret, lresult): ret is
    nonzero when the message went through, while lresult is the window proc's own answer and BM_CLICK answers 0 — so
    the SECOND element must not be read as the flag (the earlier code looked at GetLastError alone and could not tell a
    delivered click from a stuck UI thread). ERROR_TIMEOUT (1460) means the target did not answer."""
    ret = result[0] if isinstance(result, (tuple, list)) and result else result
    try:
        return bool(int(ret or 0)) and int(last_error or 0) != ERROR_TIMEOUT
    except (TypeError, ValueError):
        return False


class ComBackend(DrawingViewOps, DrawingSectionOps, DrawingReadOps, DrawingEditOps, DrawingDimOps, DrawingModelDimOps,
                 DrawingDrawOps, DrawingNoteOps, DrawingRefdesOps, LayoutOps, ReviewOps, SpecOps, ExportOps,
                 EmbodimentOps, AsmOps, AsmEditOps, AsmCheckOps, EcadOps, EcadExportOps, ElectricalOps, Pe3Ops, VpOps,
                 SchemeOps, Te4Ops, HarnessOps, DocOps,
                 MeasureOps, StampOps, DisplayOps, SketchOps, SketchConstraintOps, SketchStateOps, FeatureOps,
                 VariableOps, DofOps,
                 FastenerOps, GostOps, SheetOps, TechOps, PartOps, PartSketchOps, PartExtrudeOps, PartEdgeOps,
                 PartPatternOps, PartSurfaceOps, PartHoleOps, PartReadOps, RecalcOps, MaterialOps, InspectOps,
                 SelectOps, StageOps, _ComCore):
    """All backend operations: _ComCore plus one mixin per subject (no name is defined twice)."""
