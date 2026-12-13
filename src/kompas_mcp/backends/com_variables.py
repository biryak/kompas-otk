"""Variables of a model, a drawing or a fragment: listing, setting with a rollback, tolerances, the table of
variables, formulas and their unknown names."""

from __future__ import annotations

import re
from typing import Any

import pythoncom

from ..errors import Code, KompasMcpError
from .com_base import (
    as_list,
    cast,
    clean,
    flag,
    kompas_major,
    try_cast,
)
from .com_feature import (
    tolerance_shown,
)


class VariableOps:
    """Mixin for ComBackend: variables_list, variables_set, variables_table."""

    # ---------------------------------------------------------------- variables & feature edit
    def variables_list(self, doc: str, obj: str | None = None, constraints: bool = False) -> dict[str, Any]:
        d, ref = self._resolve(doc)
        d3, part = self._top_part(d)
        target = self._find_obj(d3, obj) if obj else part
        out = []
        for v in as_list(cast(target, "IFeature7").Variables(False, False)):
            v = cast(v, "IVariable7")
            row = {"name": clean(v.Name), "value": v.Value, "expression": clean(v.Expression),
                   "note": clean(v.Note), "external": bool(v.External), "can_have_tolerance": bool(v.HasTolerance)}
            if obj:   # plan 09 П.15 / gap Г6 (s55): v68 names nothing; KOMPAS's own label says which parameter
                try:
                    label = clean(v.ParameterNote).strip()
                except (pythoncom.com_error, AttributeError):
                    label = ""
                if label:
                    row["parameter"] = label
            if v.HasTolerance and (v.ToleranceOn or v.DeviationOn):
                row["tolerance"] = {"field": clean(v.Tolerance) or None, "upper_mm": v.HighDeviation,
                                    "lower_mm": v.LowDeviation,
                                    "show": tolerance_shown(bool(v.ToleranceOn), bool(v.DeviationOn))}
            out.append(row)
        res = {"backend": "com", "doc": doc, "obj": obj, "variables": out}
        if obj and any(r.get("parameter", "").endswith(" 2") for r in out):
            res["note"] = ("«… 1» is the first side, «… 2» the second: direction=reverse moves the depth to side 2; "
                           "a variable name cannot be changed, its note can")
        if obj:
            res["definition"] = self._definition(d3, ref, target, constraints=constraints)
            rel = self._relations(d3, ref, target)
            if rel:
                res["relations"] = rel
        return res

    def _relations(self, d3: Any, ref: Any, o: Any) -> dict[str, Any]:
        """«Отношения» of the tree (protocol 52, lesson 1 steps 25, 38: «у операции нет производных» — only a refused
        delete told it; s176b): IModelObject1.Parents / Childrens(1) — what the object is built on and what is built
        on it, by name and handle."""
        m1 = try_cast(o, "IModelObject1")
        if m1 is None:
            return {}
        out: dict[str, Any] = {}
        for key, getter in (("parents", "Parents"), ("children", "Childrens")):
            try:
                rows = [{"name": clean(cast(x, "IModelObject").Name), "obj": self._handle_of(d3, ref, x)}
                        for x in as_list(getattr(m1, getter)(1))]
            except (pythoncom.com_error, AttributeError, TypeError):
                continue
            out[key] = rows
        return out

    @staticmethod
    def _set_tolerance(v: Any, tol: Any) -> dict[str, Any]:
        """tol: 'H7' (deviations from KOMPAS tolerance.db for the variable's value) | {upper, lower} mm | None.
        Spike s11: KOMPAS keeps Tolerance as text only and never derives deviations -> both are written."""
        if not v.HasTolerance:
            raise KompasMcpError(Code.VALIDATION, f"variable {clean(v.Name)!r} cannot carry a tolerance",
                                 hint="tolerances live on feature variables (e.g. a hole's diameter): "
                                      "variables_list(obj=…) shows can_have_tolerance; a part variable can drive "
                                      "it through expr")
        if tol in (None, "", {}):
            v.ToleranceOn, v.DeviationOn = False, False
            v.Tolerance = ""
            return {"tolerance": None}
        if isinstance(tol, dict) and ("upper" in tol) != ("lower" in tol):
            raise KompasMcpError(Code.VALIDATION, "tolerance: upper and lower go together (or neither: the field's "
                                 "own deviations from KOMPAS's table)", changed="no")
        if isinstance(tol, str) or (isinstance(tol, dict) and "upper" not in tol and tol.get("field")):
            # protocol 56 (A06, A24): {field, show} without upper / lower was KeyError 'upper' → VERIFY_FAILED
            from .. import tolerances
            r = tolerances.resolve(tol if isinstance(tol, str) else str(tol["field"]), v.Value,
                                   tolerances.find_db(kompas_major()))
            field, up, lo = r["field"], r["upper_mm"], r["lower_mm"]
        elif isinstance(tol, dict) and "upper" in tol:
            field, up, lo = str(tol.get("field", "")), float(tol["upper"]), float(tol["lower"])
            if up < lo:
                raise KompasMcpError(Code.VALIDATION, "tolerance upper < lower")
        else:
            raise KompasMcpError(Code.VALIDATION, "tolerance: 'H7' | {upper, lower, field?, show?} | {field, show?}",
                                 changed="no")
        # lesson 17 step 3 (protocol 52): «класс не показан, отклонения показаны» — what the text shows. Protocol 56
        # (A05, A23): a field given as text switched a «deviations» text to «both» without a word — what the text
        # showed stays unless show is given; a variable without a tolerance shows the class and the deviations
        had = bool(v.ToleranceOn) or bool(v.DeviationOn)
        kept = tolerance_shown(bool(v.ToleranceOn), bool(v.DeviationOn)) if had else None
        if kept in ("field", "both") and not field:
            kept = "deviations"
        show = (tol.get("show") if isinstance(tol, dict) else None) or kept or ("both" if field else "deviations")
        if show not in ("field", "deviations", "both") or (show != "deviations" and not field):
            raise KompasMcpError(Code.VALIDATION, "tolerance.show: field | deviations | both (field / both need a "
                                 "field such as 'h12')", changed="no")
        v.Tolerance = field
        v.ToleranceOn = show in ("field", "both")
        v.DeviationOn = show in ("deviations", "both")
        v.HighDeviation, v.LowDeviation = up, lo
        back = (clean(v.Tolerance), v.HighDeviation, v.LowDeviation)
        devs_off = show == "field"           # the class alone: KOMPAS takes the deviations of the field itself
        if (not devs_off and (abs(back[1] - up) > 1e-9 or abs(back[2] - lo) > 1e-9)) or back[0] != field:
            raise KompasMcpError(Code.VERIFY_FAILED, "KOMPAS did not keep the tolerance",
                                 details={"wanted": [field, up, lo], "read_back": list(back)})
        return {"tolerance": {"field": field or None, "upper_mm": back[1] if devs_off else up,
                              "lower_mm": back[2] if devs_off else lo,
                              "show": tolerance_shown(bool(v.ToleranceOn), bool(v.DeviationOn))}}

    def _restore_vars(self, ctx: dict[str, Any], before_items: list[dict[str, Any]], created: list[str]) -> bool:
        """Write the `before` expressions (and tolerances) back; True when every one reads back as it was.
        Variables created by the call are left (KOMPAS has no delete for them) and named in the error."""
        ok = True
        for prev in reversed(before_items):  # a name given twice: the earliest `before` is the original
            target = self._find_obj(ctx["d3"], prev["obj"]) if prev.get("obj") else ctx["part"]
            vs = {clean(cast(v, "IVariable7").Name): cast(v, "IVariable7")
                  for v in as_list(cast(target, "IFeature7").Variables(False, False))}
            v = vs.get(prev["name"])
            if v is None:
                ok = False
                continue
            v.Expression = prev["expr"]
            if "tolerance" in prev:
                t = prev["tolerance"]
                self._set_tolerance(v, None if t is None else {"field": t["field"], "upper": t["upper"],
                                                               "lower": t["lower"],
                                                               **({"show": t["show"]} if t.get("show") else {})})
            back = clean(v.Expression) or repr(v.Value)
            if back != prev["expr"]:
                try:
                    ok = ok and abs(float(back) - float(prev["expr"])) < 1e-9
                except ValueError:
                    ok = False
        return ok

    def variables_set(self, doc: str, items: list[dict[str, Any]]) -> dict[str, Any]:
        """items: {name, value|expr, note?, obj?}. Without obj: part variables (created if missing).
        With obj: an existing internal variable of that feature (e.g. the depth of an extrusion) gets `expr`,
        which is how features are tied to part variables in KOMPAS. All or nothing: values are not in Undo, so on
        any refusal or breakage the old expressions are written back here (plan 09 П.1, П.6)."""
        for i, it in enumerate(items):
            # protocol 49 (lesson 33): «rename» went ok and the name stayed — a key the call does not know is refused
            extra_keys = sorted(set(it) - self.VARIABLE_ITEM_KEYS)
            if extra_keys:
                raise KompasMcpError(Code.VALIDATION, f"items[{i}]: unknown key(s) {extra_keys} (a variable cannot be "
                                     "renamed here)", hint="keys: name, value | expr, note, obj, tolerance, external; "
                                     "to rename make a new variable and point the dependants at it", changed="no")
        d2, _ref = self._resolve(doc)
        if cast(d2, "IKompasDocument").ReadOnly:
            # protocol 51 (lesson 32): on a read-only sample the geometry changed in memory and the call said ok
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only",
                                 hint="ask the user to confirm editing, then doc_open with read_only=false",
                                 changed="no")
        if cast(d2, "IKompasDocument").DocumentType in (1, 2):         # a drawing or a fragment (lessons 11, 12)
            return self._variables_2d(doc, d2, items)
        tol_out: list[dict[str, Any]] = []
        before_items: list[dict[str, Any]] = []
        created_new: list[str] = []

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            part = ctx["part"]
            # sketches tied to part variables, with their values before (perf 83c4d86 P2)
            tied = self._tied_sketches(part) if any(not it.get("obj") for it in items) else []
            invalid_before = self._health(part, ctx=ctx)
            changed: list[str] = []
            try:
                self._vars_write(ctx, items, changed, before_items, created_new, tol_out)
            except KompasMcpError as err:
                # an item KOMPAS refused must not leave the earlier ones written: write them back, then re-raise
                restored = self._restore_vars(ctx, before_items, created_new)
                part.RebuildModel(True)
                self._undo_barrier(part)
                raise KompasMcpError(err.code, err.message, err.hint,
                                     {**(err.details or {}), "restored": before_items, "restored_ok": restored,
                                      **({"created_and_kept": created_new} if created_new else {})},
                                     changed="yes" if created_new or not restored else "no") from None
            part.RebuildModel(True)
            resolved = self._resolve_sketches(part, tied)
            broken = self._damage(invalid_before, self._health(part, like=invalid_before))
            if broken:
                self._vars_broken(ctx, broken, tied, invalid_before, before_items, created_new)
            # Neither feature-variable values nor tolerances are recorded in Undo (spike s11d: the next Ctrl+Z
            # removed the user's PREVIOUS feature). The net-zero barrier makes Ctrl+Z consume this call instead.
            self._undo_barrier(part)
            # protocols 44, 60 (lesson 8, A24 [5]): the expression it already had answered changed: [H]
            asked = {(x["name"], x.get("obj")): x for x in items
                     if x.get("expr") is not None and set(x) <= {"name", "expr", "obj"}}   # no note, no tolerance
            same = [b["name"] for b in before_items
                    if (x := asked.get((b["name"], b.get("obj")))) is not None and "".join(str(b.get("expr") or "")
                                                                                       .split()) ==
                    "".join(str(x["expr"]).split())]
            extra: dict[str, Any] = {"changed": [c for c in changed if c not in same], "before": before_items}
            if same:
                extra["unchanged"] = same
            if resolved:
                extra["sketches_resolved"] = resolved
            if tol_out:
                extra["tolerances"] = tol_out
            # s201b (lesson 8 step 11): a number over «<base>|H» of a dependent embodiment broke the link without a
            # word, and the link cannot be put back through the API
            now = {x["name"]: x.get("expr") or "" for x in items}
            cut = [b["name"] for b in before_items if "|" in str(b.get("expr", "")) and "|" not in str(
                now.get(b["name"]) or "")]
            if cut:
                extra["warnings"] = [f"{', '.join(cut)}: the link to the base embodiment's variable is broken — the "
                                     "value is this embodiment's own now; the link is not put back by an expression: "
                                     "embodiment delete + create gives a new linked copy"]
            sm = [it["name"] for it in items if not it.get("obj") and str(it.get("name", "")).startswith("SM_")]
            if sm:    # lesson 30 re-pass: «SM_Radius = 3» was ok and the body kept its radius
                extra["warning"] = (f"{', '.join(sm)}: the sheet-metal template variables are not linked to the sheet "
                                    "body: its radius, thickness and K stay as they were — change them with "
                                    "feature_edit on the body or make a new one (part_sheet_metal)")
            return {"extra": extra}
        res = self._stage(doc, "variables_set", body, None)
        res["receipt"]["undo_supported"] = False
        res["receipt"]["undo_note"] = ("KOMPAS does not record variable values/tolerances in Undo: Ctrl+Z will not "
                                       "revert them (earlier work is protected). To revert, call variables_set "
                                       "with the items in 'before'.")
        return res

    VARIABLE_ITEM_KEYS = {"name", "value", "expr", "note", "obj", "tolerance", "external"}

    def variables_table(self, doc: str, table: dict[str, Any]) -> dict[str, Any]:
        """R3 blocker 6 (lessons 19 P-3, 20 Н8, 22/7 Ф12, 32/13, 33; pass 33 vtable probe, s185): «Таблица
        переменных» of a part / assembly (IPart7.VariableTable) or a fragment / drawing (IKompasDocument2D1.
        VariableTable): columns = existing variables (a part's must be EXTERNAL — ApplyVars takes only those, s185),
        rows of values, optional comments; apply = the row whose values the variables take now. The table is the
        document's; it is replaced (Clear) by what is given. Read back: the cells and the variables after apply."""
        cols = table.get("columns") if isinstance(table, dict) else None
        rows = table.get("rows") if isinstance(table, dict) else None
        extra = sorted(set(table) - {"columns", "rows", "comments", "apply"}) if isinstance(table, dict) else []
        if (not isinstance(cols, list) or not cols or not isinstance(rows, list) or not rows or extra
                or any(not isinstance(r, list) or len(r) != len(cols)
                       or not all(isinstance(x, int | float) and not isinstance(x, bool) for x in r) for r in rows)):
            raise KompasMcpError(Code.VALIDATION, "table: {columns: [variable names], rows: [[a value per column], …],"
                                 " comments?: [a text per row], apply?: row index}" + (f"; unknown {extra}" if extra
                                                                                      else ""))
        comments = table.get("comments") or []
        apply = table.get("apply")
        if apply is not None and not (isinstance(apply, int) and 0 <= apply < len(rows)):
            raise KompasMcpError(Code.VALIDATION, f"table.apply: a row index 0…{len(rows) - 1}")
        d, _ = self._resolve(doc)
        if cast(d, "IKompasDocument").ReadOnly:
            raise KompasMcpError(Code.VALIDATION, "the document is open read-only", changed="no")
        two_d = cast(d, "IKompasDocument").DocumentType in (1, 2)
        if two_d:
            k1 = cast(d, "IKompasDocument2D1")
            owner, part = k1, None

            def var(n: str) -> Any:
                return k1.Variable(False, n)
        else:
            d3, part = self._top_part(d)
            owner = part

            def var(n: str) -> Any:
                return cast(part, "IFeature7").Variable(False, True, n)
        missing = [c for c in cols if var(str(c)) is None]
        if missing:
            raise KompasMcpError(Code.NOT_FOUND, f"table.columns: no variable {missing}", changed="no")
        if not two_d:
            internal = [c for c in cols if not bool(cast(var(str(c)), "IVariable7").External)]
            if internal:
                raise KompasMcpError(Code.VALIDATION, f"table.columns {internal}: a part's table applies only "
                                     "external variables", hint="variables_set items [{name, external: true}] first",
                                     changed="no")
        vt = owner.VariableTable
        vt.Clear()
        for c in cols:
            vt.AddColumn(str(c))
        for r_i, row in enumerate(rows):
            vt.AddRow(r_i)
            for c_i, val in enumerate(row):
                vt.SetCell(r_i, c_i, str(val))
            if r_i < len(comments) and comments[r_i]:
                vt.SetComment(r_i, str(comments[r_i]))
        tied = self._tied_sketches(part) if apply is not None and part is not None else []
        if apply is not None:
            if not vt.ApplyVars(int(apply)):
                raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not apply row {apply} of the table",
                                     details=self._kerr())
            if two_d:
                k1.UpdateVariables()
                k1.RebuildDocument()
            else:
                part.RebuildModel(True)
                # live test: the variables took the row and the part kept its size — the sketches driven by them
                # are solved again, as variables_set does
                if tied:
                    self._resolve_sketches(part, tied)         # rebuilds itself when a sketch moved (perf c606c7d)
        cells = [[vt.Cell(r, c) for c in range(int(vt.ColumnsCount))] for r in range(int(vt.RowsCount))]
        res: dict[str, Any] = {"backend": "com", "doc": doc,
                               "table": {"columns": [vt.VarName(c) for c in range(int(vt.ColumnsCount))],
                                         "rows": cells}}
        if apply is not None:
            res["applied"] = {"row": apply, "variables": {str(c): round(float(cast(var(str(c)), "IVariable7").Value),
                                                                        6) for c in cols}}
            wrong = {str(c): (rows[apply][k], res["applied"]["variables"][str(c)]) for k, c in enumerate(cols)
                     if isinstance(rows[apply][k], int | float)
                     and abs(float(rows[apply][k]) - res["applied"]["variables"][str(c)]) > 1e-6}
            if wrong:
                raise KompasMcpError(Code.VERIFY_FAILED, "the variables did not take the row", changed="yes",
                                     details={"wanted_vs_read": wrong})
        if [[float(x) for x in r] for r in cells] != [[float(x) for x in r] for r in rows]:
            raise KompasMcpError(Code.VERIFY_FAILED, "the table did not read back as written", changed="yes",
                                 details={"read": cells})
        return res

    EXPR_FUNCTIONS = {"sin", "cos", "tan", "asin", "acos", "atan", "sqrt", "abs", "exp", "ln", "log", "pi", "sign",
                      "round", "floor", "ceil", "min", "max", "pow", "mod", "arctan", "arcsin", "arccos"}

    def _variables_2d(self, doc: str, d: Any, items: list[dict[str, Any]]) -> dict[str, Any]:
        """Variables of a FRAGMENT or a drawing (recipe 19 of tutorials/22, s157): IKompasDocument2D1.Variable(False,
        name) / AddVariable(name, value, note); Expression for formulas; External = the value comes from outside (an
        insertion of the fragment sets it). Then UpdateVariables + RebuildDocument: the driven geometry follows."""
        k1 = cast(d, "IKompasDocument2D1")
        if not items:
            raise KompasMcpError(Code.VALIDATION, "items is empty")
        self._guard_modal()
        out: list[dict[str, Any]] = []
        with self._undo_2d(d):
            for i, it in enumerate(items):
                name = str(it.get("name", "")).strip()
                if not name or it.get("obj") or it.get("tolerance") is not None:
                    raise KompasMcpError(Code.VALIDATION, f"items[{i}]: a drawing / fragment variable takes name, "
                                         "value | expr, note?, external? (obj and tolerance are for parts)")
                if it.get("expr") is not None:
                    # lesson 12 re-pass: «a + b» with an unknown name went ok and read 2.0 — the names are looked up
                    # BEFORE anything is made (a refused call leaves nothing behind)
                    known = {r["name"] for r in out} | {name}
                    unknown = sorted(n for n in set(re.findall(r"(?<![\w.])[A-Za-z_]\w*", str(it["expr"])))
                                     if n not in known and n.lower() not in self.EXPR_FUNCTIONS
                                     and k1.Variable(False, n) is None)
                    if unknown:
                        raise KompasMcpError(Code.VALIDATION, f"items[{i}].expr: unknown variable(s) {unknown}",
                                             hint="a name of this document's variables (a dimension's variable, a "
                                                  "user variable made earlier in the call)", changed="no")
                var = k1.Variable(False, name)
                created = var is None
                if created:
                    if it.get("value") is None and it.get("expr") is None:
                        raise KompasMcpError(Code.VALIDATION, f"items[{i}]: new variable {name!r} needs value or expr")
                    var = k1.AddVariable(name, float(it.get("value", 0.0)), str(it.get("note", "")))
                v7 = cast(var, "IVariable7")
                if it.get("expr") is not None:
                    v7.Expression = str(it["expr"])
                elif it.get("value") is not None and not created:
                    # lesson 33 re-pass: «:g» cut 142.367656 to 142.368 — the whole value is written
                    v7.Expression = repr(float(it["value"]))
                if it.get("external") is not None:
                    v7.External = flag(it, "external")
                out.append({"name": name, "created": created, "_want_external": it.get("external")})
            k1.UpdateVariables()
            k1.RebuildDocument()
        for row in out:             # read back after the rebuild
            v7 = cast(k1.Variable(False, row["name"]), "IVariable7")
            row.update(value=round(float(v7.Value), 6), expression=clean(v7.Expression),
                       external=bool(v7.External))
        warnings = [f"{r['name']}: external was not taken (a dimension's own variable cannot be external — "
                    "link a user variable to it by a formula)" for r in out
                    if r.get("_want_external") is not None and bool(r["_want_external"]) != r["external"]]
        for r in out:
            r.pop("_want_external", None)
        res = {"backend": "com", "doc": doc, "variables": out,
               "note": "variables of a drawing / fragment: a driving dimension (drw_draw dim_* variable=) follows"}
        if warnings:
            res["warnings"] = warnings
        return res

    def _unknown_names(self, ctx: dict[str, Any], expr: str, own: set[str]) -> list[str]:
        """Names in a formula that no variable of the part or of a feature has (read once per call)."""
        if "|" in expr:
            return []
        names = {n for n in re.findall(r"(?<![\w.])[A-Za-z_]\w*", expr) if n not in own
                 and n.lower() not in self.EXPR_FUNCTIONS}
        if not names:
            return []
        known = ctx.get("_var_names")
        if known is None:
            part = ctx["part"]
            known = set()
            for f in [part, *(ctx.get("feats") or self._features(part))]:
                f7 = try_cast(f, "IFeature7")
                if f7 is not None:
                    known |= {clean(cast(v, "IVariable7").Name) for v in as_list(f7.Variables(False, False))}
            ctx["_var_names"] = known
        return sorted(names - known)

    def _vars_write(self, ctx: dict[str, Any], items: list[dict[str, Any]], changed: list[str],
                    before_items: list[dict[str, Any]], created_new: list[str],
                    tol_out: list[dict[str, Any]]) -> None:
        """Write the items one by one, noting each old expression in `before_items` first."""
        part, d3 = ctx["part"], ctx["d3"]
        for it in items:
            target = self._find_obj(d3, it["obj"]) if it.get("obj") else part
            existing = {cast(v, "IVariable7").Name: cast(v, "IVariable7")
                        for v in as_list(cast(target, "IFeature7").Variables(False, False))}
            v = existing.get(it["name"])
            expr = it.get("expr")
            if expr is not None:     # before anything is made: a refused call leaves nothing behind
                # lesson 3 re-pass: «vNOPE99» went ok and the value stayed — a name no feature or part knows is
                # refused (names of other embodiments, «designation|name», are not checked)
                unknown = self._unknown_names(ctx, str(expr), {it["name"], *created_new, *(x["name"] for x in items)})
                if unknown:
                    raise KompasMcpError(Code.VALIDATION, f"expr {expr!r} of {it['name']!r}: unknown variable(s) "
                                         f"{unknown}", hint="a variable of the part or of any feature "
                                         "(variables_list, with obj for a feature's own)", changed="no")
            if v is not None:
                prev = {"name": it["name"], "expr": clean(v.Expression) or repr(v.Value)}
                if it.get("obj"):
                    prev["obj"] = it["obj"]
                if v.HasTolerance:
                    prev["tolerance"] = ({"field": clean(v.Tolerance), "upper": v.HighDeviation,
                                          "lower": v.LowDeviation,       # protocol 56 (A24): show came back changed
                                          "show": tolerance_shown(bool(v.ToleranceOn), bool(v.DeviationOn))}
                                         if (v.ToleranceOn or v.DeviationOn) else None)
                before_items.append(prev)
            if v is None:
                if it.get("obj"):
                    raise KompasMcpError(Code.NOT_FOUND, f"feature has no variable {it['name']!r}",
                                         hint="call variables_list with obj to see its variables")
                if not part.IsVariableNameValid(it["name"]):
                    raise KompasMcpError(Code.VALIDATION, f"invalid variable name {it['name']!r}")
                v = cast(part.AddVariable(it["name"], float(it.get("value", 0.0)), it.get("note", "")),
                         "IVariable7")
                created_new.append(it["name"])
            if expr is not None:
                v.Expression = str(expr)
                back = clean(v.Expression)
                if back.replace(" ", "") != str(expr).replace(" ", ""):
                    # plan 09 П.6 / gap А8: a reference to another embodiment's variable («АБВГ.152.04|H») was
                    # dropped silently — the answer said changed=[H] while the expression stayed 4.0
                    raise KompasMcpError(
                        Code.KOMPAS_ERROR, f"KOMPAS did not take the expression {expr!r} for {it['name']!r} "
                        f"(it reads {back or repr(v.Value)!r})",
                        hint=("a reference to a variable of another embodiment (designation|name) is not taken "
                              "through the API: give a number or a part variable" if "|" in str(expr) else
                              "check the names in the expression with variables_list"),
                        details={"name": it["name"], "expr": expr, "read_back": back})
            elif "value" in it:
                v.Expression = repr(float(it["value"]))
            if "note" in it:
                v.Note = it["note"]
            if it.get("external") is not None:
                # s185: the key was taken and nothing done for a part (a silent drop); a part's table of variables
                # (variables_set table) applies only its EXTERNAL variables
                v.External = flag(it, "external")
                if bool(v.External) != flag(it, "external"):
                    raise KompasMcpError(Code.KOMPAS_ERROR, f"KOMPAS did not take external={it['external']} for "
                                         f"{it['name']!r}", hint="a feature's own variable cannot be external: "
                                         "make a part variable and tie the feature's to it (expr)")
            if "tolerance" in it:
                tol_out.append({"name": it["name"], **self._set_tolerance(v, it["tolerance"])})
            changed.append(it["name"])

    def _vars_broken(self, ctx: dict[str, Any], broken: list[str], tied: list[Any], invalid_before: dict[str, Any],
                     before_items: list[dict[str, Any]], created_new: list[str]) -> None:
        """Plan 09 П.1 / gaps А1, А5: values are not in Undo, so the stage rollback cannot restore them — write the
        old expressions back, check, and only then say the model was restored. Always raises."""
        part = ctx["part"]
        tied_now = self._tied_sketches(part) if tied else []   # the broken values: re-solve off these
        restored = self._restore_vars(ctx, before_items, created_new)
        part.RebuildModel(True)
        if tied_now:
            self._resolve_sketches(part, tied_now)
        still = self._damage(invalid_before, self._health(part, like=invalid_before))
        self._undo_barrier(part)   # Ctrl+Z / the stage Undo consumes the barrier, never the user's work
        if still or not restored:
            raise KompasMcpError(Code.ROLLBACK_INCOMPLETE,
                                 f"the change breaks {broken}; writing the old values back did not repair "
                                 f"{still or 'the variables'}",
                                 hint="ask the user to check the model; a backup copy exists",
                                 details={"broken": broken, "still_invalid": still, "before": before_items})
        raise KompasMcpError(Code.VERIFY_FAILED, f"the change breaks {broken}",
                             hint="the old values were written back and the model is valid again; try other values"
                                  + (f" (variables {created_new} were created by this call and stay)"
                                     if created_new else ""),
                             details={"broken": broken, "restored": before_items})
