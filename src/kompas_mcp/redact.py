"""Reversible redaction (PLAN §1, enterprise overlay). Designations, file paths and names of people are
replaced with tokens ⟨D:xxxxxxxx⟩ in responses; tokens coming back in arguments are restored.
The token map lives only in this process' memory."""

from __future__ import annotations

import hashlib
import re
from typing import Any

REDACT_KEYS = {"marking", "path", "current_marking", "author", "designation", "organization",
               # file locations in save/export/import answers
               "saved_to", "previous_path", "kompas_copy", "source", "out_path", "backup_path",
               "root", "exported", "xlsx",
               # component and set files, the cleared exporter string of a STEP (sec 532740c)
               "file", "cleared_marking",
               # title block: people and designation (aliases and KOMPAS cell numbers)
               "developer", "checker", "tech_control", "norm_control", "approved",
               "2", "110", "111", "112", "113", "114", "115"}
_TOKEN_RE = re.compile(r"⟨D:([0-9a-f]{8})⟩")


class Redactor:
    def __init__(self, enabled: bool):
        self.enabled = enabled
        self._map: dict[str, str] = {}

    def _token(self, value: str) -> str:
        h = hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]
        self._map[h] = value
        return f"⟨D:{h}⟩"

    def redact(self, obj: Any, key: str | None = None) -> Any:
        if not self.enabled:
            return obj
        if isinstance(obj, dict):
            return {k: self.redact(v, k) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.redact(v, key) for v in obj]
        if isinstance(obj, str) and key in REDACT_KEYS and obj:
            return self._token(obj)
        return obj

    def unredact_str(self, s: str) -> str:
        if not self.enabled or not isinstance(s, str):
            return s
        return _TOKEN_RE.sub(lambda m: self._map.get(m[1], m[0]), s)

    def unredact(self, obj: Any) -> Any:
        if not self.enabled:
            return obj
        if isinstance(obj, dict):
            return {k: self.unredact(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.unredact(v) for v in obj]
        return self.unredact_str(obj) if isinstance(obj, str) else obj
