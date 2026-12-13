"""R3 blocker 1 (lesson 17, «Приёмы работы» урок 5): the mode «Пересчёт размеров» of an assembly (spike s168).

IKompasDocument3D1.Document3DManager -> IToleranceRecalcsManager (an additional interface of the manager). Three
built-in recalcs (lower / middle / upper limit of every tolerance) and the user ones, each a list of components with
the limit it takes. ToleranceMode = «Пересчитать с учётом допусков»: the model is rebuilt at the current recalc, the
dimensions of the sketches move to the limits and the components with them. All of it lives in the FILE (mode,
current recalc, the user recalcs) and no Undo entry is made; KOMPAS has no call that deletes a recalc.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import cast, clean, pythoncom, try_cast

LIMITS = {"lower": 1, "upper": 2, "middle": 3}      # ksToleranceRecalcsEnum: ksTRLowerLimit, ksTRTopLimit, ksTRMiddle
LIMIT_NAMES = {v: k for k, v in LIMITS.items()}
SYSTEM_RECALCS = {10881: "lower", 10875: "middle", 10876: "upper"}   # ids of the three built-in recalcs (s168)
BBOX_LIMIT = 40                                      # components whose boxes the answer lists


def parse_recalc(spec: Any) -> tuple[str, Any]:
    """The `tolerance_recalc` argument: ('system', 'upper') | ('named', name) | ('set', {component: limit})."""
    if isinstance(spec, dict) and spec:
        bad = {k: v for k, v in spec.items() if v not in LIMITS}
        if bad:
            raise KompasMcpError(Code.VALIDATION, f"tolerance_recalc: a limit is upper | lower | middle, got {bad}",
                                 changed="no")
        return "set", {str(k): str(v) for k, v in spec.items()}
    if isinstance(spec, str) and spec.strip():
        s = spec.strip()
        return ("system", s.lower()) if s.lower() in LIMITS else ("named", s)
    raise KompasMcpError(Code.VALIDATION, "tolerance_recalc: 'upper' | 'lower' | 'middle', the name of a recalc "
                         "of the model, or {component: limit}", changed="no")


def find_user_recalc(rows: list[dict[str, Any]], want: dict[str, str]) -> dict[str, Any] | None:
    """The user recalc that gives exactly these components exactly these limits (a recalc made earlier is reused:
    KOMPAS cannot delete one, so every call would otherwise add another)."""
    for r in rows:
        items = r.get("items")
        if items is not None and {i["name"]: i["limit"] for i in items} == want and len(items) == len(want):
            return r
    return None


class RecalcOps:
    """Mixin for ComBackend: the recalc section of inspect_model and asm_check_collisions(tolerance_recalc=…)."""

    def _recalc_manager(self, d: Any) -> Any:
        mgr = try_cast(cast(d, "IKompasDocument3D1").Document3DManager, "IToleranceRecalcsManager")
        if mgr is None:
            raise KompasMcpError(Code.CAPABILITY_MISSING, "this KOMPAS gives no recalc manager for the document",
                                 changed="no")
        return mgr

    @staticmethod
    def _item_name(o: Any) -> str:
        for iface in ("IPart7", "IVariable7"):
            c = try_cast(o, iface)
            if c is not None:
                try:
                    return clean(c.Name)
                except pythoncom.com_error:
                    break
        return "?"

    def _recalc_rows(self, mgr: Any) -> list[dict[str, Any]]:
        cur = mgr.CurrentRecalc
        cur_id = cur.Id if cur is not None else None
        rows = []
        for i in range(mgr.RecalcsCount):
            r = mgr.GetRecalc(i)
            row: dict[str, Any] = {"name": clean(r.Name), "id": r.Id, "current": r.Id == cur_id}
            if r.Id in SYSTEM_RECALCS:
                row["limit"] = SYSTEM_RECALCS[r.Id]
            else:
                row["items"] = [{"name": self._item_name(r.Item(k)), "limit": LIMIT_NAMES.get(r.RecalcType(k), "?")}
                                for k in range(r.ItemsCount)]
            rows.append(row)
        return rows

    def _recalcs_section(self, d: Any) -> dict[str, Any]:
        """inspect_model(sections=['recalcs']): the mode, the current recalc and every recalc of the assembly."""
        mgr = self._recalc_manager(d)
        rows = self._recalc_rows(mgr)
        return {"tolerance_mode": bool(mgr.ToleranceMode),
                "current": next((r["name"] for r in rows if r["current"]), None), "recalcs": rows}

    def _recalc_target(self, mgr: Any, top: Any, spec: Any, read_only: bool) -> tuple[Any, dict[str, Any]]:
        """The recalc object to use and what is to be said about it. kind 'set' finds a user recalc with these
        limits or ADDS one (the only write of the check that stays)."""
        kind, val = parse_recalc(spec)
        rows = self._recalc_rows(mgr)
        names = [r["name"] for r in rows]
        if kind in ("system", "named"):
            row = next((r for r in rows if (r.get("limit") == val if kind == "system" else r["name"] == val)), None)
            if row is None:
                raise KompasMcpError(Code.NOT_FOUND, f"no recalc {val!r} in the model", details={"recalcs": names},
                                     hint="inspect_model(sections=['recalcs']) lists them", changed="no")
            return mgr.GetRecalc(rows.index(row)), {"recalc": row["name"], "kind": "system" if "limit" in row
                                                    else "user", **({"limit": row["limit"]} if "limit" in row
                                                                    else {"items": row["items"]})}
        parts = top.Parts
        comps: dict[str, list[Any]] = {}
        for i in range(parts.Count):
            p = parts.Part(i)
            comps.setdefault(clean(cast(p, "IPart7").Name), []).append(p)
        bad = sorted(n for n in val if len(comps.get(n, [])) != 1)
        if bad:
            raise KompasMcpError(Code.NOT_FOUND if any(n not in comps for n in bad) else Code.VALIDATION,
                                 f"tolerance_recalc: no single component named {bad}",
                                 details={"components": sorted(comps)}, changed="no",
                                 hint="the names are inspect_model(sections=['components'])[].name; two components "
                                      "with one name cannot be told apart here")
        have = find_user_recalc(rows, val)
        if have is not None:
            return mgr.GetRecalc(rows.index(have)), {"recalc": have["name"], "kind": "user", "reused": True,
                                                     "items": have["items"]}
        if read_only:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only: a new user recalc would be "
                                 "written into it", hint="use a recalc that exists (inspect_model "
                                 "sections=['recalcs']) or doc_open with read_only=false after the user agrees",
                                 changed="no")
        r = mgr.AddRecalc()
        name = clean(r.Name)
        try:
            for n in val:
                if not r.AddItems(comps[n][0]):
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not take {n} into the recalc",
                                         details=self._kerr())
            got = [self._item_name(r.Item(k)) for k in range(r.ItemsCount)]
            for k, n in enumerate(got):
                r.SetRecalcType(k, LIMITS[val[n]])
            back = {n: LIMIT_NAMES.get(r.RecalcType(k)) for k, n in enumerate(got)}
            if back != val:
                raise KompasMcpError(Code.VERIFY_FAILED, "the limits did not read back as written",
                                     details={"wanted": val, "read": back})
        except KompasMcpError as e:
            e.changed = "yes"
            e.hint = (f"the recalc «{name}» was added to the model before this failed and cannot be deleted "
                      "through the API: the user removes it (Управление → Пересчёт размеров) or closes the "
                      "document without saving")
            raise
        out = {"recalc": name, "kind": "user", "created": True,
               "items": [{"name": n, "limit": val[n]} for n in got], "before_names": names}
        left = sorted(n for n in comps if n not in val)
        if left:
            # protocol 52 (lesson 17, D17b): {"Корпус": "lower"} was taken silently — a recalc of ONE component was
            # added for good, the other kept its nominal sizes
            out["warning"] = (f"the new recalc «{name}» takes only {sorted(val)}: {left} keep their nominal sizes. "
                              "If they should take a limit too, name every component — the recalc stays in the model")
        return r, out

    def _recalc_current(self, d: Any, d3: Any, top: Any, spec: Any) -> dict[str, Any]:
        """Lesson 17 steps 18, 23, 24 (protocol 56): a recalc made CURRENT (or a user one made) with the mode left as
        it is — the lesson picks it first and switches the mode on later."""
        mgr = self._recalc_manager(d)
        target, info = self._recalc_target(mgr, top, spec, bool(cast(d3, "IKompasDocument").ReadOnly))
        target.Current = True
        cur = mgr.CurrentRecalc
        if cur is None or cur.Id != target.Id:
            raise KompasMcpError(Code.VERIFY_FAILED, "the recalc did not become current", changed="yes")
        return {**info, **self._recalcs_section(d)}

    def _recalc_keep(self, d: Any, d3: Any, top: Any, spec: Any) -> dict[str, Any]:
        """Lesson 17 steps 18, 19, 22, 25 (protocol 52): «Пересчёт размеров» made CURRENT and the mode left ON, as the
        lesson does it (asm_check_collisions puts it back after its check). spec: 'upper' | 'lower' | 'middle' | the
        name of a recalc | {component: limit} | 'off' (the mode off, the current recalc kept). KOMPAS rebuilds at
        it; drawings of it follow at drw_rebuild."""
        mgr = self._recalc_manager(d)
        if spec in ("off", None, False):
            if not self._set_mode(mgr, False):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not switch the recalc mode off",
                                     details=self._kerr())
            return {"tolerance_mode": False, **self._recalcs_section(d)}
        target, info = self._recalc_target(mgr, top, spec, bool(cast(d3, "IKompasDocument").ReadOnly))
        if bool(mgr.ToleranceMode):
            self._set_mode(mgr, False)         # s168: a current recalc set while the mode is on rebuilds for nothing
        target.Current = True
        if not self._set_mode(mgr, True):
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not switch the recalc mode on", details=self._kerr())
        cur = mgr.CurrentRecalc
        if cur is None or cur.Id != target.Id:
            raise KompasMcpError(Code.VERIFY_FAILED, "the recalc did not become current", changed="yes")
        return {**info, **self._recalcs_section(d)}

    @staticmethod
    def _set_mode(mgr: Any, want: bool) -> bool:
        """ToleranceMode = True in a document that is already in the mode SWITCHES IT OFF (live, s168: True, True ->
        False): it is written only when it differs, and read back."""
        if bool(mgr.ToleranceMode) != want:
            mgr.ToleranceMode = want
        return bool(mgr.ToleranceMode) == want

    @contextmanager
    def _recalc_window(self, d: Any, d3: Any, top: Any, spec: Any) -> Iterator[dict[str, Any]]:
        """The assembly rebuilt at a recalc for the body of the `with`; mode, current recalc and the «changed» flag
        are put back after it (nothing else is written, no Undo entry). The dict it yields is filled in on exit."""
        mgr = self._recalc_manager(d)
        kd = cast(d3, "IKompasDocument")
        was_changed = bool(kd.Changed)
        was_mode = bool(mgr.ToleranceMode)
        was_cur = mgr.CurrentRecalc
        was_id, was_name = (was_cur.Id, clean(was_cur.Name)) if was_cur is not None else (None, None)
        target, info = self._recalc_target(mgr, top, spec, bool(kd.ReadOnly))
        info.update(mode_was_on=was_mode, current_was=was_name)
        try:
            target.Current = True
            if not self._set_mode(mgr, True):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not switch the recalc mode on",
                                     details=self._kerr())
            yield info
        finally:
            problems = []
            try:
                if not was_mode:             # perf 4aece7f P3: the mode goes off first — a current recalc set while it
                    self._set_mode(mgr, False)   # is on would rebuild the assembly for nothing
                if was_id is not None:
                    back = next((mgr.GetRecalc(i) for i in range(mgr.RecalcsCount) if mgr.GetRecalc(i).Id == was_id),
                                None)
                    if back is not None:
                        back.Current = True
                self._set_mode(mgr, was_mode)
                now = mgr.CurrentRecalc
                if bool(mgr.ToleranceMode) != was_mode or (was_id is not None and (now is None or now.Id != was_id)):
                    problems.append("mode or current recalc did not come back")
            except pythoncom.com_error as e:
                problems.append(f"restoring the mode failed: {e}")
            if not was_changed and not info.get("created") and not problems:
                cast(d3, "IKompasDocument1").SetChanged(False)
            info["restored"] = not problems
            if problems:
                raise KompasMcpError(Code.KOMPAS_ERROR, f"{problems[0]}: the assembly may still be at the recalc "
                                     f"«{info['recalc']}»", details={"was": {"mode": was_mode, "current": was_name}},
                                     hint="inspect_model(sections=['recalcs']); put the mode back in KOMPAS "
                                          "(Управление → Пересчёт размеров)", changed="yes")

    def _component_boxes(self, objs: list[Any]) -> dict[str, Any]:
        """The boxes of the checked components at the sizes of the recalc in effect (mm)."""
        if len(objs) > BBOX_LIMIT:
            return {}
        out = {}
        for o in objs:
            p7 = cast(o, "IPart7")
            ok_, *g = p7.GetGabarit(True, True)
            if ok_:
                out[clean(p7.Name)] = [round(x, 3) for x in g]
        return {"bbox_mm": out}

    def _recalc_receipt(self, d: Any, info: dict[str, Any]) -> dict[str, Any]:
        rows = self._recalc_rows(self._recalc_manager(d))
        return {"before": {"recalcs": info.pop("before_names")}, "after": {"recalcs": [r["name"] for r in rows]},
                "undo_supported": False,
                "undo_note": (f"the user recalc «{info['recalc']}» is now part of the model: KOMPAS has no call "
                              "that deletes a recalc. Remove it in KOMPAS (Управление → Пересчёт размеров → "
                              "Управление пересчётом) or close the document without saving")}
