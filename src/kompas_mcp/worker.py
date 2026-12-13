"""Worker process: owns the COM STA thread. Protocol: one JSON object per line.

stdin : {"id": 1, "method": "doc_list", "params": {}}
stdout: {"ready": true, ...}            (once, on start)
        {"id": 1, "result": {...}}  |  {"id": 1, "error": {"code": ..., "message": ...}}
Logs go to stderr only. The supervisor may kill this process at any time (PLAN §2).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import sys
import threading
import traceback
from typing import Any

from .errors import DISCONNECT_HRESULTS, NOT_RUNNING_HRESULTS, Code, KompasMcpError

log = logging.getLogger("kompas_mcp.worker")

def _say_not_opened(backend: object, n0: int, result: object) -> None:
    """The modal guard of a call answered a specification's «Открыть сборку?» «Нет» (com_uia): the answer says so.
    No recipe is given: none was verified to stop the question (probe 02.12.2026)."""
    done = (getattr(backend, "_assembly_not_opened", None) or [])[n0:]
    if not done or not isinstance(result, dict):
        return
    result.setdefault("warnings", []).append(
        "KOMPAS asked «Для обновления данных в спецификации необходимо перестроить и сохранить связанную сборку. "
        "Открыть сборку?» during this call: answered «Нет» — nothing was opened or changed, the specification keeps "
        "the data it had; compare its rows with asm_bom of the assembly before relying on it")


# Test-only hooks (fake backend): lets tests simulate hangs/crashes inside the worker.
_TEST_METHODS = {"_test_sleep", "_test_crash"}



def _say_rebuilt(backend: object, n0: int, result: object) -> None:
    """Protocol 54 (lesson 12, A57 / A58): the modal guard of a call answered «Перестроить чертеж?» «Да» (the user's
    decision 26.11) and the answer said nothing — the rebuilt view lost the hatching of a local cut, and the call that
    happened to run next (drw_add_positions) was blamed. Every answer names the drawings rebuilt during it."""
    done = (getattr(backend, "_rebuild_answered", None) or [])[n0:]
    if not done or not isinstance(result, dict) or result.get("rebuilt_in_memory"):
        return
    names = sorted({str(x) for x in done})
    result.setdefault("warnings", []).append(
        f"KOMPAS asked «Перестроить чертеж?» for {names} during this call: answered «Да» — the views were rebuilt to "
        "the changed model in memory (a local cut, hand edits of a view may change: check with view_capture)")

def _map_exception(e: BaseException) -> dict[str, Any]:
    if isinstance(e, KompasMcpError):
        return e.to_dict()
    try:
        import pywintypes  # type: ignore

        if isinstance(e, pywintypes.com_error):
            hr = e.args[0]
            if hr in DISCONNECT_HRESULTS:
                return KompasMcpError(Code.KOMPAS_DISCONNECTED, f"KOMPAS connection lost (HRESULT {hr:#x})",
                                      hint="KOMPAS may have been closed; retry to re-attach").to_dict()
            if hr in NOT_RUNNING_HRESULTS:
                return KompasMcpError(Code.KOMPAS_NOT_RUNNING, "KOMPAS-3D is not running",
                                      hint="start KOMPAS-3D (the server never starts it implicitly)").to_dict()
            return KompasMcpError(Code.KOMPAS_ERROR, f"COM error {hr & 0xFFFFFFFF:#010x}: {e.args[1]}",
                                  details={"hresult": hr, "excepinfo": str(e.args[2])[:300]}).to_dict()
    except ImportError:
        pass
    if isinstance(e, TypeError) and "unexpected keyword argument" in str(e) and (
            e.__traceback__ is None or e.__traceback__.tb_next is None):
        # lesson 1-3 re-pass: a misspelt key of a free-form dict (display, place …) reached the method call and came
        # back as INTERNAL with a Python traceback — it is the caller's mistake, said as one
        # protocol 63 (lesson 1, A52 [3]): «DocOps.doc_display() got an unexpected keyword argument …» named our own
        # method — the key is said, not the code
        import re as _re
        m = _re.search(r"unexpected keyword argument '([^']+)'", str(e))
        return KompasMcpError(Code.VALIDATION, f"unknown key {m.group(1)!r}" if m else "an unknown key",
                              hint="check the key's spelling against the tool's description", changed="no").to_dict()
    return KompasMcpError(Code.INTERNAL, f"{type(e).__name__}: {e}",
                          details={"trace": traceback.format_exc()[-1500:]}).to_dict()


def _emit(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def serve(backend_name: str, gen: int) -> int:
    com = backend_name == "com"
    if com:
        import pythoncom

        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    from .backends import make_backend

    backend = make_backend(backend_name, gen)
    rec_path = os.environ.get("KOMPAS_MCP_RECORD") if backend_name == "com" else None
    from .backends.replay import record as replay_record
    requests: queue.Queue[str | None] = queue.Queue()

    def reader() -> None:
        for line in sys.stdin:
            requests.put(line)
        requests.put(None)  # EOF: supervisor went away

    threading.Thread(target=reader, name="stdin-reader", daemon=True).start()
    _emit({"ready": True, "backend": backend_name, "gen": gen, "pid": os.getpid()})

    while True:
        try:
            line = requests.get(timeout=0.05)
        except queue.Empty:
            if com:
                pythoncom.PumpWaitingMessages()  # keep the STA responsive between jobs
            continue
        if line is None:
            break
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            rid, method, params = req["id"], req["method"], req.get("params") or {}
        except (ValueError, KeyError) as e:
            _emit({"id": None, "error": KompasMcpError(Code.VALIDATION, f"bad request: {e}").to_dict()})
            continue
        try:
            if method in _TEST_METHODS and backend_name == "fake":
                result = getattr(backend, method)(**params)
            elif method.startswith("_") or (backend_name != "replay" and not callable(getattr(backend, method, None))):
                raise KompasMcpError(Code.VALIDATION, f"unknown method {method!r}")
            else:
                n_answered = len(getattr(backend, "_rebuild_answered", ()) or ())
                n_declined = len(getattr(backend, "_assembly_not_opened", ()) or ())
                result = getattr(backend, method)(**params)
                _say_rebuilt(backend, n_answered, result)
                _say_not_opened(backend, n_declined, result)
            if rec_path:
                replay_record(rec_path, method, params, result=result)
            _emit({"id": rid, "result": result})
        except BaseException as e:  # noqa: BLE001
            log.debug("method %s failed", method, exc_info=True)
            err = _map_exception(e)
            if rec_path and not method.startswith("_"):
                replay_record(rec_path, method, params, error=err)
            _emit({"id": rid, "error": err})
    if com:
        try:        # own KOMPAS: quit at once, the client kills the tree 2 s after EOF (CRASHES.md item 15)
            from .backends.com_own import quit_own_fast
            quit_own_fast()
        except Exception:  # noqa: BLE001
            pass
        try:
            backend.reset_global_state()
        except Exception:  # noqa: BLE001
            pass
        pythoncom.CoUninitialize()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kompas-mcp worker")
    ap.add_argument("--backend", default="com", choices=["com", "fake", "replay"])
    ap.add_argument("--gen", type=int, required=True)
    a = ap.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=os.environ.get("KOMPAS_MCP_LOG_LEVEL", "INFO"))
    return serve(a.backend, a.gen)


if __name__ == "__main__":
    raise SystemExit(main())
