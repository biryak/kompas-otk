"""Performance rules taken from the recurring findings of the per-commit perf audits (docs/perf/commits, 92
reports to 32d0977), checked mechanically so the same mistake is not made again in new code. Each rule names the
audits it comes from; a rule that has to bend gets a visible marker in the code, not a silent exception here.

R1  `resolve_topo` in the backends always gets `rev=` — the revision the operation already read (b904a7c, 6cb21a9,
    32d0977: one walk over the whole model tree per topo: handle).
R2  the tool surface stays within a byte budget, in total and per tool (≈14 reports: a69d15c +3,7 KB, eacd3f2,
    32d0977 …); raising a budget is a decision recorded in the commit, not a side effect.
R3  a field description does not repeat its own enum as a bare list «a | b | c» (9f2f9ae, bab12a3).
R4  no blocking call (time.sleep, subprocess.*) directly inside an `async def` of the server (b88bd8a, 62bfcab,
    48fb3ec): run it with asyncio.to_thread or as a job.
R5  no time.sleep in the tests (7846419) unless the line says why: `# perf-ok: …`.
R6  every review reads exactly REVIEW_NEEDS: adding a section costs time on EVERY review (5efe55e, 0072933,
    dff19b7, 1d49309) — change the list here only with a perf note.
R7  every _fresh_mass says touch=, read paths never True. R8  IFeature7.Excluded only after PartsEx said there are
    excluded components. R9  a sleep in the server says what it waits for. (Proposed by the audit of 74baac3.)
R10 a live test changes a file on disk only with `# kompas-closed: …`: KOMPAS watches its open files and asks
    «Перечитать измененные файлы?» in a modal box that blocked a whole run (audit of 4aae7af).
R11 a stage that changes no geometry passes light=True: no МЦХ refresh, no RebuildDocument (audit of c0ac8ae).
R12 no attribute `self.<x> = …` of ComBackend's classes has the name of a method of their MRO: the flag
    _model_changed overwrote the static method of the same name and 25 live tests failed (audit of fd6806c).
R13 a backend function that makes a document active (`<doc>.Active = True`) puts the user's document back: it uses
    `_activated(d)` / `_reactivate(prev, d)` (forgotten three times: 7778c49, 16a1441, 94713ab). The functions of
    the allow-list below activate by design or are still to be reviewed; a new one is not added to it lightly.
"""

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "kompas_mcp"
SNAPSHOT = ROOT / "tests" / "snapshots" / "tools.json"
SHORT_SNAPSHOT = SNAPSHOT.with_name("tools_short.json")     # KOMPAS_MCP_DESCRIPTIONS=short (tool_help.py, Б2)

# R2: what tools/list costs in every request to the model (name + description + input schema, compact JSON).
# 22.11.2026: 83 440 B before the cut of TOKENS.md item 1 (schema_slim: titles and null wrappers), 70 411 B after,
# the largest drw_add_dimension 4 513 B. The budget follows the cut down, so the saving does not creep back.
# 24.11.2026: 72 811 B after part_sheet_metal (lesson 7); raised to 75 000 B by the user's decision for the
# lesson 8 sheet operations (bend disposal, straighten / rebend, undercut).
# 26.11.2026 (perf 14fe0e6 P3): 71 244 B after the receipt / `doc` cut; 72 000 keeps it, 75 000 stays the ceiling.
# 26.11.2026: 71 990 B after drw_draw; raised back to 75 000 B by the user's decision («Поднять до 75 000») for
# the rest of П4 (2D geometry, part and assembly leftovers). The descriptions are still to be shortened (TOKENS.md 3).
# 27.11.2026 (backlog-next Б2, owner's decision Р2): the long parameter descriptions are the ones written after
# real agent errors in the lessons and are cut only with agent runs; free space was 1 302 B (< 3 000), so the
# budget is raised to 80 000 B as Р2 says; more than 80 000 B needs the owner.
# 30.11.2026: raised to 84 000 B by the owner (backlog-next decision 6: room for the capabilities of
# r3-blockers.md); more than 84 000 B needs the owner again.
# 02.12.2026: raised to 90 000 B by the owner (decision Р11: room for the server causes of r3-recount-p9.md — layers
# of a view, positions as specification objects, roughness / weld signs, marking, embodiments on a drawing); more
# than 90 000 B needs the owner again.
# 03.12.2026: raised to 100 000 B by the owner (decision Р13, plan 10-И: schemes and harnesses are wanted, «поднимай
# лимит описаний — краткое описание и справка для полного»). The new room is for the full tier: what an electrical
# capability adds goes after the ‖ marker (kompas_status(help=…)), and the short listing keeps the old 90 000 B
# (SHORT_TOOLS_BUDGET_B). More than 100 000 B full or 90 000 B short needs the owner again.
TOOLS_BUDGET_B = 100_000
SHORT_TOOLS_BUDGET_B = 90_000
PER_TOOL_BUDGET_B = 5_000
# plan 10-И §10 (Р20): the electric (instrument-making) tool set is opt-in and has its own budget, so it never eats the
# mechanics one. Raised only by the owner's decision.
ELECTRIC_TOOLS_BUDGET_B = 40_000


def _calls(tree: ast.AST, name: str) -> list[ast.Call]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and (
        (isinstance(n.func, ast.Attribute) and n.func.attr == name) or
        (isinstance(n.func, ast.Name) and n.func.id == name))]


def test_r1_resolve_topo_always_gets_the_revision():
    bad = []
    for f in sorted((SRC / "backends").glob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for c in _calls(tree, "resolve_topo"):
            if not any(k.arg == "rev" for k in c.keywords):
                bad.append(f"{f.name}:{c.lineno}")
    assert not bad, ("resolve_topo without rev= walks the whole model tree once per handle; pass the revision the "
                     f"operation already has (ctx['before']['rev'] in a stage): {bad}")


def _tool_sizes(snapshot: Path = SNAPSHOT) -> dict[str, int]:
    d = json.loads(snapshot.read_text(encoding="utf-8"))
    return {t["name"]: len(json.dumps({"name": t["name"], "description": t.get("description"),
                                       "inputSchema": t.get("input_schema")}, ensure_ascii=False,
                                      separators=(",", ":")).encode()) for t in d["tools"]}


def test_r2_tool_surface_within_its_byte_budget():
    sizes = _tool_sizes()
    total = sum(sizes.values())
    big = {k: v for k, v in sizes.items() if v > PER_TOOL_BUDGET_B}
    assert total <= TOOLS_BUDGET_B, (f"tools/list is {total} B > {TOOLS_BUDGET_B} B: shorten a description (say a "
                                     "thing once, in the field it belongs to) or raise the budget on purpose")
    assert not big, f"tools over {PER_TOOL_BUDGET_B} B: {big}"


def test_r2_short_listing_is_measured():
    """The short tier (Б2): measured by the same measure, never larger than the full listing, per tool too (a cut
    smaller than the « More: kompas_status(help=…)» note it adds costs bytes). The budget above stays on the full
    listing, the default, until the agent runs of Б2 make the short one the default. Sizes: scripts/tools_size.py.
    2026-12-01 (Б2 step 2, 28 markers in 15 tools): full 80 837 B, short 77 737 B."""
    full, short = _tool_sizes(), _tool_sizes(SHORT_SNAPSHOT)
    assert set(short) == set(full), "the two snapshots list different tools: update both"
    total, total_short = sum(full.values()), sum(short.values())
    assert total_short <= total, f"the short listing ({total_short} B) is larger than the full one ({total} B)"
    assert total_short <= SHORT_TOOLS_BUDGET_B, (f"the short listing is {total_short} B > {SHORT_TOOLS_BUDGET_B} B: "
                                                 "move the new text after the ‖ marker (it stays in the help)")
    bigger = {n: (full[n], short[n]) for n in full if short[n] > full[n]}
    assert not bigger, f"larger in the short listing (full, short B): {bigger} — move the marker or drop it"


def test_r3_no_field_repeats_its_enum_as_a_list():
    d = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    bad = []

    def walk(s, path):
        if isinstance(s, dict):
            enum = [v for v in (s.get("enum") or []) if isinstance(v, str)]
            desc = s.get("description")
            if len(enum) >= 3 and isinstance(desc, str):
                alt = "|".join(re.escape(v) for v in sorted(enum, key=len, reverse=True))
                # a bare list «a | b | c»; «face/edge/vertex: …» explains a group of values and is fine
                if re.search(rf"\b(?:{alt})\s*[|,]\s*(?:{alt})\s*[|,]\s*(?:{alt})\b(?!\s*[:=])", desc):
                    bad.append(path)
            for k, v in s.items():
                walk(v, f"{path}/{k}")
        elif isinstance(s, list):
            for i, v in enumerate(s):
                walk(v, f"{path}[{i}]")
    for t in d["tools"]:
        walk(t.get("input_schema"), t["name"])
    assert not bad, f"the schema already lists the values; the description repeats them: {bad}"


BLOCKING = {("time", "sleep"), ("subprocess", "run"), ("subprocess", "check_output"), ("subprocess", "call"),
            ("subprocess", "check_call")}


def test_r4_no_blocking_call_inside_async_code():
    bad = []
    for f in sorted(SRC.rglob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for fn in (n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)):
            stack = list(ast.iter_child_nodes(fn))
            while stack:
                n = stack.pop()
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    continue                    # a nested function is what to_thread runs: not on the loop
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and \
                        isinstance(n.func.value, ast.Name) and (n.func.value.id, n.func.attr) in BLOCKING:
                    bad.append(f"{f.relative_to(SRC)}:{n.lineno} {n.func.value.id}.{n.func.attr}")
                stack.extend(ast.iter_child_nodes(n))
    assert not bad, f"blocking calls on the event loop (use asyncio.sleep / to_thread / a job): {bad}"


def test_r5_no_sleep_in_tests_without_a_reason():
    bad = []
    for f in sorted((ROOT / "tests").rglob("*.py")):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\btime\.sleep\(", line) and "perf-ok:" not in line:
                bad.append(f"{f.relative_to(ROOT)}:{i}")
    assert not bad, f"wait for a condition instead of sleeping (or mark the line '# perf-ok: why'): {bad}"


def test_r6_review_reads_exactly_these_sections():
    from kompas_mcp.review import REVIEW_NEEDS
    # 26.11.2026: + "embodiment" (plan 09 П.32 / Ж8: the review says WHICH embodiment it read) — one QueryInterface and
    # three property reads, nothing is calculated
    assert REVIEW_NEEDS == ["tree", "errors", "naming", "properties", "variables", "mass", "sketches", "bbox",
                            "holes", "embodiment"], "every review reads these sections: a new one costs time"


def test_r7_every_mass_read_says_whether_it_touches_the_model():
    """R7 (d700e05, 80242f2, 99fc408): _fresh_mass(touch=True) rebuilds the МЦХ; a read-only path must not. Every
    call says touch= on purpose; the read modules use only False / "auto"."""
    bad = []
    readers = {"com_part_read.py", "com_review.py", "com_export.py"}
    for f in sorted((SRC / "backends").glob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for c in _calls(tree, "_fresh_mass"):
            kw = {k.arg: k.value for k in c.keywords}
            if "touch" not in kw:
                bad.append(f"{f.name}:{c.lineno} no touch=")
            elif f.name in readers and isinstance(kw["touch"], ast.Constant) and kw["touch"].value is True:
                bad.append(f"{f.name}:{c.lineno} touch=True in a read path")
    assert not bad, bad


def _marked_lines(pattern: str, files, marker: str = "perf-ok:") -> list[str]:
    bad = []
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(pattern, line) and marker not in line:
                bad.append(f"{f.relative_to(ROOT)}:{i}")
    return bad


def test_r8_excluded_is_read_only_where_parts_ex_said_some_are():
    """R8 (5fd23b6, 1d49309 — came back twice): IFeature7.Excluded on every component cost +0,6–0,9 s live. In
    the assembly modules (com_asm*.py) it is read only in a function that asked PartsEx first, or the line says
    why."""
    bad = []
    for f in sorted((SRC / "backends").glob("com_asm*.py")):
        lines = f.read_text(encoding="utf-8").splitlines()
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for fn in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            body = "\n".join(lines[fn.lineno - 1:fn.end_lineno])
            if "PartsEx(" in body:
                continue
            for n in ast.walk(fn):
                if isinstance(n, ast.Attribute) and n.attr == "Excluded" and "perf-ok:" not in lines[n.lineno - 1]:
                    bad.append(f"{f.name}:{n.lineno} in {fn.name}")
    assert not bad, bad


def test_r9_no_sleep_in_the_server_without_a_reason():
    """R9: a sleep in the server is a poll; each one says what it waits for (`# perf-ok: …`)."""
    assert not _marked_lines(r"\btime\.sleep\(", sorted(SRC.rglob("*.py")))


WRITES = (r"os\.utime\(|os\.replace\(|\.write_text\(|\.write_bytes\(|shutil\.(?:copy(?:file|2|tree)?|move)\(|"
          r"open\([^)]*['\"][wax]b?\+?['\"]")


def test_r10_live_tests_change_files_only_while_kompas_has_them_closed():
    """R10: os.utime / write_* / shutil.copy in tests/integration say why KOMPAS does not have the file open (the
    golden results are never opened by KOMPAS and are left out: golden_out.results_dir(), outside the repository)."""
    files = sorted((ROOT / "tests" / "integration").glob("*.py"))
    bad = [b for b in _marked_lines(WRITES, files,
                                 "kompas-closed:")
           if not re.search(r"GOLDEN|\(out /|results_dir\(\)", _line(b))]
    assert not bad, f"close the document first and mark the line '# kompas-closed: why': {bad}"


def _line(ref: str) -> str:
    path, n = ref.rsplit(":", 1)
    return (ROOT / path).read_text(encoding="utf-8").splitlines()[int(n) - 1]


# R11: stages that change no geometry (a new one goes here, with light=True in its _stage call)
NO_GEOMETRY_STAGES = {"part_set_properties"}


def test_r11_stages_without_geometry_are_light():
    bad = []
    for f in sorted((SRC / "backends").glob("*.py")):
        for c in _calls(ast.parse(f.read_text(encoding="utf-8")), "_stage"):
            label = c.args[1].value if len(c.args) > 1 and isinstance(c.args[1], ast.Constant) else None
            light = any(k.arg == "light" and isinstance(k.value, ast.Constant) and k.value.value is True
                        for k in c.keywords)
            if label in NO_GEOMETRY_STAGES and not light:
                bad.append(f"{f.name}:{c.lineno} {label}")
    assert not bad, f"a change without geometry refreshes the МЦХ and rebuilds for nothing: {bad}"


def test_r12_no_attribute_shadows_a_method():
    import inspect

    from kompas_mcp.backends.com import ComBackend
    methods = {n for c in ComBackend.__mro__ for n, v in vars(c).items()
               if inspect.isfunction(v) or isinstance(v, staticmethod | classmethod | property)}
    bad = []
    for c in ComBackend.__mro__:
        if not c.__module__.startswith("kompas_mcp"):
            continue
        tree = ast.parse(inspect.getsource(c))
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign | ast.AnnAssign):
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    shadow = isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self"
                    if shadow and t.attr in methods:
                        bad.append(f"{c.__name__}: self.{t.attr} = … at line {n.lineno} hides the method")
    assert not bad, bad


def test_r13_spec_create_closes_documents_through_doc_close():
    """R13 (backlog-next A4, perf d41dc8b): the specification code closes a document with `_close_tracked` (doc_close:
    the topology stores of the document are dropped, «Перестроить чертеж?» is answered, a dialog left is said), never
    with a bare `.Close(…)` on the COM object."""
    bad = [f"com_spec.py:{n}" for n, line in enumerate((SRC / "backends" / "com_spec.py").read_text(
        encoding="utf-8").splitlines(), 1) if re.search(r"\.Close\(", line) and "close-ok" not in line]
    assert not bad, f"a bare Close in the specification code: {bad}"


def test_close_tracked_goes_through_doc_close():
    from kompas_mcp.backends.com_docs import DocOps
    from kompas_mcp.handles import DocRef

    class Fake(DocOps):
        gen = 7
        calls: list = []

        def _identity(self, d):
            return d

        def doc_close(self, doc, save=False, discard_changes=False):
            self.calls.append((doc, discard_changes))

    f = Fake()
    from kompas_mcp.backends import doc_key
    f._close_tracked("T:\a.spw")
    assert f.calls == [(str(DocRef(7, doc_key("T:\a.spw"))), True)]


def test_on_body_notes_a_refused_call_instead_of_dropping_the_edge_silently():
    """backlog-next A1: a COM error while asking whether an edge is on a body reads False AND is noted, so select
    reads the model once more (an edge counted out by a refused call was the «11 instead of 12»)."""
    import pythoncom

    from kompas_mcp.backends import com_select
    from kompas_mcp.backends.com import ComBackend

    class Edge:
        @property
        def IsSketchEdge(self):  # noqa: N802
            raise pythoncom.com_error(-2147417851, "server threw an exception", None, None)

    orig = com_select.cast
    com_select.cast = lambda o, i: o
    try:
        flaky: list[str] = []
        assert ComBackend._on_body(Edge(), "edge", flaky) is False
        assert flaky == ["0x80010105"], flaky
    finally:
        com_select.cast = orig


# R13: functions that already activate a document without putting the previous one back (each to be reviewed: some
# activate on purpose — a new document is meant to be in front)
ACTIVE_ALLOW = {
    "com_docs.py::doc_create",           # by design: the new document is meant to be in front
    "com_drawing_edit.py::_drw_geometry_ops", "com_part_surface.py::_op_helix",
    "com_drawing_edit.py::run_ops",          # the ops of _drw_geometry_ops, run with the view current (protocol 62)
}


def _is_restore(target: ast.Attribute) -> bool:
    v = target.value
    if isinstance(v, ast.Name):
        return v.id in {"prev", "other", "active"}
    return (isinstance(v, ast.Call) and bool(v.args) and isinstance(v.args[0], ast.Name) and v.args[0].id == "prev")


def test_r13_activating_a_document_puts_the_users_back():
    bad = []
    for f in sorted((SRC / "backends").glob("*.py")):
        text = f.read_text(encoding="utf-8")
        for fn in ast.walk(ast.parse(text)):
            if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            sets = [n for n in ast.walk(fn) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
                    and n.value.value is True and any(isinstance(t, ast.Attribute) and t.attr == "Active"
                                                      and not _is_restore(t) for t in n.targets)]
            src = ast.get_source_segment(text, fn) or ""
            decorated = any(isinstance(x, ast.Name) and x.id in {"keeps_user_doc", "keeps_doc_front"}
                            for x in fn.decorator_list)
            restores = any(isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and n.value.value is True
                           and any(isinstance(t, ast.Attribute) and t.attr == "Active" and _is_restore(t)
                                   for t in n.targets) for n in ast.walk(fn))        # a hand-written put-back
            paired = (decorated or restores or "_reactivate" in src or "_activated" in src
                      or f"{f.name}::{fn.name}" in ACTIVE_ALLOW)
            if sets and not paired:
                bad.append(f"{f.name}::{fn.name}")
    assert not bad, ("a function sets `.Active = True` and does not put the user's document back (`with "
                     f"self._activated(d):` or `self._reactivate(prev, d)`): {bad}")


def test_r14_the_views_of_a_drawing_are_cast_once_each(monkeypatch):
    """perf 37c7421, 1cf36bf P3: _assoc_views and _model_views make the two casts of a view (IAssociationView, IView)
    once — _model_views went through _model_view and cast every view four times."""
    from types import SimpleNamespace

    from kompas_mcp.backends import com_layout
    from kompas_mcp.backends.com_layout import LayoutOps
    casts = []
    monkeypatch.setattr(com_layout, "try_cast", lambda o, name: casts.append(name) or o)
    monkeypatch.setattr(com_layout, "cast", lambda o, name: casts.append(name) or o)
    rows = [SimpleNamespace(Number=0, ViewType=0, SourceFileName=""),
            SimpleNamespace(Number=1, ViewType=3, SourceFileName="a.m3d"),
            SimpleNamespace(Number=2, ViewType=1, SourceFileName="a.m3d"),      # destroyed: a stale label
            SimpleNamespace(Number=3, ViewType=1, SourceFileName=""),           # drawn by hand
            SimpleNamespace(Number=4, ViewType=2, SourceFileName="b.m3d")]
    ops = LayoutOps.__new__(LayoutOps)
    ops._views = lambda d: SimpleNamespace(Count=len(rows), View=lambda i: rows[i])
    assert [n for n, _ in ops._model_views(None)] == [1, 4]
    assert len(casts) == 2 * len(rows), casts
    casts.clear()
    assert [n for n, _ in ops._assoc_views(None)] == [1, 2, 3, 4]
    assert len(casts) == 2 * len(rows), casts
    assert LayoutOps._model_view(rows[2]) is None and LayoutOps._model_view(rows[4]) is rows[4]
