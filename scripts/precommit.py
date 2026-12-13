"""The checks every commit needs (docs/perf/TESTS.md level 0 + CI's ruff): non-zero exit when either fails, so
`python scripts/precommit.py && git commit …` cannot commit a failure (a pipe to `tail` hides the exit code).

Also the perf audit's gate (owner, 02.12.2026): the section «Блокирует коммит» of docs/perf/OPEN.md holds the open P1
and code-fixable P2 findings — while it lists any, the commit stops. P3 findings do not stop it (they are closed in a
batch before a lesson pass). The fix of a listed finding removes its line from OPEN.md in the same change."""

import re
import subprocess
import sys
from pathlib import Path

OPEN = Path(__file__).resolve().parents[1] / "docs" / "perf" / "OPEN.md"
GATE_HEADING = "## Блокирует коммит"


def blocking(text: str) -> list[str]:
    """The list items («- …», «1. …») of the gate section, HTML comments left out; [] when it has none."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    out: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.strip() == GATE_HEADING
            continue
        if inside and re.match(r"(?:[-*]|\d+\.)\s+\S", line):
            out.append(line.strip())
    return out


def main() -> int:
    try:
        items = blocking(OPEN.read_text(encoding="utf-8"))
    except OSError:
        items = []                                   # no audit file (an archive copy, CI): nothing to gate on
    if items:
        sys.stderr.write("FAILED: open perf-audit findings block the commit (docs/perf/OPEN.md):\n"
                         + "".join(f"  {i}\n" for i in items))
        return 3
    for cmd in (["ruff", "check", "src", "tests", "tools"],
                ["pytest", "tests/unit", "tests/contract", "-n", "4", "-q", "-p", "no:cacheprovider"]):
        r = subprocess.run([sys.executable, "-m", *cmd], check=False)
        if r.returncode:
            sys.stderr.write(f"FAILED: {' '.join(cmd)}\n")
            return r.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
