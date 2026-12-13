"""kompas-mcp CLI: serve (default) | connect | disconnect | worker | doctor | diag."""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from pathlib import Path


def _setup_logging() -> None:
    level = os.environ.get("KOMPAS_MCP_LOG_LEVEL", "INFO").upper()
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]  # stdout is the MCP channel
    log_dir = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "kompas-mcp" / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(log_dir / "server.log", maxBytes=5_000_000,
                                                             backupCount=5, encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=level, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv.pop(0) if argv and not argv[0].startswith("-") else "serve"
    if cmd == "worker":
        from .worker import main as worker_main
        return worker_main(argv)
    if cmd == "doctor":
        from .doctor import main as doctor_main
        return doctor_main(argv)
    if cmd == "diag":
        from .diag import main as diag_main
        return diag_main(argv)
    if cmd == "changes":
        # the AI change log for the department: kompas-mcp changes [--from YYYY-MM-DD] [--to …] [--xlsx file]
        from pathlib import Path

        from .audit import Audit
        opts = dict(zip(argv[::2], argv[1::2], strict=False))
        a = Audit()
        rows = a.read_changes(opts.get("--from"), opts.get("--to"), opts.get("--session"))
        if "--xlsx" in opts:
            print(a.changes_xlsx(rows, Path(opts["--xlsx"])))  # noqa: T201
        else:
            for r in rows:
                print(f"{r.get('date')} {r.get('ts')} {r.get('client', '')} {r.get('method')} {r.get('doc') or ''} "  # noqa: T201
                      f"{r.get('outcome')} {r.get('confirmed_by', '')}".rstrip())
        print(f"{len(rows)} change(s)", file=sys.stderr)  # noqa: T201
        return 0
    if cmd in ("connect", "disconnect"):
        from .clients import main as clients_main
        return clients_main(argv, remove=cmd == "disconnect")
    if cmd == "serve":
        _setup_logging()
        from .server import build_server
        from .supervisor import Supervisor

        backend = os.environ.get("KOMPAS_MCP_BACKEND", "com")
        build_server(supervisor=Supervisor(backend=backend)).run("stdio")
        return 0
    print(f"unknown command {cmd!r}; use serve | connect | disconnect | doctor | diag | worker", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
