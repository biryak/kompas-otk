"""`kompas-mcp diag [--out file.zip]`: a support bundle (PLAN §10) — doctor report, versions, policy, recent logs
and audit records — with the user's identity masked: profile paths, user name, computer and domain names are
replaced, audit values under personal/designation keys are tokenised. Nothing is sent anywhere."""

from __future__ import annotations

import contextlib
import io
import json
import os
import platform
import re
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

from .redact import REDACT_KEYS

TAIL_LOG_LINES = 2000
TAIL_AUDIT_LINES = 500


def _identity() -> dict[str, str]:
    out = {}
    for var, token in (("USERPROFILE", "<USERPROFILE>"), ("USERNAME", "<USER>"), ("COMPUTERNAME", "<HOST>"),
                       ("USERDOMAIN", "<DOMAIN>")):
        v = os.environ.get(var)
        if v and len(v) >= 2:
            out[v] = token
    return out


def mask_text(text: str, ident: dict[str, str] | None = None) -> str:
    ident = _identity() if ident is None else ident
    for value in sorted(ident, key=len, reverse=True):          # longest first: profile path before user name
        for variant in {value, value.replace("\\", "\\\\"), value.replace("\\", "/")}:
            text = re.sub(re.escape(variant), ident[value], text, flags=re.IGNORECASE)
    return text


def _mask_obj(obj: Any, key: str | None = None) -> Any:
    if isinstance(obj, dict):
        return {k: _mask_obj(v, k) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_mask_obj(v, key) for v in obj]
    if isinstance(obj, str) and key in REDACT_KEYS and obj:
        return f"<{key}:{len(obj)} chars>"
    return obj


def _tail(paths: list[Path], n: int) -> list[str]:
    lines: list[str] = []
    for p in sorted(paths, key=lambda q: q.stat().st_mtime):
        try:
            lines.extend(p.read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            pass
    return lines[-n:]


def collect(out: Path | None = None) -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "kompas-mcp"
    ident = _identity()
    out = out or Path(tempfile.gettempdir()) / f"kompas-mcp-diag-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            from .doctor import main as doctor_main
            doctor_main([])
        except SystemExit:
            pass
        except Exception as e:  # noqa: BLE001
            print(f"doctor failed: {e!r}")
    versions = {"python": sys.version, "platform": platform.platform()}
    for mod in ("kompas_mcp", "mcp", "pydantic", "win32com"):
        try:
            m = __import__(mod)
            versions[mod] = getattr(m, "__version__", "?")
        except Exception:  # noqa: BLE001
            versions[mod] = "not importable"
    try:
        from .policy import load_policy
        policy = load_policy().summary()
    except Exception as e:  # noqa: BLE001
        policy = {"error": repr(e)}
    audit_dir = Path(os.environ.get("KOMPAS_MCP_AUDIT_DIR") or base / "audit")
    audit = []
    for line in _tail(list(audit_dir.glob("audit-*.jsonl")) if audit_dir.exists() else [], TAIL_AUDIT_LINES):
        try:
            audit.append(json.dumps(_mask_obj(json.loads(line)), ensure_ascii=False))
        except json.JSONDecodeError:
            continue
    logs = _tail(list((base / "logs").glob("server.log*")) if (base / "logs").exists() else [], TAIL_LOG_LINES)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("doctor.txt", mask_text(buf.getvalue(), ident))
        z.writestr("versions.json", mask_text(json.dumps(versions, indent=1), ident))
        z.writestr("policy.json", mask_text(json.dumps(policy, ensure_ascii=False, indent=1), ident))
        z.writestr("audit-tail.jsonl", mask_text("\n".join(audit), ident))
        z.writestr("server-log-tail.txt", mask_text("\n".join(logs), ident))
        z.writestr("README.txt", "kompas-mcp diagnostic bundle. User, computer and domain names, profile paths, "
                                 "designations and people's names are masked. Review before sending.\n")
    return out


def main(argv: list[str] | None = None) -> int:
    argv = list(argv or [])
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else None
    p = collect(out)
    print(str(p))
    return 0
