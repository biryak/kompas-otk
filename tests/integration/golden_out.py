"""Where a live run writes its measured results (G*.json, pictures). Not into the repository: a run used to leave
tests/golden/results modified and every commit had to revert it. Default — %LOCALAPPDATA%/kompas-mcp/live-tests/
golden-results; KOMPAS_GOLDEN_RESULTS=repo writes the tracked copies (to refresh them on purpose), any other value
is a folder."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

REPO_RESULTS = Path(__file__).resolve().parents[1] / "golden" / "results"


def results_dir() -> Path:
    want = os.environ.get("KOMPAS_GOLDEN_RESULTS", "")
    if want == "repo":
        out = REPO_RESULTS
    elif want:
        out = Path(want)
    else:
        out = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "kompas-mcp" / "live-tests" / \
            "golden-results"
    out.mkdir(parents=True, exist_ok=True)
    return out
