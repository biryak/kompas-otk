"""What every COM module of the backend shares: the located KOMPAS installation, the generated type-library
modules, the cast helpers and the KOMPAS enum values used in more than one module. Importing this module
isolates gen_py first, then loads pywin32 — keep that order."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from ..com.genpath import isolate_gen_py
from ..com.install import find_install

INSTALL = find_install()
GEN_PATH = isolate_gen_py(INSTALL.tlb_fingerprint())

import pythoncom  # noqa: E402

# DocumentTypeEnum
ksDocumentDrawing, ksDocumentFragment, ksDocumentSpecification, ksDocumentPart, ksDocumentAssembly = 1, 2, 3, 4, 5
DOCS_3D = (ksDocumentPart, ksDocumentAssembly)
DOCS_2D = (ksDocumentDrawing, ksDocumentFragment, ksDocumentSpecification)
DOCS_WITH_STAMP = (ksDocumentDrawing, ksDocumentSpecification)   # documents with a title block
DOC_TYPES = {1: "drawing", 2: "fragment", 3: "specification", 4: "part", 5: "assembly", 6: "text",
             7: "technology_assembly"}
ksLUnMM, ksMUnKG = 1, 1
ksHideMessageYes, ksHideMessageNo = 1, 2   # IApplication.HideMessage: KOMPAS answers its own questions
o3d_face, o3d_edge = 6, 7
ksObjectRasterConvertParameters = 10130
ksObjectChoiceMaterialDialogParam = 10135
ksCMEditUndo = 57643
ksCMEditRedo = 57644  # MFC ID_EDIT_REDO, next to ID_EDIT_UNDO
ksRasterFormatPNG = 3
ksObjectAdditionConvertParameters = 10131
ksRasterFormatSVG = 51
# ksObj3dTypeEnum (tests/contracts/v25.json)
o3d_planeXOY, o3d_planeXOZ, o3d_planeYOZ = 1, 2, 3
o3d_axisOX, o3d_axisOY, o3d_axisOZ = 71, 72, 73
o3d_bossExtrusion, o3d_cutExtrusion = 25, 26
o3d_bossRotated, o3d_cutRotated = 28, 29
o3d_bossLoft, o3d_cutLoft, o3d_bossEvolution, o3d_cutEvolution = 31, 32, 46, 47
o3d_planeOffset = 14
o3d_meshCopy, o3d_circularCopy, o3d_mirrorOperation, o3d_mirrorAllOperation = 35, 36, 48, 49
o3d_mateConstraintGroup = 143
o3d_PointDrivenPattern = 507
o3d_TablePattern = 522               # ksConstants3D.h: «Массив операций по таблице из файла» (s186)
o3d_circPartArray, o3d_meshPartArray = 38, 39   # ksConstants3D.h: component patterns of an assembly (s187)
o3d_vertex = 8
dtNormal, dtReverse, dtBoth, dtMiddlePlane = 0, 1, 2, 3
etBlind, etThroughAll = 0, 1
etUpToVertexTo, etUpToSurfaceTo, etUpToNearSurface = 2, 4, 6   # ksEndTypeEnum (plan 09 П.19)
DEFAULT_NAME_RE = re.compile(r"^.+:\d+$")  # «Элемент выдавливания:2», «Эскиз:1»
TREE_PAGE = 200
STR_LIMIT = 512
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")


def clean(s: Any) -> str:
    """Strings read from models are DATA (prompt-injection surface): strip control/bidi chars, cap length."""
    s = _CTRL_RE.sub("", "" if s is None else str(s))
    return s if len(s) <= STR_LIMIT else s[:STR_LIMIT - 1] + "…"  # total stays within the limit


def flag(values: dict[str, Any] | Any, key: str, default: bool = False) -> bool:
    """A true/false flag of a free dict (perf be320c3: `bool("false")` is True, so a string silently FLIPPED the flag
    — closed a net, mirrored an arc, made a variable external, hid a group). Accepts the JSON booleans and 0/1 (the
    same the pydantic bool arguments take), refuses anything else as VALIDATION instead of guessing.
    `values` is the dict itself, so `flag(e, "ccw", True)`; a missing key gives the default."""
    from ..errors import Code, KompasMcpError
    v = values.get(key) if isinstance(values, dict) else None
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, int | float) and v in (0, 1):        # JSON booleans arrive as 0/1 too, and a computed flag
        return bool(v)                                    # may be 1.0 (perf ff2ef5e: it was refused)
    raise KompasMcpError(Code.VALIDATION, f"{key}: {v!r} is not true/false",
                         hint="give true or false (0/1 also works)")


def _load_modules() -> dict[str, Any]:
    from ..com.genpath import load_modules  # locked, verified, self-healing (live 0.7.1 corruption)
    return load_modules(INSTALL.tlbs, GEN_PATH)


MODS = _load_modules()
api7 = MODS["api7"]


def cast(obj: Any, iface: str, lib: Any = None) -> Any:
    lib = lib or api7
    cls = getattr(lib, iface)
    ole = obj._oleobj_ if hasattr(obj, "_oleobj_") else obj
    return cls(ole.QueryInterface(cls.CLSID, pythoncom.IID_IDispatch))


def same_file(a: str, b: str) -> bool:
    """Do two paths name one file (the same file through a short name or another case counts)?"""
    import os
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def as_list(x: Any) -> list[Any]:
    """KOMPAS returns None for 0 items, a bare object for 1 item and a tuple for more (spike test_part_ops)."""
    if x is None:
        return []
    if isinstance(x, (list, tuple)):
        return list(x)
    return [x]


def vdot(a: Any, b: Any) -> float:
    """Dot product of two 3-vectors."""
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vsub(a: Any, b: Any) -> tuple[float, float, float]:
    """Component-wise subtraction of two 3-vectors."""
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def transform_point(m: Any, p: Any) -> tuple[float, float, float]:
    """An assembly point from a component's own point: m = GetMatrix3D (rows X, Y, Z, origin)."""
    return tuple(m[12 + k] + p[0] * m[k] + p[1] * m[4 + k] + p[2] * m[8 + k] for k in range(3))


def sheet_frame(ls: Any) -> tuple[float, float, float]:
    """The field of a sheet inside its frames: left, top, bottom (sheet mm)."""
    pl = ls.GetPlaceInsideFrames()
    x0, ytop, _x1, ybot = (float(v) for v in pl[1:5])
    return x0, ytop, ybot


@contextmanager
def off_recent_list(app: Any) -> Iterator[None]:
    """A temporary copy the server opens and deletes right after must not go to KOMPAS's recent list: the start
    page draws previews of that list and crashed on files gone (crash A, docs/perf/CRASHES.md; s60: Open through
    the API adds the file while «Добавлять открываемые файлы в список недавних документов» is on). The user's value
    comes back at the end (perf c057bfb P1)."""
    ss, was = None, False
    try:
        ss = app.SystemSettings
        was = bool(ss.EnableAddFilesToRecentList)
        if was:
            ss.EnableAddFilesToRecentList = False
    except pythoncom.com_error:
        ss = None
    try:
        yield
    finally:
        if ss is not None and was:
            try:
                ss.EnableAddFilesToRecentList = True
            except pythoncom.com_error:
                pass


def try_cast(obj: Any, iface: str) -> Any | None:
    if obj is None:        # a document KOMPAS lists but cannot give (a doc_open stuck past its timeout): no INTERNAL
        return None
    try:
        return cast(obj, iface)
    except pythoncom.com_error:
        return None


def normal_at(face: Any, u: float, v: float) -> tuple[float, float, float]:
    """The normal of an IFace AT GetPoint(u, v) (s73): GetPoint takes the face's parameters normalised to 0..1,
    GetNormal the surface's own (a cylinder's angle in radians) — GetSurfaceParam converts. KOMPAS's normal points
    out of the material (s72)."""
    ok, su, sv = face.GetSurfaceParam(u, v)
    if not ok:
        raise pythoncom.com_error(-1, "GetSurfaceParam failed", None, None)
    _, nx, ny, nz = face.GetNormal(su, sv)
    return (float(nx), float(ny), float(nz))


def kompas_major() -> str | None:
    """'25' from …\\KOMPAS-3D v25\\Bin — picks the matching ProgramData thread.db when several versions exist."""
    try:
        m = re.search(r"v(\d+)", INSTALL.exe.parent.parent.name)
        return m.group(1) if m else None
    except Exception:  # noqa: BLE001
        return None


def keeps_user_doc(fn: Any) -> Any:
    """Method decorator (rule R13): the document `d` (the first argument after self) is made active for the call —
    API5 works in the active document only — and the document the user had in front comes back after it, also when
    the call raises. For the read-side helpers that call it after every drawing operation (crash B's stack)."""
    import functools

    @functools.wraps(fn)
    def wrapper(self: Any, d: Any, *args: Any, **kwargs: Any) -> Any:
        with self._activated(d):
            return fn(self, d, *args, **kwargs)
    return wrapper


def keeps_doc_front(fn: Any) -> Any:
    """Method decorator for a public drawing operation (`doc` = the first argument after self): the drawing is made
    active ONCE around the whole operation and the user's document comes back at its end (perf 53344e7 P2: every
    helper switching the window itself cost two switches per call — the helpers inside find the drawing in front
    already and write nothing)."""
    import functools

    @functools.wraps(fn)
    def wrapper(self: Any, doc: Any, *args: Any, **kwargs: Any) -> Any:
        d, _ref = self._resolve(doc)
        with self._activated(d):
            return fn(self, doc, *args, **kwargs)
    return wrapper
