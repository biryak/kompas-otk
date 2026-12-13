"""Which live test areas a change touches (docs/perf/TESTS.md, item 1; tests/areas.py).

    python scripts/affected_tests.py            # working tree + index against HEAD
    python scripts/affected_tests.py HEAD~1     # against another revision

Prints the pytest arguments for the live run: `-m "drawing or review"` (perf excluded), `-m "not perf"` when the
change can break anything, or `none` when no live test is needed (unit + contract only). Before a release run the
whole live set with no -m (perf included).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from areas import ALL, areas_for  # noqa: E402


def changed(rev: str) -> list[str]:
    out = subprocess.run(["git", "diff", "--name-only", rev], cwd=ROOT, capture_output=True, text=True, check=True)
    untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True,
                               text=True, check=True)
    return [p for p in (out.stdout + untracked.stdout).splitlines() if p.strip()]


def main() -> int:
    rev = sys.argv[1] if len(sys.argv) > 1 else "HEAD"
    areas = areas_for(changed(rev))
    if not areas:
        out = "none"
    elif set(ALL) <= areas:
        out = '-m "not perf"'
    else:
        out = f'-m "({" or ".join(sorted(areas))}) and not perf"'
    sys.stdout.write(out + chr(10))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
