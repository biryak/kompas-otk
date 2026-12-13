"""The live tests in one command (docs/perf/TESTS.md): the parallel workers (each with its own KOMPAS, -n auto) and,
AT THE SAME TIME, the attach-only modules on the KOMPAS that is running (24.11.2026: no user works in it, the
user said «используй все компасы для тестов»; they used to run after the workers, ≈20-40 s).

    python scripts/live_tests.py                         # the whole set, perf left out
    python scripts/live_tests.py -m "(drawing or sheet) and not perf"   # an affected selection

Prints both summaries; the exit code is non-zero when either pass failed."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ATTACH_ONLY = ("test_crash_recovery", "test_e2e_stdio", "test_interactive_material", "test_phase4_live")


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sel = argv if argv else ["-m", "not perf"]
    env = {**os.environ, "KOMPAS_INTEGRATION": "1"}
    py = sys.executable
    common = ["-q", "-p", "no:cacheprovider", "--tb=long", "-rfE", *sel]
    workers = subprocess.Popen([py, "-m", "pytest", "tests/integration", "-n", "auto", "--dist", "loadfile",
                                *common], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding="utf-8", errors="replace")
    attach = subprocess.Popen([py, "-m", "pytest", *[f"tests/integration/{m}.py" for m in ATTACH_ONLY], *common],
                              cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              encoding="utf-8", errors="replace")
    out_a, _ = attach.communicate()
    out_w, _ = workers.communicate()
    logs = Path(os.environ.get("LOCALAPPDATA", ROOT)) / "kompas-mcp" / "live-tests"
    logs.mkdir(parents=True, exist_ok=True)
    for title, out in (("workers", out_w), ("attach-only", out_a)):       # the whole output, the last run's
        (logs / f"last-{title}.txt").write_text(out, encoding="utf-8")    # kompas-closed: our own log
    for title, out in (("workers", out_w), ("attach-only", out_a)):
        sys.stdout.write(f"===== {title} =====\n" + "\n".join(out.rstrip().splitlines()[-25:]) + "\n")
    # pytest: 5 = no tests collected (a selection without attach-only modules) — not a failure
    bad = [rc for rc in (workers.returncode, attach.returncode) if rc not in (0, 5)]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
