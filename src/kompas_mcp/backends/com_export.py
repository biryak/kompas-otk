"""Export of one document to one format.

Export always writes into a private staging folder first, then moves the finished file to the target (KOMPAS
cannot always write to folders created from the server's session — finding 5 — and a half-written file must never
appear in the user's folder). STEP/IGES headers are cleaned of local paths and the Windows user name."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any

from ..errors import Code, KompasMcpError
from ..identity import local_identity_hits
from .com_base import (
    DOC_TYPES,
    cast,
    ksHideMessageNo,
    ksObjectAdditionConvertParameters,
    ksObjectRasterConvertParameters,
    ksRasterFormatPNG,
    ksRasterFormatSVG,
    off_recent_list,
    pythoncom,
    try_cast,
)

FORMATS_3D = {"step214": (214, ".stp"), "step242": (242, ".stp"), "iges": (4, ".igs"), "stl": (6, ".stl")}
# KOMPAS's own STL fineness (the export dialog's defaults): 7.2°, no edge limit, 0.1 mm
STL_DEFAULTS = {"angle_deg": 7.2, "edge_mm": 100000.0, "deviation_mm": 0.1}
FORMATS_2D = {"pdf": ".pdf", "dxf": ".dxf", "dwg": ".dwg", "svg": ".svg"}
DWG_VERSIONS = {"AC1015": "AutoCAD 2000", "AC1018": "AutoCAD 2004", "AC1021": "AutoCAD 2007",
                "AC1024": "AutoCAD 2010", "AC1027": "AutoCAD 2013", "AC1032": "AutoCAD 2018"}


def sha256(path: str | os.PathLike) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fix_dxf_insunits(path: Path, value: int = 4) -> bool:
    """Set the DXF header variable $INSUNITS (group 70) to `value` (4 = millimetres). Returns True if changed."""
    data = path.read_bytes()
    text = data.decode("latin-1")
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    for i, ln in enumerate(lines):
        if ln.strip() == "$INSUNITS" and i + 2 < len(lines) and lines[i + 1].strip() == "70":
            if lines[i + 2].strip() == str(value):
                return False
            lines[i + 2] = f"{value:>6}"
            path.write_bytes(nl.join(lines).encode("latin-1"))
            return True
    return False


def _staging() -> Path:
    base = os.environ.get("KOMPAS_MCP_EXPORT_STAGING") or os.path.join(tempfile.gettempdir(), "kompas-mcp-export")
    d = Path(base) / uuid.uuid4().hex[:8]
    d.mkdir(parents=True, exist_ok=True)
    return d


class ExportOps:
    """Mixin for ComBackend: export_one and its per-format helpers."""

    # ---------------------------------------------------------------- export
    PNG_EXPORT_PX = 2000                        # a 3D PNG export fits this square (s43)

    def export_one(self, doc: str, fmt: str, out_path: str, verify: bool = True, author: str = "",
                   organization: str = "", stl: dict[str, float] | None = None) -> dict[str, Any]:
        """Write `doc` as `fmt` to out_path (via staging). Never modifies the source document or file."""
        from .. import exchange_privacy
        self._guard_modal()
        d, _ = self._resolve(doc)
        kd = cast(d, "IKompasDocument")
        kind = DOC_TYPES.get(kd.DocumentType, "?")
        src_path = kd.PathName or None
        src_hash = sha256(src_path) if src_path and os.path.exists(src_path) else None
        stage = _staging()
        staged = stage / Path(out_path).name
        app = self.app()
        extra: dict[str, Any] = {}
        was_changed = bool(kd.Changed)
        with self._answering(app, ksHideMessageNo):
            if fmt in FORMATS_3D:
                if kind not in ("part", "assembly"):
                    raise KompasMcpError(Code.VALIDATION, f"{fmt} is a 3D format; {kind} cannot be exported to it")
                code, _ = FORMATS_3D[fmt]
                p = cast(cast(d, "IKompasDocument1").GetInterface(ksObjectAdditionConvertParameters),
                         "IAdditionConvertParameters")
                p.Format = code
                p.Author, p.Organization = author, organization
                if fmt == "stl":
                    p.FormatBinary = True
                    if stl:       # lesson 32 pass (s q3b): angle / edge / deviation need StepType = 7 (all three)
                        import math
                        p.StepType = 7
                        # protocols 50, 61 (lesson 24, A91): a key left out took the value of the PREVIOUS export
                        # (KOMPAS keeps them) — the same file for {angle 5} after {edge 1} and after {edge 1000}.
                        # Each one left out is KOMPAS's own default now
                        full = {**STL_DEFAULTS, **{k: v for k, v in stl.items() if v is not None}}
                        p.Angle = math.radians(float(full["angle_deg"]))
                        p.Length = float(full["edge_mm"])
                        p.Step = float(full["deviation_mm"])
                        extra["stl_used"] = full                    # what the file was made with
                if not cast(d, "IKompasDocument3D1").ConvertToAdditionFormat(str(staged), p):
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not export {fmt}", details=self._kerr())
                exchange_privacy.clean_file(staged, fmt, author, organization)
            elif fmt == "png":
                rp = cast(cast(d, "IKompasDocument1").GetInterface(ksObjectRasterConvertParameters),
                          "IRasterConvertParameters")
                rp.RasterFormat, rp.ColorBPP, rp.Resolution = ksRasterFormatPNG, 24, 200
                scale0 = rp.Scale                      # global and sticky (s43b): restored after the export
                try:
                    rp.Scale = 1.0                     # 2D: 1:1 at 200 dpi, as before (Scale is sticky, s43c)
                    if kind in ("part", "assembly"):   # 3D at 1:1 × 200 dpi: a 1 m model ≈ 7900 px, black (s43)
                        rp.Resolution = 96
                        sc = rp.CalcRasterScale(d, self.PNG_EXPORT_PX, self.PNG_EXPORT_PX)
                        if isinstance(sc, (int, float)) and sc > 0:
                            rp.Scale = float(sc)
                    if not cast(d, "IKompasDocument1").SaveAsToRasterFormat(str(staged), rp):
                        raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not render PNG", details=self._kerr())
                finally:
                    try:
                        rp.Scale = scale0 if scale0 and scale0 > 0 else 1.0
                    except pythoncom.com_error:
                        pass
            elif fmt in ("xlsx", "ods"):
                if kind != "specification":
                    raise KompasMcpError(Code.VALIDATION, f"{fmt} is for specifications, not a {kind}")
                descr = cast(cast(d, "ISpecificationDocument").SpecificationDescriptions.Active,
                             "ISpecificationDescription")
                ep = descr.ExportParameters
                ep.Format = 0 if fmt == "xlsx" else 2          # ksSpecificationExportXLSX / ksSpecificationExportODS
                if not descr.Export(str(staged), ep):
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS could not export {fmt}", details=self._kerr())
                extra["objects"] = descr.BaseObjects.Count     # instances; cheap (perf e86e45e)
            elif fmt == "idf":                  # plan 10-И П4: a board unit back to ECAD (s269)
                if kind != "assembly":
                    raise KompasMcpError(Code.VALIDATION, f"idf is written from a board unit assembly, not a {kind}")
                extra.update(self._idf_export(d, staged))
            elif fmt in FORMATS_2D:
                if kind not in ("drawing", "fragment", "specification"):
                    raise KompasMcpError(Code.VALIDATION,
                                         f"{fmt} is for drawings; export a {kind} as step/iges/stl/png")
                staged = self._export_2d(d, kd, fmt, staged, extra)
            else:
                raise KompasMcpError(Code.VALIDATION, f"unknown format {fmt!r}")
        files = sorted(stage.glob(staged.stem + "*" + staged.suffix)) if fmt == "svg" else [staged]
        files = [f for f in files if f.exists() and f.stat().st_size > 0]
        if not files:
            raise KompasMcpError(Code.VERIFY_FAILED, f"KOMPAS reported success but no {fmt} file was written",
                                 details=self._kerr())
        if fmt in FORMATS_3D and verify and fmt != "stl":
            extra["verify"] = self._reopen_check(d, files[0])
        out_files = []
        target_dir = Path(out_path).parent
        for f in files:
            dst = target_dir / (Path(out_path).name if len(files) == 1 else f.name.replace(staged.stem,
                                                                                           Path(out_path).stem))
            shutil.move(str(f), str(dst))
            out_files.append({"path": str(dst), "size_bytes": dst.stat().st_size, "sha256": sha256(dst)})
        lib = (extra.get("idf") or {}).get("library")
        if lib and Path(lib).exists():  # pass 69 F69-A3: the .emp goes with the .emn (written next to it in staging)
            dst = target_dir / (Path(out_path).stem + ".emp")
            shutil.move(lib, str(dst))
            extra["idf"]["library"] = str(dst)
        shutil.rmtree(stage, ignore_errors=True)
        if not was_changed and bool(kd.Changed):
            # protocol 63 (lesson 30, B): after an export the source read changed: true (the export's own settings
            # written into it) while the answer said source_unchanged — a close then asked «Сохранить изменения?»
            cast(d, "IKompasDocument1").SetChanged(False)
        if src_hash and sha256(src_path) != src_hash:  # never expected; loud if it happens
            raise KompasMcpError(Code.VERIFY_FAILED, "the SOURCE file changed during export", details={"src": src_path})
        return {"backend": "com", "doc": doc, "format": fmt, "files": out_files, "source_unchanged": True, **extra}

    def _reopen_check(self, d: Any, exported: Path) -> dict[str, Any]:
        """G12: the exported STEP/IGES must re-open with the same volume (±0.1 %). Done on a scratch copy."""
        d3, part = self._top_part(d)
        src_v = self._fresh_mass(d3, part, touch="auto")["volume_mm3"]
        scratch = _staging()
        cp = shutil.copy(exported, scratch / exported.name)
        app = self.app()
        active = app.ActiveDocument
        # visible: an invisible Open of IGES returns None (live test); the user's active doc is restored below.
        # Out of the recent list for the whole time the copy is open: it is deleted right after (perf c057bfb P1)
        with off_recent_list(app):
            return self._reopen_volume(app, active, scratch, cp, src_v)

    def _reopen_volume(self, app: Any, active: Any, scratch: Path, cp: Any, src_v: float) -> dict[str, Any]:
        nd = app.Documents.Open(str(cp), True, True)
        try:
            if nd is None:
                return {"ok": False, "error": "could not re-open the exported file"}
            nd3, npart = self._top_part(nd)
            v = self._fresh_mass(nd3, npart, touch=False)["volume_mm3"]   # a document just opened: no cache
            rel = (v - src_v) / src_v if src_v else None
            return {"ok": rel is not None and abs(rel) <= 1e-3, "source_volume_mm3": src_v,
                    "reopened_volume_mm3": v, "rel_error": rel}
        finally:
            if nd is not None:
                cast(nd, "IKompasDocument").Close(0)
            if active is not None:
                try:
                    active.Active = True
                except pythoncom.com_error:
                    pass
            shutil.rmtree(scratch, ignore_errors=True)

    def _export_2d(self, d: Any, kd: Any, fmt: str, staged: Path, extra: dict[str, Any]) -> Path:
        kd1 = cast(d, "IKompasDocument1")
        if fmt == "svg":
            rp = cast(kd1.GetInterface(ksObjectRasterConvertParameters), "IRasterConvertParameters")
            rp.RasterFormat, rp.ColorBPP, rp.Resolution = ksRasterFormatSVG, 24, 100
            rp.MultiPageOutput = True
            if not kd1.SaveAsToRasterFormat(str(staged), rp):
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS could not export SVG", details=self._kerr())
            return staged
        src = self._saved_source(kd, fmt)
        if fmt == "pdf":
            conv = self.app().Converter(self._converter_dll("Pdf2d.dll"))
            if conv is None or conv.Convert(src, str(staged), 0, False) != 1:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS PDF converter failed", details=self._kerr())
            data = staged.read_bytes()
            import re
            extra["pages"] = len(re.findall(rb"/Type\s*/Page[^s]", data))
            extra["sheets"] = kd.LayoutSheets.Count
            return staged
        if fmt == "dxf":
            # s13b: IKompasDocument.SaveAs('x.dxf') EXPORTS (PathName stays .cdw); coordinates are mm 1:1, but
            # the header says $INSUNITS=1 (inches) -> fixed to 4 (mm) so CAD inserts it at the right scale
            kd.SaveAs(str(staged))
            if staged.exists():
                extra["insunits_fixed"] = fix_dxf_insunits(staged)
            if kd.PathName != src:
                raise KompasMcpError(Code.INTERNAL, "DXF export changed the document path",
                                     details={"now": kd.PathName})
            return staged
        if fmt == "dwg":
            # s35: SaveAs('x.dwg') exports like DXF (PathName stays .cdw), AutoCAD 2018 (AC1032). The header
            # keeps $INSUNITS=1 like the DXF, and a binary DWG cannot be patched: coordinates are mm 1:1 when the
            # file is opened, but inserted as a block it is scaled by 25.4 -> said in the result.
            kd.SaveAs(str(staged))
            if kd.PathName != src:
                raise KompasMcpError(Code.INTERNAL, "DWG export changed the document path",
                                     details={"now": kd.PathName})
            if not staged.exists():
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS wrote no DWG", details=self._kerr())
            data = staged.read_bytes()
            hits = local_identity_hits(data)
            if hits:
                staged.unlink(missing_ok=True)
                raise KompasMcpError(Code.VERIFY_FAILED, f"the DWG carries local identity ({', '.join(hits)}) and "
                                                         "was not written", hint="export DXF or PDF instead")
            head = data[:6].decode("latin-1", "replace")
            extra["dwg_version"] = DWG_VERSIONS.get(head, head)
            extra["units_note"] = ("coordinates are mm 1:1; the DWG header says inches ($INSUNITS), so insert it "
                                   "as a block at scale 1 (or use DXF, where the header is fixed)")
            variant = self._kompas_variant()
            if variant in (1, 8192):
                extra["licence_note"] = ("this KOMPAS is a Home/Study variant: check its licence terms before using "
                                         "the exported files commercially")
            return staged
        raise KompasMcpError(Code.VALIDATION, f"unknown 2D format {fmt}")

    def _kompas_variant(self) -> int | None:
        try:
            lm = try_cast(self.app(), "IApplicationLicenseManager")
            return int(lm.KompasVariant) if lm is not None else None
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _saved_source(kd: Any, fmt: str) -> str:
        """KOMPAS's converters read the FILE: a never-saved or modified drawing would export stale content."""
        p = kd.PathName
        if not p or not os.path.exists(p):
            raise KompasMcpError(Code.VALIDATION, f"{fmt} export needs the drawing saved to a file first",
                                 hint="doc_save(path=…) — ask the user where")
        if kd.Changed:
            raise KompasMcpError(Code.VALIDATION, f"the drawing has unsaved changes; {fmt} is made from the file",
                                 hint="ask the user to save it (doc_save) before exporting")
        return p

    def _converter_dll(self, name: str) -> str:
        from ..com.install import find_install
        p = find_install().bin_dir / name
        if not p.exists():
            raise KompasMcpError(Code.CAPABILITY_MISSING, f"KOMPAS converter {name} is not installed")
        return str(p)
