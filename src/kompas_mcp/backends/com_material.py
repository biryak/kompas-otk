"""Materials and mass: whether a mass read needs the model touched, the fresh mass of a part or an assembly,
picking a material in KOMPAS's own dialog and applying one from the reference book."""

from __future__ import annotations

import os
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import (
    cast,
    clean,
    ksLUnMM,
    ksMUnKG,
    ksObjectChoiceMaterialDialogParam,
    pythoncom,
)


class MaterialOps:
    """Mixin for ComBackend: material_pick, material_apply and the mass cache."""

    # ----------------------------------------------------------------- inspect
    def _mass_key(self, d3: Any) -> str | None:
        try:
            p = cast(d3, "IKompasDocument").PathName
        except pythoncom.com_error:
            return None
        return os.path.normcase(p) if p else None

    def _mass_stamp_note(self, d3: Any, part: Any) -> None:
        """After a refresh: remember the stamp the model has now (the refresh itself moves it)."""
        key = self._mass_key(d3)
        if key:
            try:
                self._mass_stamps[key] = cast(part, "IFeature7").UpdateStamp
            except pythoncom.com_error:
                self._mass_stamps.pop(key, None)

    def _mass_needs_touch(self, d3: Any, part: Any) -> bool:
        """Also records the stamp it read when no refresh is needed (perf c0ac8ae P3: the note read it again)."""
        key = self._mass_key(d3)
        if not key:
            return True                 # never saved: no drawing can show it, the refresh costs nothing there
        try:
            stamp = cast(part, "IFeature7").UpdateStamp
            changed = bool(d3.Changed)
        except pythoncom.com_error:
            return True
        touch = self._mass_stamps[key] != stamp if key in self._mass_stamps else changed
        if not touch:                   # the cache now holds THIS state: a later stamp means a change since
            self._mass_stamps[key] = stamp
        return touch                    # (not in the cache: as loaded from the file, not frozen yet)

    def _asm_stale_components(self, d3: Any, part: Any, key: Any) -> list[str]:
        """Names of the top-level components of an OPEN assembly whose files are newer than the moment this server
        last saw the assembly synchronised (first read, open, rebuild). Best effort, ≤ 100 components."""
        import time as _t
        try:
            if cast(d3, "IKompasDocument").DocumentType != 5:
                return []
            seen = self.__dict__.setdefault("_asm_synced", {})
            since = seen.setdefault(key, _t.time())
            parts = cast(part, "IPart7").Parts
            stale = []
            here: set[str] = set()
            for i in range(min(parts.Count, 100)):
                p7 = cast(parts.Part(i), "IPart7")
                f = clean(p7.FileName)
                here.add(os.path.basename(f))
                if f and not f.startswith(">") and os.path.isfile(f) and os.path.getmtime(f) > since + 0.05:
                    stale.append(os.path.basename(f))
            # s211: imported files a rebuild did not read again stay named (perf aace774: the names of the one walk)
            stale += [n for n in self.__dict__.get("_asm_foreign_stale", {}).get(key, []) if n not in stale
                      and n in here]
            return stale
        except Exception:  # noqa: BLE001
            return []

    def _fresh_mass(self, d3: Any, part: Any, touch: bool | str = True) -> dict[str, Any]:
        """Mass properties. touch=True re-applies the material and updates the part to beat KOMPAS's frozen
        mass cache (phase 0). That IS a change of the model for KOMPAS: a drawing of it asks «Изменена модель …
        Перестроить чертеж?» the next time it becomes active (live, plan 08). Read-only checks (the drawing
        review) pass touch=False: a plain Calculate read the new volume right after a feature change (live).
        touch="auto" (reads: inspect_model): refresh only when the model may have changed since our last refresh
        — a saved model whose IFeature7.UpdateStamp is the one we recorded right after it, or an unchanged
        model never refreshed, is read plainly. Plan 09 П.8 / gap Б1: reading a model with its drawing open made
        KOMPAS ask «Перестроить чертеж?» and stopped the work until a human answered."""
        # a bare IKompasDocument3D.TopPart cast straight to IMassInertiaParam7 ignores LengthUnits / MassUnits (they
        # read back 0 0): the drawing review of ASCON's «Опора вала» said «model 705.7 kg» for 0.706 kg (s-p10)
        part = cast(part, "IPart7")
        if touch == "auto":
            touch = self._mass_needs_touch(d3, part)
        if touch:
            kd1 = cast(d3, "IKompasDocument1")
            was_changed = bool(d3.Changed)
            d3.EnableUndo = False
            try:
                part.SetMaterial(part.Material, part.Density)
                part.Update()
            finally:
                d3.EnableUndo = True
                if not was_changed:
                    kd1.SetChanged(False)
            self._mass_stamp_note(d3, part)
        mip = cast(part, "IMassInertiaParam7")
        mip.LengthUnits, mip.MassUnits = ksLUnMM, ksMUnKG
        mip.Calculate()
        # the units do not always take: with a drawing active they read back 0 / 0 (g, cm) and the review said
        # «model 705.7 kg» for 0.706 kg (ASCON «Опора вала», s-p10) — convert from what was really used
        lu, mu = mip.LengthUnits, mip.MassUnits
        k_len = {ksLUnMM: 1.0, 0: 10.0}.get(lu)
        k_mass = {ksMUnKG: 1.0, 0: 0.001}.get(mu)
        if k_len is None or k_mass is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS computed the mass in units {lu}/{mu} that the server "
                                 "does not know", hint="read the mass in KOMPAS: «МЦХ»")
        return {"mass_kg": mip.Mass * k_mass, "volume_mm3": mip.Volume * k_len ** 3, "area_mm2": mip.Area * k_len ** 2,
                "center_mm": [mip.Xc * k_len, mip.Yc * k_len, mip.Zc * k_len], "density_g_cm3": part.Density,
                "material": clean(part.Material), "calculation_method": mip.CalculationMethod,
                "density_mode": mip.DensityMode, "mass_setting_mode": mip.MassSettingMode}

    # ----------------------------------------------------------------- materials
    def material_pick(self, doc: str | None = None, start: str = "", timeout_s: float = 570.0) -> dict[str, Any]:
        """The user picks a material. First the ПОЛИНОМ «Материалы и сортаменты» handbook through its integrator
        (spike s44: the same window as the second button of the part's «Материал» field, opened at the part's
        current handbook material or at `start`); the material keeps its handbook link (`location`). If the
        integrator cannot be used, KOMPAS's ChoiceMaterial — the plain density table (Sys/GRAPHIC.DNS, spike s07;
        the server reads the same file: density_table.py). Blocks until the user closes the window."""
        from ..com import polynom
        self._guard_modal()
        app = self.app()
        if doc:
            d, _ref = self._resolve(doc)
            _d3, part = self._top_part(d)
            start = cast(part, "IMassInertiaParam7").MaterialLocation or start
        res = polynom.pick(int(app.MainWindowHandle), start, timeout_s)
        if res.get("available"):
            if res.get("cancelled"):
                return {"backend": "com", "cancelled": True, "source": "polynom",
                        **({"timed_out": True} if res.get("timed_out") else {})}
            if not res.get("material") or not res.get("density_g_cm3"):
                raise KompasMcpError(Code.VALIDATION, f"«{res.get('material') or '?'}» has no «Плотность» in the "
                                     "ПОЛИНОМ handbook: the part's mass could not be computed",
                                     hint="ask the user to pick another material, or to fill in its density in "
                                          "ПОЛИНОМ", details={"picked": res})
            return {"backend": "com", "cancelled": False, "source": "polynom", "material": clean(res["material"]),
                    "density_g_cm3": float(res["density_g_cm3"]), "location": res.get("location") or ""}
        fallback_reason = res.get("reason", "")
        dlg = cast(app, "IApplicationDialogs")
        param = cast(dlg.GetDialogParam(ksObjectChoiceMaterialDialogParam), "IChoiceMaterialDialogParam")
        ok = dlg.ChoiceMaterial(app.MainWindowHandle, param)
        if not ok or not param.Material:
            return {"backend": "com", "cancelled": True, "source": "density_table",
                    "polynom_unavailable": fallback_reason}
        return {"backend": "com", "cancelled": False, "source": "density_table", "material": clean(param.Material),
                "density_g_cm3": float(param.Density), "location": "", "polynom_unavailable": fallback_reason}

    def material_apply(self, doc: str, material: str, density_g_cm3: float, location: str = "") -> dict[str, Any]:
        """Assign material+density to the top part as ONE Undo step, with verification and safe rollback.
        `location` links it to its ПОЛИНОМ handbook entry as KOMPAS's own button does (s44b: another material
        clears the link, the same one keeps it — so the mass refresh in _fresh_mass leaves it alone)."""
        self._guard_modal()
        d, ref = self._resolve(doc)
        d3, part = self._top_part(d)
        if d.ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only",
                                 hint="ask the user to confirm editing, then doc_open with read_only=false")
        self._guard_user_busy(d)
        before = self._fresh_mass(d3, part, touch=True)
        mip = cast(part, "IMassInertiaParam7")
        before["material_location"] = mip.MaterialLocation or ""
        stamp_before = self._rev(part, ref.key)
        backup = self._backup_once(d, part, ref.key)

        # NB (spike dbg_material_undo): SetMaterial is NOT recorded in KOMPAS Undo history, with or without an
        # UndoContainer; Ctrl+Z does not bring the old material back. Rollback = inverse operation.
        d3.UndoContainer = True
        try:
            set_ok = part.SetMaterial(material, float(density_g_cm3))
            if location:
                mip.MaterialLocation = location
            part.Update()
            self._undo_barrier(part)
        finally:
            d3.UndoContainer = False
        after = self._fresh_mass(d3, part, touch=False)       # just set with SetMaterial + Update

        problems = []
        if not set_ok:
            problems.append("SetMaterial returned False")
        if part.Material != material:
            problems.append(f"material reads back as {part.Material!r}")
        if abs(part.Density - density_g_cm3) > 1e-6:
            problems.append(f"density reads back as {part.Density}")
        after["material_location"] = mip.MaterialLocation or ""
        if location and after["material_location"] != location:
            problems.append(f"handbook link reads back as {after['material_location']!r}")
        expected_kg = after["volume_mm3"] * density_g_cm3 * 1e-6
        warnings = []
        if after["mass_setting_mode"] != 0:
            warnings.append("mass is set manually in this model (MassSettingMode != 0): it will not follow "
                            "the material density")
        elif abs(after["mass_kg"] - expected_kg) > max(1e-9, 1e-6 * expected_kg):
            problems.append(f"mass {after['mass_kg']} kg != volume*density {expected_kg} kg")

        if problems:
            restored = self._restore_material(d3, part, before)
            raise KompasMcpError(Code.VERIFY_FAILED if restored else Code.ROLLBACK_INCOMPLETE,
                                 "material assignment did not verify: " + "; ".join(problems),
                                 hint="the previous material was restored" if restored
                                 else f"restore from the backup: {backup}",
                                 details={"backup_path": backup, "before": before})
        return {"backend": "com", "op": "material_apply", "doc": doc,
                "receipt": {"rev_before": stamp_before, "rev_after": (self._bump(ref.key), self._rev(part, ref.key))[1],
                            "undo_entries": 0,
                            "undo_supported": False,
                            "undo_note": "KOMPAS does not record material changes in Undo: Ctrl+Z will NOT revert "
                                         "the material (it only consumes a protective barrier, earlier work is "
                                         "safe). To revert, assign the previous material (see 'before').",
                            "verification": "measured", "backup_path": backup,
                            "before": {k: before[k] for k in ("material", "density_g_cm3", "mass_kg",
                                                              "material_location")},
                            "after": {k: after[k] for k in ("material", "density_g_cm3", "mass_kg", "volume_mm3",
                                                             "material_location")},
                            "warnings": warnings}}

    def _restore_material(self, d3: Any, part: Any, before: dict[str, Any]) -> bool:
        """Inverse operation for material_apply; returns True if the previous state reads back."""
        try:
            part.SetMaterial(before["material"], float(before["density_g_cm3"]))
            if before.get("material_location"):
                cast(part, "IMassInertiaParam7").MaterialLocation = before["material_location"]
            part.Update()
            now = self._fresh_mass(d3, part, touch=True)
        except pythoncom.com_error:
            return False
        return (now["material"] == before["material"]
                and abs(now["density_g_cm3"] - before["density_g_cm3"]) < 1e-9)
