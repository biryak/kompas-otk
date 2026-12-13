"""The pipeline every 3D mutation runs through, and the lookup of objects by handle.

Every mutation runs through `_stage`:
  guards (modal, read-only, user busy) -> snapshot (tree, revision, fresh МЦХ) -> backup once per doc ->
  UndoContainer{ op } -> verify (new features valid, volume moved the expected way) ->
  on failure: Undo ONLY if this stage changed something, then compare with the snapshot.
`batch` runs several ops inside ONE container (one Ctrl+Z), later ops may reference earlier results as "$N"."""

from __future__ import annotations

from typing import Any

from ..errors import Code, KompasMcpError
from ..handles import ObjRef, parse_obj
from .com_base import (
    as_list,
    cast,
    clean,
    dtBoth,
    dtMiddlePlane,
    dtNormal,
    dtReverse,
    etThroughAll,
    etUpToNearSurface,
    etUpToSurfaceTo,
    etUpToVertexTo,
    ksCMEditRedo,
    ksCMEditUndo,
    o3d_axisOX,
    o3d_axisOY,
    o3d_axisOZ,
    o3d_cutEvolution,
    o3d_cutExtrusion,
    o3d_cutLoft,
    o3d_cutRotated,
    o3d_face,
    o3d_mateConstraintGroup,
    o3d_planeXOY,
    o3d_planeXOZ,
    o3d_planeYOZ,
    pythoncom,
    try_cast,
)

PLANES = {"XY": o3d_planeXOY, "ZX": o3d_planeXOZ, "XZ": o3d_planeXOZ, "ZY": o3d_planeYOZ, "YZ": o3d_planeYOZ}
AXES = {"X": o3d_axisOX, "Y": o3d_axisOY, "Z": o3d_axisOZ}
DIRECTIONS = {"normal": dtNormal, "reverse": dtReverse, "both": dtBoth, "middle": dtMiddlePlane}
VOL_TOL = 1e-6  # relative


def axis_name(v: list[float] | tuple[float, ...], tol: float = 1e-6) -> str | list[float]:
    """«+X», «−Z» for a vector along a global axis, else the rounded unit vector (plan 09 П.15 / gaps В6, Г9)."""
    n = sum(c * c for c in v) ** 0.5
    if n < 1e-12:
        return [0.0, 0.0, 0.0]
    u = [c / n for c in v]
    for i, a in enumerate("XYZ"):
        if abs(abs(u[i]) - 1.0) <= tol:
            return ("+" if u[i] > 0 else "-") + a
    return [round(c, 4) for c in u]


def sketch_frame(sk: Any) -> dict[str, Any] | None:
    """Where the sketch's own axes point in the model (ISketch.GetPoint3D of (0,0), (1,0), (0,1)); a sketch on a
    face has axes nobody named (gap В6: «on the face X=40 the sketch x runs along global Z»)."""
    def p3(x: float, y: float) -> list[float]:
        r = sk.GetPoint3D(float(x), float(y))
        vals = [float(c) for c in (r if isinstance(r, (tuple, list)) else [r]) if not isinstance(c, bool)]
        if len(vals) < 3:
            raise ValueError(r)
        return vals[-3:]
    try:
        o, px, py = p3(0, 0), p3(1, 0), p3(0, 1)
    except (pythoncom.com_error, ValueError, TypeError, AttributeError):
        return None
    ex = [a - b for a, b in zip(px, o, strict=True)]
    ey = [a - b for a, b in zip(py, o, strict=True)]
    nz = [ex[1] * ey[2] - ex[2] * ey[1], ex[2] * ey[0] - ex[0] * ey[2], ex[0] * ey[1] - ex[1] * ey[0]]
    return {"origin_mm": [round(c, 6) for c in o], "x": axis_name(ex), "y": axis_name(ey), "normal": axis_name(nz),
            "_n": nz, "_o": o, "_x": ex, "_y": ey}


def plane_frame(o: Any) -> dict[str, Any] | None:
    """Where an auxiliary plane lies (plan 09 П.15 / gap Г4: the side of an offset or angled plane was named
    nowhere): its normal and the point of it nearest the model origin, from IPlane3D.Surface (GetPoint, GetNormal at
    the middle of the parameters)."""
    try:
        srf = cast(o, "IPlane3D").Surface
        u = (srf.ParamUMin + srf.ParamUMax) / 2
        v = (srf.ParamVMin + srf.ParamVMax) / 2
        p = [float(c) for c in srf.GetPoint(u, v) if not isinstance(c, bool)][-3:]
        n = [float(c) for c in srf.GetNormal(u, v) if not isinstance(c, bool)][-3:]
    except (pythoncom.com_error, AttributeError, TypeError, ValueError):
        return None
    ln = sum(c * c for c in n) ** 0.5
    if len(p) != 3 or len(n) != 3 or ln < 1e-12:
        return None
    n = [c / ln for c in n]
    d = sum(a * b for a, b in zip(p, n, strict=True))
    return {"normal": axis_name(n), "nearest_to_origin_mm": [round(d * c, 6) + 0.0 for c in n],
            "distance_from_origin_mm": round(abs(d), 6), "_n": n, "_p": p}


def public_frame(fr: dict[str, Any] | None) -> dict[str, Any] | None:
    """A frame for a reply: without the raw vectors (keys starting with «_»)."""
    return None if fr is None else {k: v for k, v in fr.items() if not k.startswith("_")}


def material_side(before: dict[str, Any], after: dict[str, Any], frame: dict[str, Any] | None) -> str | None:
    """Which side of the sketch plane the added (or removed) material lies on: «+Y» — from the centroid of the
    volume change, (V1·C1 − V0·C0) / (V1 − V0), so no extra COM call (plan 09 П.15 / gap Г9: a cut from ZX with
    direction=normal went to −Y while a boss went to +Y and nothing said so)."""
    if not frame or not before.get("center_mm") or not after.get("center_mm"):
        return None
    v0, v1 = before["volume_mm3"], after["volume_mm3"]
    dv = v1 - v0
    if abs(dv) <= VOL_TOL * max(1.0, abs(v0)):
        return None
    c = [(v1 * a - v0 * b) / dv for a, b in zip(after["center_mm"], before["center_mm"], strict=True)]
    n = frame["_n"]
    s = sum((ci - oi) * ni for ci, oi, ni in zip(c, frame["origin_mm"], n, strict=True))
    nn = sum(x * x for x in n) ** 0.5 or 1.0
    if abs(s) / nn < 1e-3:                          # both sides (direction both / middle)
        return "both sides"
    return axis_name([x if s > 0 else -x for x in n])


class StageOps:
    """Mixin for ComBackend. Relies on: app(), _resolve, _top_part, _rev, _fresh_mass, _guard_modal,
    _guard_user_busy, _backup_once, resolve_topo, gen."""

    # ================================================================ stage machinery
    def _features(self, part: Any) -> list[Any]:
        return as_list(cast(part, "IFeature7").SubFeatures(0, False, False))

    def _obj_handle(self, d3: Any, ref: Any, obj: Any) -> str | None:
        kid = cast(d3, "IKompasDocument1").GetObjectId(obj, None)
        return str(ObjRef(ref, kid)) if kid else None

    def _find_obj(self, d3: Any, handle: str) -> Any:
        oref = parse_obj(handle, self.gen)
        kd1 = cast(d3, "IKompasDocument1")
        obj = kd1.FindObjectById(oref.kompas_id, None)
        if obj is None:
            raise KompasMcpError(Code.NOT_FOUND, f"{handle} not found in the model", hint="re-read inspect_model")
        if try_cast(obj, "IPart7") is not None:
            obj = self._in_current_embodiment(d3, kd1, oref.kompas_id, obj)
        return obj

    def _in_current_embodiment(self, d3: Any, kd1: Any, kid: str, obj: Any) -> Any:
        """s209 (protocol 60, lesson 8 step 22): a component found by its id while a NON-base embodiment of the
        assembly is current is the BASE embodiment's object — an edit of it went into the base, and the dependent
        embodiment followed. The same component of the current embodiment's own collection is taken instead. Perf
        10678c5 P3: the map name -> index is kept per document and embodiment; a hit is checked by one id read."""
        top = d3.TopPart
        aem = try_cast(top, "IEmbodimentsManager")
        if aem is None or aem.EmbodimentCount < 2 or not aem.CurrentEmbodimentIndex:
            return obj
        import json as _json

        def name_of(x: str) -> str | None:
            try:
                return _json.loads(x)["data"]["name"]
            except (ValueError, KeyError, TypeError):
                return None
        want = name_of(kid)
        if want is None:
            return obj
        parts = top.Parts
        # any key is safe: a hit is checked against the current collection, a miss rebuilds the map
        key = (clean(cast(d3, "IKompasDocument").PathName or ""), int(aem.CurrentEmbodimentIndex))
        cache: dict[Any, dict[str, int]] = self.__dict__.setdefault("_emb_comp_map", {})
        m = cache.get(key)
        if m is not None and want in m and m[want] < parts.Count:
            p = parts.Part(m[want])
            try:
                if name_of(kd1.GetObjectId(p, None)) == want:
                    return p
            except pythoncom.com_error:
                pass
        m = {}
        for i in range(parts.Count):
            try:
                nm = name_of(kd1.GetObjectId(parts.Part(i), None))
            except pythoncom.com_error:
                continue
            if nm is not None:
                m[nm] = i
        cache[key] = m
        return parts.Part(m[want]) if want in m else obj

    def _snapshot(self, d3: Any, part: Any, key: str, touch: bool = True,
                  feats_out: list[Any] | None = None) -> dict[str, Any]:
        """Tree names, revision and fresh МЦХ. One walk over the tree: `_rev` gets the names read here (perf
        ea2b340: the second walk cost ≈0,4–1,3 s on G14). `feats_out` receives the feature objects."""
        feats = self._features(part)
        if feats_out is not None:
            feats_out[:] = feats
        names = [clean(cast(f, "IFeature7").Name) for f in feats]
        m = self._fresh_mass(d3, part, touch=touch)
        return {"rev": self._rev(part, key, names), "n_features": len(feats), "names": names,
                "volume_mm3": m["volume_mm3"], "mass_kg": m["mass_kg"], "area_mm2": m["area_mm2"],
                "center_mm": m["center_mm"]}

    def _stage(self, doc: str, label: str, body, expect: str | None = None, dry_run: bool = False,
               light: bool = False) -> dict[str, Any]:
        """body(ctx) -> dict(created=[COM objects], extra=dict). expect: 'volume_up' | 'volume_down' |
        'volume_changed' | 'intersect' | None.
        light=True for a change without geometry (designation, name): no МЦХ refresh and no RebuildDocument (perf
        c0ac8ae P2: touch=True twice made a drawing of the model ask «Перестроить чертеж?» after a rename); the
        tree is still compared and the change is still one Ctrl+Z."""
        self._guard_modal()
        d, ref = self._resolve(doc)
        d3, part = self._top_part(d)
        if d.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only",
                                 hint="ask the user to confirm editing, then doc_open with read_only=false")
        self._guard_user_busy(d)
        feats: list[Any] = []
        before = self._snapshot(d3, part, ref.key, touch=not light, feats_out=feats)
        backup = self._backup_once(d, part, ref.key)
        ctx = {"d": d, "d3": d3, "part": part, "ref": ref, "results": [], "before": before, "feats": feats}
        d3.UndoContainer = True
        self._models_touched = True               # a drawing of it may ask «Перестроить чертеж?» later
        err: BaseException | None = None
        out: dict[str, Any] = {}
        try:
            out = body(ctx) or {}
        except BaseException as e:  # noqa: BLE001  (verify + rollback below, then re-raise)
            err = e
        finally:
            d3.UndoContainer = False
        if not light:
            try:
                d3.RebuildDocument()
            except pythoncom.com_error:
                pass
        part = d3.TopPart
        # perf d700e05 P2 checked live (s50 + the live run): a plain read after an operation is NOT reliable - it
        # read a volume of 0 right after a revolve and a chamfer, and is stale after Ctrl+Z or a density change -
        # so both snapshots keep the refresh (the operation changes the model anyway: no extra rebuild prompt)
        feats_after: list[Any] = []
        after = self._snapshot(d3, part, ref.key, touch=not light, feats_out=feats_after)
        created = out.get("created", [])
        problems: list[str] = []
        if err is not None:
            problems.append(str(err) if isinstance(err, KompasMcpError) else f"{type(err).__name__}: {err}")
        new_feats = feats_after[before["n_features"]:]
        for f in new_feats:
            f7 = cast(f, "IFeature7")
            if f7.ObjectError == 0 and cast(f, "IModelObject").ModelObjectType == o3d_mateConstraintGroup:
                continue  # the «Сопряжения» group reads Valid=False while it is empty (v1 assemblies)
            if not f7.Valid or f7.ObjectError:
                problems.append(f"feature {clean(f7.Name)!r} is invalid (error {f7.ObjectError})")
        dv = after["volume_mm3"] - before["volume_mm3"]
        tol = VOL_TOL * max(1.0, before["volume_mm3"])
        if expect == "volume_up" and ctx.get("copy_surfaces_only"):
            expect = None       # pass 72 (В15): a collection of surfaces only, checked by its surfaces coming over
        if expect == "volume_up" and dv <= tol and ctx.get("no_body") and ctx["no_body"]():
            expect = None       # П8: a component with no body yet adds no volume (asked only when none was added)
        if after["volume_mm3"] < -tol:
            # plan 09 П.3 / gap А6: a sweep cut gave the part a negative volume and the call answered ok
            problems.append(f"the part volume became negative ({after['volume_mm3']:.6g} mm3): the body is "
                            "inside out or self-intersecting (check the profile against the path)")
        frame = ctx.get("extrude_frame")
        went = material_side(before, after, frame) if frame else None
        # generalization test 30.11: a draft has no 'reverse' — the hint named a key the tool does not take
        other_way = ("outward=true / false" if label == "part_draft"
                     else "'reverse' for 'normal' and back")
        if not problems and expect == "volume_up" and dv <= tol and label == "part_body_copy":
            # pass 70 F70-A5: a collection of surfaces only adds no volume - the hint said «try 'reverse'» (no key)
            problems.append(f"the copy added {dv:.6g} mm3: surfaces add no volume - copy a collection that holds "
                            "bodies, or the whole set (no collection)")
        if not problems and expect == "volume_up" and dv <= tol:
            problems.append(f"expected the volume to grow, it changed by {dv:.6g} mm3 (wrong direction/side? try "
                            f"{other_way})")
        if not problems and expect == "volume_down" and dv >= -tol:
            # gap Г9: the hint named a direction without saying which way the cut had gone
            side = (f"; the sketch normal points {frame['normal']}, the cut went to the side with no material"
                    if frame else "")
            problems.append(f"expected the volume to shrink, it changed by {dv:.6g} mm3{side} — try the other "
                            f"direction ({other_way})")
        if not problems and expect == "intersect":     # perf d72e7c5 P2: «cut» wording is wrong for an intersect
            if after["volume_mm3"] <= tol:
                problems.append("nothing overlaps the body: the intersect would leave no material (is the sketch "
                                "beside the part, or the direction away from it?)")
            elif dv >= -tol:
                problems.append("the new feature encloses the whole body, so the intersect cuts nothing off")
        if not problems and expect == "volume_changed" and abs(dv) <= tol:
            # lesson 8: a bend shifted inward takes plate and adds a flange — either way, but never nothing
            problems.append("expected the volume to change, it did not: nothing was built")
        if problems:
            self._rollback(d, d3, before, {**after, "error": "; ".join(problems)}, ref.key)
            if isinstance(err, KompasMcpError) and len(problems) == 1:
                raise err
            raise KompasMcpError(Code.VERIFY_FAILED, f"{label} did not verify: " + "; ".join(problems),
                                 hint="the model was restored to the state before this call",
                                 details={"before": before, "attempted": after})
        if dry_run:  # verified OK -> undo it again; report what WOULD happen
            self._rollback(d, d3, before, after, ref.key)
            return {"backend": "com", "op": label, "doc": doc, "dry_run": True, "would_succeed": True,
                    "volume_delta_mm3": dv, "new_features": after["names"][before["n_features"]:],
                    "rolled_back": True}
        lost = (expect not in ("volume_down", "intersect") and before["volume_mm3"] > tol
                and after["volume_mm3"] <= tol)
        if lost:      # pass 67 F67-A3: a sketch answered ok while KOMPAS dropped the body on its rebuild (error 54)
            bad = [clean(cast(f, "IFeature7").Name) for f in feats_after[:before["n_features"]]
                   if not cast(f, "IFeature7").Valid]
            out.setdefault("extra", {}).setdefault("warnings", []).append(
                f"the part had {before['volume_mm3']:.6g} mm3 and has none after this call: KOMPAS did not rebuild "
                + (f"{', '.join(bad[:3])} (now invalid)" if bad else "its body")
                + " — this call may have broken it (an open contour, a sketch the feature takes) or KOMPAS is short "
                  "of memory: inspect_model(['errors']), then undo or repair this call, or feature_edit of that "
                  "feature")      # pass 69 F69-A1: it said «not this call's own result» on an opened contour
        elif label.startswith(("sketch_", "aux_")) and dv < -tol:
            # pass 70 F70-A7: a sketch answered ok while an earlier boss went invalid (-137.5 mm3, no word of it);
            # Valid is read only when a sketch or a construction element (they take no material) lost some
            bad = [clean(cast(f, "IFeature7").Name) for f in feats_after[:before["n_features"]]
                   if not cast(f, "IFeature7").Valid]
            if bad:
                out.setdefault("extra", {}).setdefault("warnings", []).append(
                    f"the part lost {-dv:.6g} mm3 with this call and {', '.join(bad[:3])} is invalid now: KOMPAS "
                    "rebuilt it badly after this change - inspect_model(['errors']), then undo this call or "
                    "feature_edit of that feature")
        self._bump(ref.key)  # topo handles taken before this mutation are now stale
        rev_after = self._rev(part, ref.key, after["names"])   # the tree did not change since `after`
        handles = [self._obj_handle(d3, ref, o) for o in created]
        return {"backend": "com", "op": label, "doc": doc, "created": handles, **out.get("extra", {}),
                "receipt": {"rev_before": before["rev"], "rev_after": rev_after, "undo_entries": 1,
                            # light: the МЦХ is read as KOMPAS has it, not refreshed (perf 07d3398: stale after
                            # the user's Ctrl+Z) — the change had no geometry to measure
                            "verification": "tree only, mass not refreshed" if light else "measured",
                            "backup_path": backup,
                            "metrics_before": {k: before[k] for k in ("volume_mm3", "mass_kg", "area_mm2",
                                                                      "center_mm")},
                            "metrics_after": {k: after[k] for k in ("volume_mm3", "mass_kg", "area_mm2",
                                                                    "center_mm")},
                            "volume_delta_mm3": dv, "new_features": after["names"][before["n_features"]:],
                            **({"material_went": went, "sketch_normal": frame["normal"]} if went else {}),
                            # protocol 58 (lesson 4, A08 / A13; protocols 36, 43 had it «done»): a cut with
                            # direction=normal went AGAINST the sketch normal it reported, a boss along it — said
                            **({"cut_went": "against the sketch normal (KOMPAS's «normal» for a cut); along it is "
                                            "direction=reverse"}
                               if went and expect == "volume_down" and went != "both sides"
                               and went != frame.get("normal") else {})}}

    @staticmethod
    def _model_changed(before: dict[str, Any], after: dict[str, Any]) -> bool:
        """Did the stage change the model? Tree structure or measured geometry — never UpdateStamp, which moves
        on our own reads (spike dbg_stamp/dbg_rollback: relying on it undid the user's previous action)."""
        tol = VOL_TOL * max(1.0, before["volume_mm3"])
        moved = any(abs(a - b) > 1e-4 for a, b in zip(after["center_mm"] or [], before["center_mm"] or [],
                                                         strict=False))   # a component moved (s26)
        return (after["names"] != before["names"] or abs(after["volume_mm3"] - before["volume_mm3"]) > tol
                or abs(after["area_mm2"] - before["area_mm2"]) > VOL_TOL * max(1.0, before["area_mm2"]) or moved)

    def _rollback(self, d: Any, d3: Any, before: dict[str, Any], after: dict[str, Any], key: str) -> None:
        """Return the model to `before` — only if this stage really changed it (critic dev-B2: an empty stage +
        Undo would revert the USER's last action).

        A stage that only ADDED features is rolled back by deleting them, newest first. Plan 09 П.2 / gap А4: an
        empty sketch added by a refused sketch_create is not an Undo step of its own, so Ctrl+Z removed the
        feature BEFORE it (an extrusion with its body) and left the empty sketch. Edits of existing features
        still go through Undo; if that Undo removed features older than this stage, Redo puts them back."""
        if not self._model_changed(before, after):
            return
        n = before["n_features"]
        appended = after["names"][:n] == before["names"] and len(after["names"]) > n
        if appended:
            how = "deleted the features this call added"
            for f in reversed(self._features(d3.TopPart)[n:]):
                try:
                    cast(f, "IFeature7").Delete()
                except pythoncom.com_error:
                    pass
            try:
                d3.RebuildDocument()
            except pythoncom.com_error:
                pass
        else:
            how = "Undo"
            d.DocumentFrames(0).ExecuteKompasCommand(ksCMEditUndo, False)
        now = self._snapshot(d3, d3.TopPart, key)
        if not appended and now["names"][:n] != before["names"]:
            # Undo went past this stage and took an older feature: put it back, report instead of guessing
            d.DocumentFrames(0).ExecuteKompasCommand(ksCMEditRedo, False)
            now = self._snapshot(d3, d3.TopPart, key)
            how = "Undo removed an older feature, so it was redone"
        if not self._model_changed(before, now) and appended and now["names"] == before["names"]:
            self._rev_restore(d3.TopPart, key, int(before["rev"]))          # pass 72 (A08): handles stay good
        if self._model_changed(before, now):
            lost = [x for x in before["names"] if x not in now["names"]]
            extra = [x for x in now["names"] if x not in before["names"]]
            dv = now["volume_mm3"] - before["volume_mm3"]
            raise KompasMcpError(
                Code.ROLLBACK_INCOMPLETE,
                f"the failed operation could not be fully undone ({how}): "
                + "; ".join(p for p in (f"left in the tree: {extra}" if extra else "",
                                        f"missing from the tree: {lost}" if lost else "",
                                        f"volume differs by {dv:.6g} mm3" if abs(dv) > 1e-6 else "") if p)
                + (f"; the original error: {after.get('error')}" if after.get("error") else ""),
                hint="ask the user to check the model; a backup copy exists",
                details={"before": before, "now": now, "rollback": how, "left": extra, "missing": lost})

    # ================================================================ references
    def _ctx_rev(self, ctx: dict[str, Any]) -> int:
        """The revision a topo: handle of this operation was made at: the one the stage read before the body
        (perf 32d0977 P2: resolve_topo without it walked the whole tree per handle). Once the stage has made
        something (a later step of a batch) the model moved on: read it again, so an old handle stays STALE_REF.
        Outside a stage — read once and kept in ctx."""
        if "before" in ctx and not ctx.get("results"):
            return int(ctx["before"]["rev"])
        if ctx.get("results"):
            n = len(ctx["results"])                         # one read per step, not per handle (perf 74baac3 P3)
            if ctx.get("_rev_at") != n:
                d, ref = self._resolve(ctx["doc"])
                ctx["_rev_at"], ctx["_rev"] = n, self._rev(self._top_part(d)[1], ref.key)
            return int(ctx["_rev"])
        if "rev" not in ctx:
            d, ref = self._resolve(ctx["doc"])
            ctx["rev"] = self._rev(self._top_part(d)[1], ref.key)
        return int(ctx["rev"])

    def _plane(self, ctx: dict[str, Any], plane: str) -> Any:
        if plane.upper() in PLANES:
            return ctx["part"].DefaultObject(PLANES[plane.upper()])
        if plane.startswith("obj:"):
            return self._find_obj(ctx["d3"], plane)
        if plane.startswith("topo:"):
            face = self.resolve_topo(ctx["doc"], plane, rev=self._ctx_rev(ctx))
            if not cast(face, "IFace").IsPlanar:
                raise KompasMcpError(Code.VALIDATION, "a sketch needs a planar face")
            return face
        if plane.startswith("$"):
            return ctx["results"][int(plane[1:])]
        raise KompasMcpError(Code.VALIDATION, f"unknown plane {plane!r}", hint="XY|ZX|ZY, obj:… plane, topo:… face")

    def _axis(self, ctx: dict[str, Any], axis: str) -> Any:
        if axis.upper() in AXES:
            return ctx["part"].DefaultObject(AXES[axis.upper()])
        if axis.startswith("obj:"):
            return self._find_obj(ctx["d3"], axis)
        if axis.startswith("topo:"):
            return self.resolve_topo(ctx["doc"], axis, rev=self._ctx_rev(ctx))
        if axis.startswith("$"):
            return ctx["results"][int(axis[1:])]
        raise KompasMcpError(Code.VALIDATION, f"unknown axis {axis!r}", hint="X|Y|Z, obj:… axis, topo:… edge")

    def _ref_obj(self, ctx: dict[str, Any], h: str) -> Any:
        if h.startswith("obj:") and "/" in h:
            # plan 09 П.31 / gap З1 (3 lessons): the planes and axes INSIDE a component as mate supports —
            # «obj:<component>/ZX» (its own XY|ZX|ZY plane) or «obj:<component>/X» (its axis)
            comp_h, what = h.rsplit("/", 1)
            key = what.strip().upper()
            comp = cast(self._find_obj(ctx["d3"], comp_h), "IPart7")
            if key in PLANES or key in AXES:
                return comp.DefaultObject(PLANES[key] if key in PLANES else AXES[key])
            if key in ("O", "ORIGIN"):
                return comp.DefaultObject(4)           # R3 blocker 21 (s183): «Начало координат» of the component
            # R3 blocker 21 (lessons 16, 6; s183): a named object of the component — an auxiliary plane, an axis,
            # a point, a sketch — by its name in the component's tree
            feats = as_list(cast(comp, "IFeature7").SubFeatures(0, True, False))
            hit = [f for f in feats if clean(cast(f, "IFeature7").Name) == what.strip()]
            if len(hit) != 1:
                raise KompasMcpError(Code.VALIDATION, f"{h}: after '/' give XY | ZX | ZY, X | Y | Z, O (origin) or "
                                     f"the name of ONE object of the component ({len(hit)} named so)",
                                     details={"names": [clean(cast(f, "IFeature7").Name) for f in feats][:40]})
            return hit[0]
        if h.upper() in PLANES:
            return ctx["part"].DefaultObject(PLANES[h.upper()])
        if h.startswith("$"):
            return ctx["results"][int(h[1:])]
        if h.startswith("topo:"):
            return self.resolve_topo(ctx["doc"], h, rev=self._ctx_rev(ctx))
        return self._find_obj(ctx["d3"], h)

    # ================================================================ public operations (one stage each)
    def _single(self, doc: str, label: str, fn, expect: str | None, **kw: Any) -> dict[str, Any]:
        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            obj = fn(ctx, **kw)
            ctx["results"].append(obj)
            extra: dict[str, Any] = {"warnings": list(ctx["warnings"])} if ctx.get("warnings") else {}
            if ctx.get("copy_source"):        # protocols 59, 61: what «Копировать объекты» took was never said
                extra["copy_source"] = ctx["copy_source"]
            if ctx.get("collection"):
                extra["collection"] = ctx["collection"]
            return {"created": [obj], "extra": extra}
        return self._stage(doc, label, body, expect)

    def _snapshot_names(self, doc: str) -> list[str]:
        d, _ = self._resolve(doc)
        _, part = self._top_part(d)
        return [clean(cast(f, "IFeature7").Name) for f in self._features(part)]

    def _handle_of(self, d3: Any, ref: Any, o: Any) -> str | None:
        try:
            return self._obj_handle(d3, ref, o) if o is not None else None
        except pythoncom.com_error:
            return None

    def _invalid_names(self, part: Any) -> list[str]:
        """Names of invalid features: 2 COM calls per valid feature (cast, Valid), Name only when invalid."""
        out = []
        for f in self._features(part):
            f7 = cast(f, "IFeature7")
            if not f7.Valid:
                out.append(clean(f7.Name))
        return out

    # cuts, holes and patterns: KOMPAS keeps them valid when an edit moves them out of the material (gap А2)
    _MATERIAL_REMOVERS = (o3d_cutExtrusion, o3d_cutRotated, o3d_cutLoft, o3d_cutEvolution, 583, 35, 36)

    def _health(self, part: Any, start: int = 0, ctx: dict[str, Any] | None = None,
                like: dict[str, Any] | None = None, axes: dict[str, Any] | None = None) -> dict[str, Any]:
        """What an edit must not make worse: invalid features and mates, and the cuts / holes / patterns that still
        make faces. ONE pass over the tree from `start` (perf ea2b340 P3: the model is built by history, so an
        edit of feature k cannot break features before it — callers that edit one feature pass its index).
        Name and ModelObjects only for invalid features and the material-removing kinds.
        `ctx`: take the feature objects from the stage snapshot instead of listing the tree again (≈0,4–1,3 s on
        G14). `like`: the result of the walk before an edit that does not change the tree (values, parameters) —
        its feature objects and their kinds are reused, so this walk reads only Valid and the removers' faces.
        `axes`: the blind-cut directions of a walk before (by name) when the tree changed (a deletion)."""
        if like is not None:
            feats, removers, axes = like["_feats"], like["_removers"], like["_axes"]
            rounds = like.get("_rounds")
        else:
            feats = (ctx["feats"] if ctx is not None and ctx.get("feats") else self._features(part))[start:]
            removers, axes, rounds = None, dict(axes or {}), None
        working: set[str] = set()
        edges: dict[str, int] = {}
        found_rounds: list[int] = []
        floored: set[str] = set()
        invalid: set[str] = set()
        found: list[int] = []
        for i, f in enumerate(feats):
            f7 = cast(f, "IFeature7")
            if not f7.Valid:
                invalid.add(clean(f7.Name))
            if removers is not None:
                is_remover, mot = i in removers, None
                is_round = rounds is not None and i in rounds
            else:
                mot = cast(f, "IModelObject").ModelObjectType
                is_remover = mot in self._MATERIAL_REMOVERS
                is_round = mot in (33, 34)                 # chamfer, fillet
            if is_round:
                # protocol 53 (lesson 1, V75): the width 80 -> 100 left the R2 rounding with 2 of its 3 edges, ok and
                # no error — an edge a rounding loses is damage
                found_rounds.append(i)
                try:
                    edges[clean(f7.Name)] = len(as_list(cast(f, "IFillet" if (mot or cast(
                        f, "IModelObject").ModelObjectType) == 34 else "IChamfer").BaseObjects))
                except pythoncom.com_error:
                    pass
            if is_remover:
                found.append(i)
                name = clean(f7.Name)
                if name not in axes:     # the first walk: the type is at hand, read the direction of a blind cut
                    axes[name] = self._blind_cut_axis(f) if mot == o3d_cutExtrusion else None
                faces = as_list(f7.ModelObjects(o3d_face))
                if faces:
                    working.add(name)
                    if axes[name] is not None and self._has_floor(faces, axes[name]):
                        floored.add(name)
        return {"invalid": invalid | self._invalid_mates(part), "working": working, "floored": floored,
                "edges": edges, "_feats": feats, "_removers": set(found) if removers is None else removers,
                "_axes": axes, "_rounds": set(found_rounds) if rounds is None else rounds}

    @staticmethod
    def _blind_cut_axis(f: Any) -> list[float] | None:
        """The sketch normal of an extrusion cut with a blind side, else None (perf d655cf4: only a blind side can
        grow a floor; a through-all cut and the other removers cost nothing more)."""
        try:
            ex = cast(f, "IExtrusion")
            sides = {dtNormal: (True,), dtReverse: (False,), dtBoth: (True, False)}.get(ex.Direction, (True,))
            # protocol 53 (lesson 2, K31 / K46): a side «up to an object» is not blind — with an offset it HAS a floor
            # by design (editing the offset 0 -> 1 was refused as «went through, now has a floor»)
            if all(ex.GetSideParameters(sd)[1] in (etThroughAll, etUpToVertexTo, etUpToSurfaceTo, etUpToNearSurface)
                   for sd in sides):
                return None
            sk = ex.Sketch
            if sk is None:       # protocol 53 (V53, V61, V63): a face as the profile — no sketch; the cast of None
                return None      # raised AttributeError, which came back as «VERIFY_FAILED AttributeError …»
            frame = sketch_frame(cast(sk, "ISketch"))
        except (pythoncom.com_error, TypeError, IndexError, AttributeError):
            return None
        return frame["_n"] if frame else None

    @staticmethod
    def _has_floor(faces: list[Any], n: list[float]) -> bool:
        """A blind extrusion cut with a floor: a planar face of its own square to its direction `n` (s62: a blind
        cut as deep as the plate has its side faces only; the plate got thicker and the cut got a floor, silently —
        plan 09 П.1 / gap А2, lesson 10). One GetNormal per planar face."""
        nn = sum(c * c for c in n) ** 0.5 or 1.0
        for o in faces:
            fc = try_cast(o, "IFace")
            if fc is None or not fc.IsPlanar:
                continue
            try:
                r = fc.GetNormal((fc.ParamUMin + fc.ParamUMax) / 2, (fc.ParamVMin + fc.ParamVMax) / 2)
                m = [float(c) for c in r if not isinstance(c, bool)][-3:]
            except (pythoncom.com_error, TypeError, ValueError):
                continue
            mm = sum(c * c for c in m) ** 0.5 or 1.0
            if len(m) == 3 and abs(sum(a * b for a, b in zip(n, m, strict=True))) / (nn * mm) > 0.999:
                return True
        return False

    @staticmethod
    def _index_in(ctx: dict[str, Any], o: Any) -> int:
        """Index of feature `o` in the tree from the stage snapshot (0 when not found: the full walk)."""
        try:
            return ctx["before"]["names"].index(clean(cast(o, "IFeature7").Name))
        except (KeyError, ValueError, pythoncom.com_error):
            return 0

    @staticmethod
    def _damage(before: dict[str, Any], after: dict[str, Any], present: set[str] | None = None
                ) -> list[str]:
        """Human-readable list of what got worse; `present` = feature names still in the tree (a deleted cut is
        not 'out of the material')."""
        out = sorted(after["invalid"] - before["invalid"])
        gone = before["working"] - after["working"]
        if present is not None:
            gone &= present
        out += [f"{n} (no longer touches the material)" for n in sorted(gone)]
        lost = {n: (k, after.get("edges", {}).get(n)) for n, k in before.get("edges", {}).items()
                if after.get("edges", {}).get(n) is not None and after["edges"][n] < k
                and (present is None or n in present)}
        out += [f"{n} (rounds {b} of its {a} edges now)" for n, (a, b) in sorted(lost.items())]
        floor = after.get("floored", set()) - before.get("floored", set())
        if present is not None:
            floor &= present
        # protocol 52 (lesson 1, step 39): the hint put through=true first — done, it cut a whole lug of the Вилка
        # away (through = ALL material along the direction, not «as far as before»)
        out += [f"{n} (went through the part, now has a floor: tie its depth to the changed size — an expression of "
                "that variable; through=true only if it must cut ALL material along its direction)"
                for n in sorted(floor)]
        return out

    def _invalid_all(self, part: Any) -> set[str]:
        """Invalid features plus invalid mates, each mate by name. The «Сопряжения» group reads invalid on every
        assembly (gap Ж1), so a mate broken by an edit hid behind it (plan 09 П.1 / gap А1, protocol 06)."""
        return set(self._invalid_names(part)) | self._invalid_mates(part)

    @staticmethod
    def _invalid_mates(part: Any) -> set[str]:
        out: set[str] = set()
        try:
            mc = part.MateConstraints
            for i in range(mc.Count):
                m = cast(mc.MateConstraint3D(i), "IMateConstraint3D")
                if not m.Valid:
                    out.add(f"mate {clean(m.Name)!r}")
        except (pythoncom.com_error, AttributeError):  # a part without a mate collection
            pass
        return out
