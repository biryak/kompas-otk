"""Prints tools/list size from the snapshot against the budget (docs/perf/TOKENS.md).
Run after KOMPAS_UPDATE_SNAPSHOT=1.

`--set electric` measures the whole surface with the opt-in instrument-making set (KOMPAS_MCP_TOOLSETS=electric, plan
10-И §10): the mechanics part is still checked against TOOLS_BUDGET_B and the addition against ELECTRIC_TOOLS_BUDGET_B.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "unit"))
import test_perf_rules as t  # noqa: E402, I001  - the path insert above has to run first


if "--set" in sys.argv and sys.argv[sys.argv.index("--set") + 1] == "electric":
    electric = t.SNAPSHOT.with_name("tools_electric.json")
    if not electric.exists():
        sys.exit(f"no {electric.name}: run KOMPAS_UPDATE_SNAPSHOT=1 uv run pytest tests/unit/"
                 "test_tool_schema_snapshot.py once")
    base = t._tool_sizes(t.SNAPSHOT)
    both = t._tool_sizes(electric)
    added = sum(both.values()) - sum(base.values())
    added_tools = {k: v for k, v in both.items() if k not in base}
    print(f"mechanics {sum(base.values())} B of {t.TOOLS_BUDGET_B}; electric set +{added} B of "
          f"{t.ELECTRIC_TOOLS_BUDGET_B} (whole surface {sum(both.values())} B); largest electric: "
          + ", ".join(f"{k} {v}" for k, v in sorted(added_tools.items(), key=lambda kv: -kv[1])[:4]))
    if sum(base.values()) > t.TOOLS_BUDGET_B or added > t.ELECTRIC_TOOLS_BUDGET_B:
        sys.exit(1)
else:
    sizes = t._tool_sizes()
    print(f"tools/list {sum(sizes.values())} B of {t.TOOLS_BUDGET_B}; largest: "
          + ", ".join(f"{k} {v}" for k, v in sorted(sizes.items(), key=lambda kv: -kv[1])[:4]))
    if t.SHORT_SNAPSHOT.exists():           # the short tier (KOMPAS_MCP_DESCRIPTIONS=short, Б2)
        short = t._tool_sizes(t.SHORT_SNAPSHOT)
        cut = sorted(((sizes[k] - v, k) for k, v in short.items() if v < sizes[k]), reverse=True)
        print(f"short tier {sum(short.values())} B (-{sum(sizes.values()) - sum(short.values())} B); most cut: "
              + ", ".join(f"{k} -{d}" for d, k in cut[:4]))
