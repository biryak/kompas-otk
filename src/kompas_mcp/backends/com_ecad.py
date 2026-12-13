"""Printed board units from ECAD (plan 10-И П1): an IDF board file (+ its IDF library, + a BOM, + a folder of component
models) turned into a board part and an assembly of components. Spikes s253 (board volume exact, raw insertion 40×
faster than one asm_add_component per component), s254 (designator per instance, FOOTPRINT as a user string
property), s257 (the same data read back gives the source IDF)."""

from __future__ import annotations

import math
import os
import re
import shutil
from typing import Any

from ..ecad.bom import Bom, parse_bom
from ..ecad.idf import IDF_BOARD_EXT, Board, parse_board
from ..ecad.idf_lib import Package, find_package, parse_library
from ..ecad.outline import loop_entities, loops, package_entities
from ..ecad.refdes import duplicates
from ..errors import Code, KompasMcpError
from .com_base import cast, clean

IDF_LIB_EXT = (".emp", ".pro", ".lib", ".ldf")
MODEL_EXT = (".m3d", ".a3d")
MIN_HEIGHT_MM = 0.01        # a package height below this is «no height» in the IDF library
NO_HEIGHT_MM = 0.1          # a package without height in the IDF library gets a body this thick (said as assumed)
FOOTPRINT = "FOOTPRINT"     # the user string property of the assembly that keeps the package of every instance
ksPropertyDataTypeString = 3
SOURCE = "source"         # the IDF board file kept in the board unit's folder: an update compares the board with it


def is_idf_board(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in IDF_BOARD_EXT


def _norm(s: str) -> str:
    return re.sub(r"[^0-9a-zа-яё]", "", s.lower())


def _safe(s: str) -> str:
    return re.sub(r'[<>:"/\\|?*\s]+', "_", s).strip("._") or "pkg"


def find_library(board_path: str) -> str | None:
    """The IDF library of a board: a file of the same name next to it (.emp / .pro / …), any case."""
    folder, stem = os.path.split(board_path)
    stem = os.path.splitext(stem)[0].lower()
    for f in sorted(os.listdir(folder or ".")):
        s, e = os.path.splitext(f)
        if s.lower() == stem and e.lower() in IDF_LIB_EXT:
            return os.path.join(folder, f)
    return None


def match_models(keys: list[tuple[str, str]], models_dir: str) -> tuple[dict[tuple[str, str], str], dict[str, list]]:
    """Component models by name, as the ECAD-KOMPAS converter does: a model whose file name contains the part name or
    the package name (letters and digits only, any case). One candidate - used; several - the one holding both names,
    else none (said as ambiguous). Returns {(package, part): file} and {"ambiguous": [...]}."""
    files = [f for f in sorted(os.listdir(models_dir)) if os.path.splitext(f)[1].lower() in MODEL_EXT]
    stems = {f: _norm(os.path.splitext(f)[0]) for f in files}
    out: dict[tuple[str, str], str] = {}
    ambiguous: list[dict[str, Any]] = []
    for package, part in keys:
        names = [n for n in (_norm(part), _norm(package)) if len(n) >= 3]
        cand = [f for f in files if any(n in stems[f] for n in names)]
        if len(cand) > 1:
            both = [f for f in cand if all(n in stems[f] for n in names)]
            if len(both) == 1:
                cand = both
            else:
                ambiguous.append({"package": package, "part": part, "models": cand[:5]})
                continue
        if cand:
            out[(package, part)] = os.path.join(models_dir, cand[0])
    return out, {"ambiguous": ambiguous}


def placement_matrix(x: float, y: float, z: float, rot_deg: float, top: bool) -> list[float]:
    """IPlacement3D matrix of a component: X axis turned by rot about Z; a BOTTOM component is turned over about X
    (its Z axis down, rotation mirrored), as IDF reads (s253, s257: 26 of 26 back equal)."""
    r = math.radians(rot_deg)
    xa = [math.cos(r), math.sin(r) if top else -math.sin(r), 0.0]
    za = [0.0, 0.0, 1.0 if top else -1.0]
    ya = [za[1] * xa[2] - za[2] * xa[1], za[2] * xa[0] - za[0] * xa[2], za[0] * xa[1] - za[1] * xa[0]]
    return [*xa, 0.0, *ya, 0.0, *za, 0.0, x, y, z, 1.0]


def bom_vs_idf(rows: Bom, board: Board) -> list[dict[str, Any]]:
    """Components whose BOM footprint or value is not the IDF package or part name (first BOM row of a designator;
    spaces and case ignored)."""
    def norm(x: str) -> str:
        return "".join(x.split()).lower()
    first: dict[str, Any] = {}
    for r in rows.rows:
        first.setdefault(r.refdes, r)
    out = []
    for p in board.placements:
        r = first.get(p.refdes)
        if r is None:
            continue
        d: dict[str, Any] = {}
        if r.pattern and norm(r.pattern) != norm(p.package):
            d["footprint"] = {"bom": r.pattern, "idf": p.package}
        if r.value and p.part and norm(r.value) != norm(p.part):
            d["value"] = {"bom": r.value, "idf": p.part}
        if d:
            out.append({"refdes": p.refdes, **d})
    return out


class EcadOps:
    """Mixin for ComBackend: a board unit from IDF. The parts are built with the server's own sketch / extrude /
    save (each one checked as usual); the components go into the assembly in ONE stage (one Ctrl+Z, one rebuild)."""

    def _ecad_part(self, ents: list[dict[str, Any]], depth: float, path: str) -> None:
        h = self.doc_create("part")["document"]["doc"]
        try:
            sk = self.sketch_create(h, "XY", ents)["created"][0]
            self.part_extrude(h, sk, depth=depth)
            h = self.doc_save(h, path)["document"]["doc"]
        finally:
            try:
                cast(self._resolve(h)[0], "IKompasDocument").Close(0)
            except Exception:  # noqa: BLE001  (already closed / never made: the error above is what matters)
                pass

    @staticmethod
    def _ecad_folder(asm_path: str, name: str) -> str:
        base = os.path.join(os.path.dirname(asm_path), f"{_safe(name)}_ecad")
        out, k = base, 1
        while os.path.exists(out):                 # never write into a folder that is already there
            k += 1
            out = f"{base}_{k}"
        os.makedirs(out)
        return out

    def _ecad_bodies(self, board: Board, keys: list[tuple[str, str]], pkgs: dict[tuple[str, str], Package | None],
                     models: dict[tuple[str, str], str], folder: Any,
                     odd: list[dict[str, Any]]) -> tuple[dict[tuple[str, str], str], list[str]]:
        """Files of the components: a sample model when matched, else a body of the IDF library package built into
        folder() (called only when a body is needed). Returns {(package, part): file} and the packages with no
        height. A package outline of no area (pass 66 F-A2: «DB15M/RA» of Digdemo goes there and back) becomes the
        box of its points, or is left out when even that is flat; `odd` names each."""
        files: dict[tuple[str, str], str] = {}
        flat: list[str] = []
        used_names: set[str] = set()
        built: dict[int, str] = {}              # one body per library entry (stand-ins share their package's)
        for k in keys:
            pkg = pkgs[k]
            if pkg is None:
                continue
            if k in models:
                files[k] = models[k]
                continue
            if id(pkg) in built:
                files[k] = built[id(pkg)]
                continue
            name = _safe(pkg.package)
            if name.lower() in used_names:
                name = _safe(f"{pkg.package}_{pkg.part}")
            used_names.add(name.lower())
            height = pkg.height_mm
            if height < MIN_HEIGHT_MM:          # pass 66 F-A4: Protel writes 0.00001 mil for «no height»
                height = NO_HEIGHT_MM
                flat.append(pkg.package)
            ents, note = package_entities(pkg.outline)
            if note:
                odd.append({"package": pkg.package, "outline": note})
            if not ents:
                continue
            f = os.path.join(folder(), f"{name}.m3d")
            try:
                self._ecad_part(ents, height, f)
            except KompasMcpError as e:
                raise KompasMcpError(e.code, f"package {pkg.package!r} ({pkg.part}) of the IDF library: {e.message}",
                                     details=e.details, hint="fix its outline in the library file") from e
            files[k] = built[id(pkg)] = f
        return files, flat

    def _ecad_board_part(self, board: Board, path: str, folder: str) -> str:
        ents = [e for lp in loops(board.outline).values() for e in loop_entities(lp)]
        ents += [{"type": "circle", "xc": h.x_mm, "yc": h.y_mm, "r": h.dia_mm / 2} for h in board.holes]
        board_file = os.path.join(folder, f"{_safe(board.name or 'board')}.m3d")
        self._ecad_part(ents, board.thickness_mm, board_file)
        shutil.copyfile(path, os.path.join(folder, SOURCE + os.path.splitext(path)[1].lower()))  # for an update
        lib = find_library(path)        # pass 69: and its library — export(idf) writes the .emp of the board from it
        if lib:
            shutil.copyfile(lib, os.path.join(folder, SOURCE + os.path.splitext(lib)[1].lower()))
        return board_file

    @staticmethod
    def _footprint(pm: Any, kd: Any, create: bool) -> Any:
        fp = next((pm.GetProperty(kd, i) for i in range(int(pm.PropertyCount(kd)))
                   if str(pm.GetProperty(kd, i).Name) == FOOTPRINT), None)
        if fp is None and create:
            fp = cast(pm.AddProperty(kd, None), "IProperty")
            fp.Name, fp.DataType = FOOTPRINT, ksPropertyDataTypeString   # Double turned «0805» into 805.0
            fp.Update()
        return fp

    def _ecad_existing(self, d: Any, top: Any, board: Board, path: str) -> dict[str, Any] | None:
        """The board unit of this board already in the assembly (П1 update): the board part — a part with no
        designator from a «<board>_ecad[_k]» folder with the board's name — and the components — instances with a
        designator and a FOOTPRINT. None when the board is not there."""
        stem = _safe(board.name or os.path.splitext(os.path.basename(path))[0])
        folder_re = re.compile(re.escape(stem) + r"_ecad(_\d+)?$", re.I)
        pm = cast(self.app(), "IPropertyMng")
        fp = self._footprint(pm, cast(d, "IKompasDocument"), create=False)
        parts = top.Parts
        board_part, comps = None, {}
        for i in range(int(parts.Count)):
            p7 = cast(parts.Item(i), "IPart7")
            f = clean(p7.FileName)
            ref = clean(p7.Marking)
            if not ref:
                if board_part is None and folder_re.match(os.path.basename(os.path.dirname(f))) and \
                        os.path.splitext(os.path.basename(f))[0].lower() == _safe(board.name or "board").lower():
                    board_part = p7
                continue
            if fp is None:
                continue
            pkg = str(cast(p7, "IPropertyKeeper").GetPropertyValue(fp, None, True, True)[1] or "")
            if pkg:
                comps[ref] = (p7, pkg, f)
        if board_part is None:
            return None
        return {"board": board_part, "components": comps, "footprint": fp}

    def _ecad_board(self, doc: str, path: str, bom: str | None = None,
                    models_dir: str | None = None) -> dict[str, Any]:
        d, _d3, top = self._assembly(doc)
        self._guard_exploded(_d3, "inserting a board")
        asm_path = clean(cast(d, "IKompasDocument").PathName)
        if not asm_path:
            raise KompasMcpError(Code.VALIDATION, "save the assembly first (doc_save): the board part and the "
                                 "component bodies are written into a folder next to it")
        lib_path = find_library(path)
        if lib_path is None:
            raise KompasMcpError(Code.NOT_FOUND, "no IDF library next to the board",
                                 hint="the library file has the board's name with .emp / .pro / .lib")
        board: Board = parse_board(path)
        lib = parse_library(lib_path)
        rows: Bom | None = parse_bom(bom) if bom else None
        assumed: list[str] = []

        keys = sorted({(p.package, p.part) for p in board.placements})
        found = {k: find_package(lib, *k) for k in keys}
        pkgs: dict[tuple[str, str], Package | None] = {k: v[0] for k, v in found.items()}
        stand_in = sorted(f"{k[1]} ({k[0]})" for k, (v, exact) in found.items() if v is not None and not exact)
        if stand_in:                            # pass 66 F-A9: the package's entry of another part was taken unsaid
            assumed.append("ПРИНЯТО ИИ: в библиотеке IDF нет записи этой детали, взята рамка и высота того же корпуса "
                           f"другой детали — {', '.join(stand_in)}, подтвердить")
        missing = sorted({k[0] for k, v in pkgs.items() if v is None})
        models: dict[tuple[str, str], str] = {}
        report: dict[str, Any] = {}
        if models_dir:
            models, report = match_models([k for k in keys if pkgs[k] is not None], models_dir)
        old = self._ecad_existing(d, top, board, path)
        made: list[str] = []

        def folder() -> str:
            if not made:
                made.append(self._ecad_folder(asm_path, board.name or os.path.splitext(os.path.basename(path))[0]))
            return made[0]

        if old is None:
            board_file = self._ecad_board_part(board, path, folder())
            need = keys
        else:
            board_file = ""
            src = self._ecad_source(old["board"])
            if src is None or _board_geometry(parse_board(src)) != _board_geometry(board):
                board_file = self._ecad_board_part(board, path, folder())
            have = {(c[1], ref) for ref, c in old["components"].items()}
            need = sorted({(p.package, p.part) for p in board.placements if (p.package, p.refdes) not in have})
        odd: list[dict[str, Any]] = []
        try:
            files, flat = self._ecad_bodies(board, need, pkgs, models, folder, odd)
        except BaseException:
            if made:                                # a folder this call made holds only its own unfinished files
                shutil.rmtree(made[0], ignore_errors=True)
            raise
        if odd:
            said: dict[str, str] = {}
            for o in odd:                       # one word a package (SOIC16A of three parts was said three times)
                note = o["outline"]
                if "left out" in note:          # Modfax PLCC28A: which components are not in the unit
                    refs = sorted(p.refdes for p in board.placements if p.package == o["package"])
                    note += f" ({', '.join(refs)})"
                said.setdefault(o["package"], note)
            assumed.append("ПРИНЯТО ИИ: корпуса с вырожденной рамкой в библиотеке IDF — "
                           + "; ".join(f"{k}: {v}" for k, v in said.items()) + ", подтвердить")
        if flat:
            assumed.append(f"ПРИНЯТО ИИ: высота {NO_HEIGHT_MM} мм у корпусов без высоты в библиотеке IDF "
                           f"({', '.join(sorted(set(flat)))}), подтвердить")
        if models:
            assumed.append("ПРИНЯТО ИИ: модель компонента стоит своим началом координат в точке компонента IDF, "
                           "ось Z — от платы, подтвердить")
        if board.units != "MM":
            assumed.append(f"единицы IDF {board.units} пересчитаны в мм")

        names: dict[str, str] = {}
        for r in rows.rows if rows else []:
            names.setdefault(r.refdes, r.name)  # a repeated designator keeps its FIRST row, as the ПЭ3 (pass 66 C-1)

        def matrix(p: Any) -> list[float]:
            top_side = p.side == "TOP"
            return placement_matrix(p.x_mm, p.y_mm, board.thickness_mm + p.z_mm if top_side else -p.z_mm,
                                    p.rot_deg, top_side)

        def insert(parts: Any, fp: Any, p: Any) -> None:
            comp = parts.AddFromFile(files[(p.package, p.part)], True, False)
            if comp is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not insert {p.refdes}", details=self._kerr())
            p7 = cast(comp, "IPart7")
            cast(p7.Placement, "IPlacement3D").InitByMatrix3D(matrix(p))
            p7.UpdatePlacement(True)
            p7.Marking = p.refdes
            p7.Name = names.get(p.refdes) or p.part
            p7.Fixed = True                     # on its IDF place, as the KOMPAS converter (pass 66 F-A7)
            p7.CreateSpcObjects = False         # not a row of «Детали»: spec_create writes «Прочие изделия» (s265)
            p7.Update()
            cast(p7, "IPropertyKeeper").SetPropertyValue(fp, p.package, True)

        def info_common() -> dict[str, Any]:
            xs = [q[1] for q in board.outline]
            ys = [q[2] for q in board.outline]
            info: dict[str, Any] = {
                "name": board.name, "file": board_file or clean(old["board"].FileName) if old else board_file,
                "thickness_mm": board.thickness_mm,
                "size_mm": [round(max(xs) - min(xs), 4), round(max(ys) - min(ys), 4)] if xs else [0.0, 0.0],
                "holes": len(board.holes),
                "components": sum(1 for p in board.placements if files.get((p.package, p.part))
                                  or (old and p.refdes in old["components"]
                                      and old["components"][p.refdes][1] == p.package)),
                "assumed": assumed}
            skipped = [p.refdes for p in board.placements if pkgs.get((p.package, p.part)) is None]
            if missing:
                info["not_in_library"] = {"packages": missing, "components_skipped": skipped}
            if board.skipped:
                info["idf_sections_skipped"] = board.skipped
            if models_dir:
                info["models"] = {"used": sorted({k[0] for k in models}),
                                  "boxes": sorted({k[0] for k in keys if pkgs[k] is not None and k not in models}),
                                  **report}
            if rows is not None:
                refs = {p.refdes for p in board.placements}
                info["bom"] = {"dialect": rows.dialect,
                               "unmatched_rows": sorted(r.refdes for r in rows.rows if r.refdes not in refs),
                               "without_bom_row": sorted(refs - set(names))}
                diff = bom_vs_idf(rows, board)
                if diff:                        # pass 66 C-11: another value / footprint in the BOM was taken unsaid
                    info["bom"]["differs_from_idf"] = diff
                    info["bom"]["differs_note"] = ("the name is the BOM's, the body and place are the IDF's: check "
                                                   "which file is right")
                dup = duplicates([r.refdes for r in rows.rows])
                if dup:
                    info["bom"]["duplicate_designators"] = dup
                if rows.without_refdes:
                    info["bom"]["rows_without_designator"] = rows.without_refdes
            return info

        if old is not None:
            return self._ecad_update(doc, board, old, files, insert, matrix, names, info_common, board_file)
        todo = [p for p in board.placements if files.get((p.package, p.part))]

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            parts = ctx["part"].Parts
            n0 = int(parts.Count)
            b = parts.AddFromFile(board_file, True, False)
            if b is None:
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not insert the board part", details=self._kerr())
            b7 = cast(b, "IPart7")
            b7.Fixed = True
            if board.name:
                b7.Name = board.name              # the board's name from the IDF header (pass 66 C-3)
                b7.Update()
            mat = clean(b7.Material)
            if mat:
                assumed.append(f"материал платы и корпусов — «{mat}» из шаблона детали, в IDF его нет: масса узла "
                               "неверна; материал платы — part_set_properties(material_id) / material_pick")
            fp = self._footprint(cast(self.app(), "IPropertyMng"), cast(ctx["d"], "IKompasDocument"), create=True)
            for p in todo:
                insert(parts, fp, p)
            if int(parts.Count) != n0 + 1 + len(todo):
                raise KompasMcpError(Code.VERIFY_FAILED, f"{int(parts.Count) - n0} components in the assembly "
                                     f"after the insertion, {1 + len(todo)} expected")
            ctx["results"].append(b)
            return {"created": [b], "extra": {"board": info_common()}}
        return self._stage(doc, "asm_add_component", body, "volume_up")

    @staticmethod
    def _ecad_source(board_part: Any) -> str | None:
        folder = os.path.dirname(clean(board_part.FileName))
        for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if os.path.splitext(f)[0] == SOURCE and os.path.splitext(f)[1].lower() in IDF_BOARD_EXT:
                return os.path.join(folder, f)
        return None

    def _ecad_update(self, doc: str, board: Board, old: dict[str, Any], files: dict[tuple[str, str], str],
                     insert: Any, matrix: Any, names: dict[str, str], info_common: Any,
                     board_file: str) -> dict[str, Any]:
        """П1 «обновить состав»: the board already in the assembly gets the new revision — components added,
        removed, moved (turned, the other side), with another package; names from the BOM; the board part replaced
        when its outline / holes / thickness changed. The answer: was / now per designator."""
        new = {p.refdes: p for p in board.placements}
        comps = old["components"]

        def where(m: list[float]) -> list[Any]:
            top_side = m[10] > 0
            rot = math.degrees(math.atan2(m[1] if top_side else -m[1], m[0])) % 360
            return [round(m[12], 4), round(m[13], 4), round(rot, 3), "TOP" if top_side else "BOTTOM"]

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            parts = ctx["part"].Parts
            fp = old["footprint"] or self._footprint(cast(self.app(), "IPropertyMng"),
                                                     cast(ctx["d"], "IKompasDocument"), create=True)
            upd: dict[str, Any] = {"added": [], "removed": [], "moved": [], "package_changed": [], "renamed": [],
                                   "unchanged": 0, "board_replaced": bool(board_file)}
            created = []
            for ref, (p7, pkg, _f) in sorted(comps.items()):
                p = new.get(ref)
                if p is None or p.package != pkg:
                    if not cast(p7, "IFeature7").Delete():
                        raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS refused to delete {ref}",
                                             details=self._kerr())
                    if p is None or not files.get((p.package, p.part)):     # gone, or its new package unknown
                        upd["removed"].append(ref)
                    elif files.get((p.package, p.part)):
                        insert(parts, fp, p)
                        upd["package_changed"].append({"refdes": ref, "was": pkg, "now": p.package})
                    continue
                m = list(cast(p7.Placement, "IPlacement3D").GetMatrix3D())
                want = matrix(p)
                if max(abs(a - b) for a, b in zip(m, want, strict=True)) > 1e-6:
                    p7.Fixed = False
                    cast(p7.Placement, "IPlacement3D").InitByMatrix3D(want)
                    p7.UpdatePlacement(True)
                    p7.Fixed = True
                    p7.Update()
                    upd["moved"].append({"refdes": ref, "was": where(m), "now": where(want)})
                else:
                    upd["unchanged"] += 1
                name = names.get(ref)
                if name and clean(p7.Name) != name:
                    upd["renamed"].append({"refdes": ref, "was": clean(p7.Name), "now": name})
                    p7.Name = name
                    p7.Update()
            for ref, p in sorted(new.items()):
                if ref not in comps and files.get((p.package, p.part)):
                    insert(parts, fp, p)
                    upd["added"].append(ref)
            if board_file:
                b = parts.AddFromFile(board_file, True, False)
                if b is None:
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not insert the new board part",
                                         details=self._kerr())
                cast(old["board"], "IPart7").Fixed = False
                if not cast(old["board"], "IFeature7").Delete():
                    raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS refused to delete the old board part",
                                         details=self._kerr())
                cast(b, "IPart7").Fixed = True
                created.append(b)
            elif self._ecad_source(old["board"]) is None:
                upd["board_not_compared"] = "the board part was built before sources were kept: its outline and " \
                                            "holes are not compared; delete it and add the board again to rebuild"
            info = info_common()
            info["update"] = upd
            return {"created": created, "extra": {"board": info}}
        return self._stage(doc, "asm_add_component", body, None)


def _board_geometry(b: Board) -> tuple[Any, ...]:
    return (round(b.thickness_mm, 6), tuple((lp, round(x, 6), round(y, 6), round(a, 6)) for lp, x, y, a in b.outline),
            tuple(sorted((round(h.dia_mm, 6), round(h.x_mm, 6), round(h.y_mm, 6)) for h in b.holes)))
