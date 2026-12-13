"""inspect_model(sections=["electrical"]) — the cross-check of a printed board unit (plan 10-И П6): its designators
against the ПЭ3 (drawing tables of pe3_create), the board rows of its specification («Прочие изделия», designators
in «Примечание») and the source IDF; duplicates and components without a designator; in a device assembly, the
connectors with no mating part. The counterpart documents are found as the specification review finds its
assembly: OPEN in KOMPAS, by the designation in their title block (the unit's designation; + «ПЭ3» for the list)."""

from __future__ import annotations

import os
import re
from typing import Any

from ..ecad.idf import parse_board
from ..ecad.pe3 import pe3_read
from ..ecad.refdes import split_refdes
from ..errors import Code, KompasMcpError
from ..stamp_text import field_text
from .com_asm_check import box_in
from .com_base import cast, clean, ksDocumentAssembly, ksDocumentSpecification

ksDocumentDrawing = 1
BOARD_DIR = re.compile(r"_ecad(_\d+)?$", re.I)   # the folder asm_add_component(IDF) makes
CONNECTOR_CODES = {"X", "XP", "XS", "XW"}       # ГОСТ 2.710: plugs, sockets, coaxial — a part that mates with them


def _stamp_designation(kd: Any) -> str:
    st = kd.LayoutSheets.Item(0).Stamp
    return field_text(clean(st.Text(2).Str)).strip() if st.IsCellPresent(2) else ""


def _key(s: str) -> str:
    return "".join(s.split()).upper()


class ElectricalOps:
    """Mixin for ComBackend: electrical_review."""

    def _pe3_tables(self, d: Any) -> list[tuple[str, str, str, str]]:
        """Rows of every 4-column drawing table of a ПЭ3 drawing, in the order they were made (sheet by sheet)."""
        tabs = cast(self._views(d).ViewByNumber(0), "ISymbols2DContainer").DrawingTables
        rows: list[tuple[str, str, str, str]] = []
        for i in range(int(tabs.Count)):
            tb = cast(tabs.Item(i), "ITable")
            if int(tb.ColumnsCount) != 4:
                continue
            for r in range(int(tb.RowsCount)):
                cell = [clean(cast(cast(tb.Cell(r, c), "ITableCell").Text, "IText").Str) for c in range(4)]
                rows.append((cell[0], cell[1], cell[2], cell[3]))
        return rows

    def _counterparts(self, mark: str) -> tuple[Any, Any, list[str]]:
        """The open ПЭ3 drawing and specification of the unit with designation `mark`; notes when not exactly one."""
        pe3 = [kd for kd in self._iter_docs() if kd.DocumentType == ksDocumentDrawing
               and _key(_stamp_designation(kd)) == _key(mark) + "ПЭ3"]
        spc = [kd for kd in self._iter_docs() if kd.DocumentType == ksDocumentSpecification
               and _key(_stamp_designation(kd)).removesuffix("СП") == _key(mark)]
        notes = []
        for what, found in (("ПЭ3", pe3), ("specification", spc)):
            if len(found) > 1:
                notes.append(f"{len(found)} open documents are the {what} of {mark}: leave one open")
        return (pe3[0] if len(pe3) == 1 else None), (spc[0] if len(spc) == 1 else None), notes

    def _scheme_of(self, mark: str, coverage: list[dict[str, Any]]) -> tuple[Any, dict[str, Any]] | None:
        """The open scheme drawing of the unit: «<mark> Э4» (схема соединений) first, else «<mark> Э3», with УГО of
        the server's attribute (scheme_read); several of one code — a note, none used."""
        for code in ("Э4", "Э3"):
            found = [kd for kd in self._iter_docs() if kd.DocumentType == ksDocumentDrawing
                     and _key(_stamp_designation(kd)) == _key(mark) + code]
            if len(found) > 1:
                coverage.append({"severity": "info", "code": "ERI_COUNTERPART_AMBIGUOUS",
                                 "message": f"{len(found)} open documents are the {code} of {mark}: leave one open"})
                return None
            sc = self.scheme_read(found[0]) if found else None
            if sc:
                return found[0], sc
        return None

    @staticmethod
    def _sub_connectors(objs: list[Any]) -> dict[int, list[tuple[str, list[float]]]]:
        """The connectors (designator of a connector letter code) right in each top subassembly, boxes in the
        assembly's axes (s270: a nested part's box is in its subassembly's); subassemblies with none left out."""
        out: dict[int, list[tuple[str, list[float]]]] = {}
        for k, o in enumerate(objs):
            p7 = cast(o, "IPart7")
            if p7.Detail:
                continue
            m: list[float] | None = None
            for i in range(int(p7.Parts.Count)):
                q = cast(p7.Parts.Item(i), "IPart7")
                ref = clean(q.Marking).strip()
                try:
                    code = split_refdes(ref.rstrip("*"))[0] if ref else ""
                except ValueError:
                    code = ""
                if code not in CONNECTOR_CODES:
                    continue
                ok, *gb = q.GetGabarit(True, True)
                if not ok:
                    continue
                m = m or list(cast(p7.Placement, "IPlacement3D").GetMatrix3D())
                out.setdefault(k, []).append((ref, box_in([float(v) for v in gb], m)))
        return out

    def electrical_review(self, doc: str) -> dict[str, Any]:
        d, _ = self._resolve(doc)
        kd = cast(d, "IKompasDocument")
        if kd.DocumentType != ksDocumentAssembly:
            raise KompasMcpError(Code.VALIDATION, "the electrical cross-check works on a board unit or a device "
                                 "assembly (.a3d)")
        top = cast(d, "IKompasDocument3D").TopPart
        objs = [cast(top.Parts.Item(i), "IPart7") for i in range(int(top.Parts.Count))]
        parts, group, units = self._expand_board_units(objs)
        fp = self._footprint(cast(self.app(), "IPropertyMng"), kd, create=False)
        asm: list[dict[str, Any]] = []
        sources: list[str] = []
        own_board = False                         # a board part right in this assembly: a board unit, no harness
        conns: list[tuple[str, list[float]]] = []
        for p7, g in zip(parts, group, strict=True):
            ref = clean(p7.Marking)
            if not ref and BOARD_DIR.search(os.path.basename(os.path.dirname(clean(p7.FileName)))):
                src = self._ecad_source(p7)       # a board part (nested or the unit's own) with its source IDF
                if src:
                    sources.append(src)
                    own_board = own_board or g is None
                    continue
            footprint = None
            if g is None and fp is not None:      # FOOTPRINT is a property of the unit's own document
                footprint = bool(cast(p7, "IPropertyKeeper").GetPropertyValue(fp, None, True, True)[1])
            asm.append({"ref": ref, "name": clean(p7.Name), "footprint": footprint})
            if g is not None and ref:
                try:
                    code = split_refdes(ref.rstrip("*"))[0]
                except ValueError:
                    code = ""
                if code in CONNECTOR_CODES:
                    ok, *gb = p7.GetGabarit(True, True)
                    if ok:
                        conns.append((ref, box_in([float(v) for v in gb], units[g]["matrix"])))
        idf: set[str] | None = None
        for s in sources:
            try:
                idf = (idf or set()) | {p.refdes.upper() for p in parse_board(s).placements if p.refdes}
            except (OSError, ValueError):
                pass
        coverage: list[dict[str, Any]] = []
        if asm and not any(c["ref"] for c in asm) and not any(c.get("footprint") for c in asm):
            coverage.append({"severity": "info", "code": "ERI_NO_DESIGNATORS", "message": "no component has a "
                             "designator or a FOOTPRINT (an assembly not from an ECAD file): the designators are not "
                             "checked"})         # pass 67 F67-A4: was «0 findings» with them in `checked`
        mark = clean(cast(top, "IPart7").Marking).strip()
        pe3_rows = spec_rows = None
        found: dict[str, str] = {}
        if not mark:
            coverage.append({"severity": "info", "code": "ERI_NO_UNIT_DESIGNATION", "message": "the assembly has no "
                             "designation: its ПЭ3 and specification cannot be found to compare with"})
        else:
            pe3_doc, spc_doc, notes = self._counterparts(mark)
            for n in notes:
                coverage.append({"severity": "info", "code": "ERI_COUNTERPART_AMBIGUOUS", "message": n})
            if pe3_doc is None:
                coverage.append({"severity": "info", "code": "ERI_PE3_NOT_OPEN", "message": f"open the ПЭ3 "
                                 f"({mark} ПЭ3 in its title block) to compare the designators with it"})
            else:
                pe3_rows = pe3_read(self._pe3_tables(pe3_doc))
                found["pe3"] = clean(pe3_doc.Name)
            if spc_doc is None:
                coverage.append({"severity": "info", "code": "ERI_SPEC_NOT_OPEN", "message": f"open the "
                                 f"specification of {mark} to compare its rows with the components"})
            else:
                from .com_spec import ERI_SECTION, designators_only
                rows = self.spec_read(self._public(spc_doc)["doc"])["rows"]
                spec_rows = [r for r in rows if r.get("section") == ERI_SECTION
                             and designators_only(str(r.get("note", "")))]
                found["specification"] = clean(spc_doc.Name)
        harness_fs: list[dict[str, Any]] = []
        scheme = self._scheme_of(mark, coverage) if mark and not own_board else None   # perf d236522 P3
        if scheme is not None:                # plan 10-И П8: the harness wires against the scheme's nets
            scheme_doc, sc = scheme
            scan = self._scan(top, wires=True)        # one walk, only when a scheme is there to compare with
            wires = self._wires_of(scan)
            if wires:
                from ..review import harness_vs_scheme
                nets = [n for v in sc["views"] for n in v["nets"]]
                pins = {f"{e['ref']}:{k}" for v in sc["views"] for e in v["elements"] for k in e["pins"]}
                harness_fs = harness_vs_scheme(wires, nets, {r["address"] for r in scan["rows"]}, pins)
                found["scheme"] = clean(scheme_doc.Name) or _stamp_designation(scheme_doc)
        no_mate = None
        if units:
            unit_tops = {u["top"] for u in units}

            def gab(o: Any) -> list[float]:
                return [float(v) for v in list(o.GetGabarit(True, True))[1:]]
            others = [(clean(o.Name), gab(o)) for k, o in enumerate(objs) if k not in unit_tops]
            ubox = [gab(objs[k]) for k in sorted(unit_tops)]
            from ..review import connectors_without_mate
            no_mate = connectors_without_mate(conns, others, ubox)
        elif len(sub_conns := self._sub_connectors(objs)) >= 2:   # pass 67 F-C2: devices and harnesses (МПС)
            from ..review import connectors_unmated
            no_mate = connectors_unmated(sub_conns)
            found["connectors"] = f"{sum(len(v) for v in sub_conns.values())} in {len(sub_conns)} subassemblies"
        else:
            coverage.append({"severity": "info", "code": "CONNECTORS_NOT_CHECKED", "message": "mating parts of the "
                             "connectors are checked in an assembly with a board unit as its subassembly (none here)"})
        from ..review import electrical_findings
        fs = electrical_findings(asm, pe3_rows, spec_rows, idf, no_mate) + harness_fs + coverage
        order = {"error": 0, "warning": 1, "info": 2}
        fs.sort(key=lambda f: order[f["severity"]])
        res: dict[str, Any] = {"findings": fs, "components": len(asm), "checked_with": found}
        if idf is not None:
            res["checked_with"]["idf"] = len(sources)
        if units:
            res["board_units"] = [u["name"] for u in units]
        if conns:
            res["connectors"] = len(conns)
        return res
