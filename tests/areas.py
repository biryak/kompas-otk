"""Areas of the live tests (docs/perf/TESTS.md, item 1): which live test module checks which part of the server, and
which source files can break which area. One table for the conftest (it marks the tests) and for
scripts/affected_tests.py (it picks the areas a commit touches).

Levels: 0 — every commit: unit + contract; 1 — a commit touching the COM layer: the live tests of the touched areas;
2 — before a release and in perf commits: the whole live set, `perf` included (G14, G18).
"""

from __future__ import annotations

AREAS = {
    "part": "3D parts: features, holes, threads, bodies, properties, materials",
    "sketch": "sketches and their parametrics",
    "drawing": "drawings: views, sections, dimensions, title block, TT",
    "asm": "assemblies: components, mates, BOM, embodiments",
    "spec": "specifications",
    "docs": "documents: create / open / save / close, import",
    "export": "export to STEP / IGES / PDF / DXF …",
    "review": "model / drawing / specification reviews and set checks",
    "process": "the server as a process: stdio, worker, crash recovery",
    "sheet": "sheet metal parts: sheet body, bends, unfold",
    "electro": "electrical: boards from ECAD, ПЭ3 / ВП, designators, schemes, harnesses",
    "perf": "level 2 only: performance standards G14 / G18, the G12 golden batch, the tutorial replays (Т.6)",
}

# live test module -> areas (every test of the module gets these marks)
MODULE_AREAS: dict[str, tuple[str, ...]] = {
    "test_com_backend": ("part", "docs"),
    "test_crash_recovery": ("process",),
    "test_e2e_stdio": ("process",),
    "test_golden": ("part", "sketch"),
    "test_import": ("docs", "export"),
    "test_interactive_material": ("part", "process"),
    "test_part_ops": ("part", "sketch"),
    "test_part_ops2": ("part", "sketch"),
    "test_phase3_live": ("docs", "export", "review", "drawing"),
    "test_phase4_live": ("part", "process"),
    "test_v15_gaps": ("part", "docs"),
    "test_v16_aux": ("part",),
    "test_v16_bodies": ("part",),
    "test_v16_details": ("part",),
    "test_v16_drawing": ("drawing",),
    "test_v16_sketch": ("sketch",),
    "test_v16_spec_rows": ("spec",),
    "test_v17_asm": ("asm", "review"),
    "test_electro_board": ("electro", "asm", "drawing"),
    "test_electro_tools": ("electro", "asm", "spec", "docs"),
    "test_electro_scheme": ("electro", "drawing"),
    "test_electro_harness": ("electro", "part", "asm"),
    "test_v17_drawing_complete": ("drawing",),
    "test_v17_intent": ("sketch", "part"),
    "test_p09_honest_edits": ("part", "sketch"),
    "test_p09_protocol36": ("part", "sketch", "docs"),
    "test_p09_protocol37": ("sketch", "drawing", "asm", "docs"),
    "test_p09_protocol38": ("drawing",),
    "test_p09_protocol39": ("drawing", "asm"),
    "test_p09_protocol40": ("drawing", "part"),
    "test_p09_protocol41": ("docs", "drawing", "sketch", "part", "spec"),
    # split of test_p09_protocol42 (03.12.2026): the old areas of the module, and the area of the subject — the
    # sheet tests did not run for a change of com_sheet.py, the drawing ones for a change of the drawing layer
    "test_p09_protocol42_drawing": ("docs", "sketch", "part", "asm", "drawing", "spec"),
    "test_p09_protocol42_sheet": ("docs", "sketch", "part", "asm", "sheet"),
    "test_p09_protocol42_model": ("docs", "sketch", "part", "asm"),
    "test_p09_review_noise": ("review", "drawing", "asm", "spec", "part"),
    "test_p09_part_sketches": ("part", "sketch"),
    "test_p09_part_holes": ("part", "sketch"),
    "test_p09_part_bodies": ("part", "sketch"),
    "test_p09_part_model": ("part", "sketch"),
    "test_p09_part_features": ("part", "sketch"),
    "test_p09_generalization": ("part", "sketch", "drawing"),   # blind test 30.11: tasks outside the lessons
    "test_p09_drawing_views": ("drawing", "review"),
    "test_p09_drawing_dims": ("drawing", "review"),
    "test_p11_acceptance": ("drawing", "review"),
    "test_p09_drawing_notes": ("drawing", "review"),
    "test_p09_drawing_geometry": ("drawing", "review"),
    "test_p09_drawing_fragments": ("drawing", "review"),
    "test_p09_asm_checks": ("asm", "review", "part"),
    "test_p09_asm_components": ("asm", "review", "part"),
    "test_p09_sheet": ("sheet",),
    "test_p09_sheet_lessons": ("sheet", "sketch"),   # lessons 7, 8: face sketches by model_points
    "test_p09_sheet_yuzgu": ("sheet", "sketch"),     # ЮЗГУ «Корпус» (perf c606c7d: its own module)
    # plan 09 Т.6: twelve whole lessons replayed (≈ 15 min on one KOMPAS) — level 2, see LEVEL2_MODULES
    "test_p09_tutorials": ("part", "sketch", "drawing", "asm", "spec", "review"),
    "test_v17_review": ("review", "drawing", "spec"),
    "test_v18_lifecycle": ("drawing", "spec", "review", "asm"),
    "test_v19_eskd": ("drawing", "review"),
    "test_v1_asm": ("asm",),
    "test_v1_drawing": ("drawing",),
    "test_v1_spec": ("spec", "drawing"),
}

# level 2 only: the performance standards and the big golden batch (export of one file per format stays at level
# 1 in test_export_3d / test_export_drawing_pdf_svg). Durations on 32ad507: G18 56 s, G12 55 s, G14 39 s.
PERF_TESTS = {"test_G14_large_tree_inspect_speed", "test_G18_large_assembly_performance", "test_G12_batch_export"}
# whole modules at level 2 only (marked perf like the tests above): the tutorial replays of plan 09 Т.6 — a lesson
# is minutes, every COM commit would pay for twelve of them
LEVEL2_MODULES = {"test_p09_tutorials"}

ALL = tuple(a for a in AREAS if a != "perf")

# source file (path under src/kompas_mcp, posix) -> areas its change can break. Missing file -> ALL (safe).
SOURCE_AREAS: dict[str, tuple[str, ...]] = {
    "backends/com.py": ALL,
    "backends/com_base.py": ALL,
    "backends/com_material.py": ALL,
    "backends/com_inspect.py": ALL,
    "backends/com_select.py": ALL,
    "backends/com_stage.py": ALL,
    "backends/com_part.py": ("part", "sketch", "review"),
    "backends/com_part_sketch.py": ("part", "sketch", "review"),
    "backends/com_part_extrude.py": ("part", "sketch", "review"),
    "backends/com_part_edges.py": ("part", "sketch", "review"),
    "backends/com_part_pattern.py": ("part", "sketch", "review"),
    "backends/com_part_surface.py": ("part", "sketch", "review"),
    "backends/com_part_hole.py": ("part", "sketch", "review"),
    "backends/com_feature.py": ("part", "sketch", "review"),
    "backends/com_variables.py": ("part", "sketch", "review"),
    "backends/com_part_read.py": ("part", "review"),
    "backends/com_sketch.py": ("sketch", "part"),
    "backends/com_sketch_constraints.py": ("sketch", "part"),
    "backends/com_sketch_state.py": ("sketch", "part"),
    "backends/com_docs.py": ("docs", "drawing", "spec", "review"),
    "backends/com_measure.py": ("docs", "drawing", "spec", "review"),
    "backends/com_stamp.py": ("docs", "drawing", "spec", "review"),
    "backends/com_display.py": ("docs", "drawing", "spec", "review"),
    "backends/com_uia.py": ("docs", "drawing", "spec", "review"),
    "backends/com_export.py": ("export", "spec"),
    "backends/com_drawing.py": ("drawing", "review", "spec"),
    "backends/com_drawing_views.py": ("drawing", "review", "spec"),
    "backends/com_drawing_sections.py": ("drawing", "review", "spec"),
    "backends/com_drawing_read.py": ("drawing", "review", "spec"),
    "backends/com_drawing_edit.py": ("drawing", "review", "spec"),
    "backends/com_drawing_dims.py": ("drawing", "review", "spec"),
    "backends/com_drawing_model_dims.py": ("drawing", "review", "spec"),
    "backends/com_drawing_draw.py": ("drawing", "review", "spec"),
    "backends/com_drawing_notes.py": ("drawing", "review", "spec"),
    "backends/com_layout.py": ("drawing", "review"),
    "backends/com_review.py": ("review", "drawing", "spec"),
    "backends/com_spec.py": ("spec", "review", "drawing"),
    "backends/com_asm.py": ("asm", "spec", "review"),
    "backends/com_drawing_refdes.py": ("drawing", "electro"),
    "backends/com_pe3.py": ("electro", "spec"),
    "backends/com_vp.py": ("electro", "spec"),
    "backends/com_asm_edit.py": ("asm", "spec", "review"),
    "backends/com_asm_check.py": ("asm", "spec", "review"),
    "backends/com_recalc.py": ("asm", "part"),
    "com/genpath.py": ALL,
    "com/install.py": ALL,
    "com/apidoc.py": (),
    "com/polynom.py": ("part",),
    "supervisor.py": ("process",),
    "worker.py": ("process",),
    "server.py": ("process",),
    "schema_slim.py": ("process",),
    "tool_help.py": ("process",),
    "measure2d.py": ("drawing",),
    "app.py": ("process",),
    "resources.py": ("process",),
    "tools_core.py": ("process",),
    "tools_part.py": ("process",),
    "tools_part_edit.py": ("process",),
    "tools_docs.py": ("process",),
    "tools_drawing.py": ("process",),
    "tools_spec.py": ("process",),
    "tools_export.py": ("process",),
    "tools_asm.py": ("process",),
    "tools_electric.py": ("electro", "process"),
    "review/__init__.py": ("review",),
    "review/dimensions.py": ("review",),
    "review/drawing.py": ("review",),
    "review/electrical.py": ("review",),
    "review/positions.py": ("review",),
    "review/scheme.py": ("review",),
    "review/set_data.py": ("review",),
    "findings_ru.py": ("review",),
    "threads.py": ("part", "drawing"),
    "gost.py": ("part",),
    "gost_build.py": ("part",),
    "backends/com_gost.py": ("part",),
    "backends/com_sheet.py": ("sheet",),
    "tech.py": ("part",),
    "backends/com_tech.py": ("part",),
    "fasteners.py": ("part",),
    "backends/com_fasteners.py": ("part",),
    "dof.py": ("review",),
    "backends/com_dof.py": ("review",),
    "backends/com_own.py": ALL,
    "dimchain.py": ("part",),
    "tolerances.py": ("drawing",),
    "stamp_cells.py": ("drawing",),
    "stamp_text.py": ("drawing",),
    "dim_geometry.py": ("drawing",),
    "dim_clutter.py": ("drawing",),
    "specification.py": ("spec",),
    "materials_seen.py": ("part",),
    "density_table.py": ("part",),
    "template_material.py": ("part", "review", "drawing"),
    "handles.py": ALL,
    "errors.py": ("process",),
    # no live behaviour: unit tests cover them
    "backends/api_uses.py": (), "backends/fake.py": (), "backends/replay.py": (), "audit.py": (), "clients.py": (),
    "confirm.py": (),
    "diag.py": (), "doctor.py": (), "exchange_privacy.py": (), "identity.py": (), "importer.py": ("docs",),
    "jobs.py": ("export",), "policy.py": (), "prompts.py": (), "redact.py": (), "xlsx_lite.py": (),
    # ECAD readers and writers (plan 10-И): plain text, no COM; the board from IDF (П1) checks them live
    "ecad/__init__.py": ("electro",), "ecad/idf.py": ("electro",), "ecad/idf_lib.py": ("electro",),
    "ecad/bom.py": ("electro",), "ecad/refdes.py": ("electro",), "ecad/idf_write.py": ("electro",),
    "ecad/outline.py": ("electro",), "ecad/pe3.py": ("electro",), "ecad/vp.py": ("electro",),
    "ecad/ugo_ke.py": ("electro", "drawing"),
    "ecad/idf_back.py": ("electro",),
    "backends/com_ecad.py": ("electro", "asm"),
    "backends/com_ecad_export.py": ("electro", "export"),
    "backends/com_electrical.py": ("electro",),
    "backends/com_scheme.py": ("electro", "drawing"),
    "scheme.py": ("electro", "drawing"),
    "lfr.py": ("electro", "drawing"),
    "ecad/te4.py": ("electro", "spec"),
    "backends/com_te4.py": ("electro", "spec"),
    "ecad/harness.py": ("electro", "part"),
    "ecad/harness_flat.py": ("electro", "part"),
    "backends/com_harness.py": ("electro", "part", "asm"),
    "__init__.py": (), "__main__.py": (),
    "backends/__init__.py": (), "com/__init__.py": (), "data/__init__.py": (),
    "data/server_instructions.md": (), "data/tested_tlb.json": ALL,
    # own ГОСТ tables (plan 09 п. 2.4): read by gost.py only, no live test reads them
    **{f"data/gost/gost_{n}.json": () for n in ("6636", "8820", "10549", "14034", "23360")},
}


def areas_for(paths: list[str]) -> set[str]:
    """Areas a set of changed repository paths can break. Live test files select themselves; tests/areas.py and
    the integration conftest select everything."""
    out: set[str] = set()
    for p in paths:
        p = p.replace("\\", "/")
        if p.startswith("src/kompas_mcp/"):
            out.update(SOURCE_AREAS.get(p.removeprefix("src/kompas_mcp/"), ALL))
        elif p.startswith("tests/integration/test_"):
            out.update(MODULE_AREAS.get(p.rsplit("/", 1)[-1].removesuffix(".py"), ALL))
        elif p in ("tests/areas.py", "tests/integration/conftest.py", "pyproject.toml", "uv.lock"):
            out.update(ALL)
    return out
