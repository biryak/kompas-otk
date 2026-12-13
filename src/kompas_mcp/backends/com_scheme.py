"""Schemes on a sheet (plan 10-И П7): an УГО insertion carries the server's attribute (designator, name, pins, s258);
the scheme is read back as a list of elements and nets from that attribute and the wires (s271: the values read in a
fresh KOMPAS without the server's .lat)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ..errors import Code, KompasMcpError
from ..scheme import COLUMNS, MARK, Element, nets, pins_parse, pins_text, place, wires_through
from .com_base import as_list, cast, pythoncom

ksStringAttr = 3
TYPE_NAME = "kompas_mcp УГО"


def _lat_dir() -> Path:
    """%TEMP%/kompas-mcp-ugo: KOMPAS refuses to make a .lat directly under %LOCALAPPDATA%/<folder> (Update False,
    no error; live 04.12), takes it in %TEMP% and Documents. The type file is not needed to READ (s271): lost with
    the temp folder, it is made again with a new number, the attributes are found by their first column."""
    import tempfile
    return Path(tempfile.gettempdir()) / "kompas-mcp-ugo"


def fragment_name(file: str) -> str:
    """The name of an inserted fragment: the file's stem, or the last part of «lib.lfr|folder|name» (s273)."""
    if "|" in file:
        return file.rsplit("|", 1)[1]
    return os.path.splitext(os.path.basename(file))[0]


def _frw_dir() -> Path:
    """%TEMP%/kompas-mcp-ugo/frw: the fragments made from the Electric base (never the repository). KOMPAS does not
    write a fragment under %LOCALAPPDATA%/<folder> either (SaveAs ok, no file; live 04.12, as the .lat); lost with the
    temp folder, a fragment is made again from the base."""
    return _lat_dir() / "frw"


class SchemeOps:
    """Mixin for ComBackend: УГО attributes and the scheme read as a list."""

    _ugo_numb: float | None = None

    def _ugo_type(self) -> tuple[float, str]:
        """The server's attribute type (its .lat in _lat_dir, made once; its number kept in a file beside it)."""
        d = _lat_dir()
        lat, meta = d / "kompas_mcp_ugo.lat", d / "kompas_mcp_ugo.json"
        if not lat.is_file():                 # the temp folder was cleaned: the type is made again
            self._ugo_numb = None
        if self._ugo_numb is None and lat.is_file() and meta.is_file():
            try:
                self._ugo_numb = float(json.loads(meta.read_text(encoding="utf-8"))["numb"])
            except (OSError, ValueError, KeyError):
                self._ugo_numb = None
        if self._ugo_numb is None:
            d.mkdir(parents=True, exist_ok=True)
            at = cast(cast(self.app(), "IAttrTypeMng").CreateAttrType(str(lat)), "IAttributeType")
            at.TypeName = TYPE_NAME
            for k, name in enumerate(COLUMNS):
                at.AddColumn(k, ksStringAttr, name)
            if not at.Update(""):                 # s258: Update(password) — without it «Несовпадение типов»
                raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not make the УГО attribute type",
                                     details=self._kerr())
            self._ugo_numb = float(at.UniqueNumb)
            meta.write_text(json.dumps({"numb": self._ugo_numb}), encoding="utf-8")
        return self._ugo_numb, str(lat)

    def _ugo_inserts(self, doc: str, objects: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """drw_draw insert with `ugo` (a symbol of the KOMPAS-Электрик base, s272): its .frw (made once into the
        local folder), the УГО name and — with refdes and no pins of the caller — the base's pins. The drawing is made
        user's document is put in front again when a fragment had to be made."""
        if not any(isinstance(o, dict) and o.get("type") == "insert" and o.get("ugo") for o in objects):
            return objects
        from ..ecad import ugo_ke
        db = ugo_ke.find_db()
        if db is None:
            raise KompasMcpError(Code.NOT_FOUND, "the KOMPAS-Электрик base (bdk_SQLite.db) is not on this machine",
                                 hint="insert a .frw fragment by file, or set KOMPAS_MCP_ELECTRIC_DB")
        made = False
        prev = self.app().ActiveDocument            # making a fragment opens and closes a window of its own
        out = []
        for i, o in enumerate(objects):
            if not (isinstance(o, dict) and o.get("type") == "insert" and o.get("ugo")):
                out.append(o)
                continue
            if o.get("file"):
                raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (insert): ugo or file, not both")
            try:
                u, full = ugo_ke.load(str(o["ugo"]), db)
            except ValueError as e:
                raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (insert): {e}",
                                     hint="select(kind='ugo', query=…) lists the base's symbols") from None
            path = _frw_dir() / f"{u.guid}-{ugo_ke.DECODER}.frw"
            if not path.is_file():
                self._ugo_make_frw(u, path)
                made = True
            e = {k: v for k, v in o.items() if k != "ugo"}
            e["file"] = str(path)
            if e.get("refdes"):
                e.setdefault("symbol", full)
                if not e.get("pins"):
                    e["pins"] = {k: list(v) for k, v in u.pins.items()}
            out.append(e)
        if made:                                    # the user's document in front again (drw_draw then fronts ours)
            self._reactivate(prev, self._resolve(doc)[0])
        return out

    @staticmethod
    def _lfr_inserts(objects: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """drw_draw insert with `fragment` «library.lfr|folder|…|name» (plan 10-И П7, Э16, s273): a fragment of a
        KOMPAS library by its name, inserted by reference «<library file>|folder|name»."""
        from .. import lfr
        out = []
        for i, o in enumerate(objects):
            if not (isinstance(o, dict) and o.get("type") == "insert" and o.get("fragment")):
                out.append(o)
                continue
            if o.get("file") or o.get("ugo"):
                raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (insert): one of file, ugo, fragment")
            try:
                p, inner = lfr.resolve(str(o["fragment"]))
            except ValueError as e:
                raise KompasMcpError(Code.VALIDATION, f"objects[{i}] (insert): {e}",
                                     hint="select(kind='fragment', query=…) lists the libraries' fragments") from None
            e = {k: v for k, v in o.items() if k != "fragment"}
            e["file"] = f"{p}|{inner}"
            out.append(e)
        return out

    def _ugo_make_frw(self, u: Any, path: Path) -> None:
        """The symbol drawn into a new fragment and saved; the fragment is closed whatever happens."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part.frw")
        h = self.doc_create("fragment")["document"]["doc"]
        try:
            self.drw_draw(h, 0, u.objects)
            h = self.doc_save(h, str(tmp))["document"]["doc"]
        finally:
            try:
                cast(self._resolve(h)[0], "IKompasDocument").Close(0)
            except (KompasMcpError, pythoncom.com_error):
                pass
        os.replace(tmp, path)

    def _ugo_attach(self, d: Any, ins: Any, e: dict[str, Any]) -> None:
        """The designator, name, pins and УГО name on an insertion (drw_draw insert with refdes)."""
        numb, lat = self._ugo_type()
        a = cast(d, "IKompasDocument1").CreateAttr(numb, lat, ins)
        if a is None:
            raise KompasMcpError(Code.KOMPAS_ERROR, "KOMPAS did not put the attribute on the insertion",
                                 details=self._kerr())
        a = cast(a, "IAttribute")
        pins = {str(k): (float(v[0]), float(v[1])) for k, v in (e.get("pins") or {}).items()}
        symbol = e.get("symbol") or fragment_name(str(e["file"]))
        for k, val in enumerate((MARK, str(e["refdes"]).strip(), str(e.get("name") or "").strip(), pins_text(pins),
                                 symbol)):
            if not a.SetValue("", 0, k, val):
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not write the attribute's {COLUMNS[k]}",
                                     details=self._kerr())

    def _ugo_attrs(self, d: Any) -> dict[int, list[str]]:
        """Insertion reference -> attribute values, for every attribute of the server's kind in the document."""
        out: dict[int, list[str]] = {}
        try:
            attrs = as_list(cast(d, "IKompasDocument1").Attributes(0, 0, 0, 0, 0, None))
        except pythoncom.com_error:
            return out
        for a in attrs:
            a = cast(a, "IAttribute")
            try:
                if str(a.Value(0, 0)) != MARK:
                    continue
                vals = [str(a.Value(0, k)) for k in range(len(COLUMNS))]
                for o in as_list(a.Objects):
                    out[int(cast(o, "IDrawingObject").Reference)] = vals
            except pythoncom.com_error:
                continue
        return out

    def scheme_read(self, d: Any) -> dict[str, Any] | None:
        """Per view: the УГО insertions with the server's attribute (designator, name, УГО, place, pins on the sheet)
        and the nets the wires (line segments of the same view) make. None when the document has no such insertion."""
        attrs = self._ugo_attrs(d)
        if not attrs:
            return None
        coll = self._views(d)
        out: list[dict[str, Any]] = []
        bad: list[str] = []
        dup_pins: list[dict[str, Any]] = []
        for i in range(coll.Count):
            v = coll.View(i)
            iv = cast(v, "IView")
            dc = cast(v, "IDrawingContainer")
            io = dc.InsertionObjects
            els: list[Element] = []
            irefs: list[int] = []
            for k in range(int(io.Count)):
                f = cast(io.Item(k), "IInsertionFragment")
                vals = attrs.get(int(cast(f, "IDrawingObject").Reference))
                if vals is None:
                    continue
                pl = f.GetPlacement()
                x, y, ang, mir = float(pl[1]), float(pl[2]), float(pl[3]), bool(pl[4])
                sc = float(f.Scale or 1.0)
                raw_names = [part.rpartition(":")[0].strip() for part in (vals[3] or "").split(";") if part.strip()]
                same = sorted({n for n in raw_names if n and raw_names.count(n) > 1})
                if same:
                    dup_pins.append({"ref": vals[1], "pins": same})    # a dict would silently keep the last one
                try:
                    pins = pins_parse(vals[3])
                except ValueError:
                    bad.append(vals[1])
                    pins = {}
                els.append(Element(vals[1], vals[2], vals[4], x, y, ang,
                                   {n: place(p, x, y, ang, mir, sc) for n, p in pins.items()}))
                irefs.append(int(cast(f, "IDrawingObject").Reference))
            if not els:
                continue
            wires = []
            for o in as_list(dc.Objects(1)):                  # line segments (a drawn polyline is segments too)
                q = cast(o, "ILineSegment")
                wires.append(((float(q.X1), float(q.Y1)), (float(q.X2), float(q.Y2))))
            n = nets(els, wires)
            row: dict[str, Any] = {
                "view": int(iv.Number),
                "elements": [{"ref": e.ref, "name": e.name, "symbol": e.symbol, "x": round(e.x, 3),
                              "y": round(e.y, 3), "angle": round(e.angle, 3),
                              "pins": {k: [round(p[0], 3), round(p[1], 3)] for k, p in e.pins.items()}}
                             for e in els],
                "nets": n.nets}
            # ГОСТ 2.702: a line of connection must not pass through the body of a symbol — the element boxes come
            # from API5 ksGetObjGabaritRect (sheet mm), as the layout checks read them
            try:
                with self._activated(d):                 # put the user's document back (R13)
                    k5 = self._k5()
                    doc2d = k5.ActiveDocument2D()
                    rp = k5.GetParamStruct(15)
                    boxes: dict[str, tuple[float, float, float, float]] = {}
                    for ref, el in zip(irefs, els, strict=False):
                        if doc2d.ksGetObjGabaritRect(ref, rp):
                            b, top = rp.GetpBot(), rp.GetpTop()
                            boxes[el.ref] = (float(b.x), float(b.y), float(top.x), float(top.y))
                    hits = wires_through(wires, boxes) if boxes else []
                if hits:
                    row["wire_through"] = hits[:10]
            except pythoncom.com_error:
                pass
            if n.unconnected:
                row["unconnected_pins"] = n.unconnected
            if n.single:
                row["wire_to_nothing"] = n.single
            if n.open_ends:
                row["open_wire_ends"] = n.open_ends[:20]
            out.append(row)
        res: dict[str, Any] = {"views": out, "elements": sum(len(r["elements"]) for r in out),
                               "note": "elements: the УГО inserted with refdes (drw_draw insert); nets: pins joined by "
                                       "line segments of the same view, an end on a pin or on another wire"}
        if bad:
            res["pins_unreadable"] = bad
        if dup_pins:
            res["pins_duplicated"] = dup_pins
        return res
