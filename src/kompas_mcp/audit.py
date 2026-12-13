"""Append-only audit log (PLAN §10): one JSON line per worker call, daily files, retention configurable.

Values that may carry design data (stamp texts, designations, code) are truncated; with redaction on,
the already-redacted parameters are written. Never raises: auditing must not break the tool call."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("kompas_mcp.audit")
MAX_VALUE = 200


def _default_dir() -> Path:
    if os.environ.get("KOMPAS_MCP_AUDIT_DIR"):
        return Path(os.environ["KOMPAS_MCP_AUDIT_DIR"])
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "kompas-mcp" / "audit"


def _trim(v: Any) -> Any:
    if isinstance(v, str):
        return v if len(v) <= MAX_VALUE else v[:MAX_VALUE] + f"…(+{len(v) - MAX_VALUE})"
    if isinstance(v, dict):
        return {k: _trim(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_trim(x) for x in v[:50]] + (["…"] if len(v) > 50 else [])
    return v


SESSION_MAX = 500
# what a change record keeps from a mutation's result: enough to say what changed and how to revert it
_KEEP = ("created", "before", "after", "added", "deleted", "changed", "changed_rows", "changed_dimensions",
         "unbound_dimensions", "saved_to", "general_roughness")


def write_ui_event(event: str, **fields: Any) -> None:
    """A line for something the SERVER did to a KOMPAS window itself (a button pressed through UI Automation), outside
    any tool call — perf e4b6d05: two crashes followed a box that was closed by something the audit did not show.
    Never raises."""
    try:
        folder = _default_dir()
        folder.mkdir(parents=True, exist_ok=True)
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "method": f"ui:{event}", "mutating": False, "outcome": "ok",
               "params": _trim(fields)}
        with open(folder / f"audit-{time.strftime('%Y%m%d')}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except OSError as e:
        log.warning("audit write failed: %s", e)


class Audit:
    """Daily JSONL files on disk, plus the changes of THIS server session in memory (engineer lifecycle review,
    item 2): what the AI changed, where, the outcome, before/after and whether Ctrl+Z reverts it."""

    def __init__(self, folder: Path | None = None, retention_days: int | None = None):
        import uuid
        self.session: list[dict[str, Any]] = []
        self.remark: str | None = None    # plan 09 п. 3.8: the norm-control / technologist remark being worked on
        # attribution of every change record on disk (ESKD set review, item 3)
        self.session_id = uuid.uuid4().hex[:12]
        self.started = time.strftime("%Y-%m-%d")
        self.attribution: dict[str, Any] = {"session": self.session_id}
        self.folder = folder or _default_dir()
        self.retention_days = retention_days or int(os.environ.get("KOMPAS_MCP_AUDIT_DAYS", "90"))
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._prune()
        except OSError as e:
            log.warning("audit disabled: %s", e)

    def _prune(self) -> None:
        cutoff = time.time() - self.retention_days * 86400
        for f in [*self.folder.glob("audit-*.jsonl"), *self.folder.glob("changes-*.jsonl")]:
            if f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)

    def write(self, *, method: str, params: dict[str, Any], mutating: bool, gen: int, duration_s: float,
              outcome: str, error: dict[str, Any] | None = None, result: dict[str, Any] | None = None,
              confirmed_by: str | None = None) -> None:
        rec: dict[str, Any] = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "method": method, "mutating": mutating,
                               "gen": gen, "duration_s": round(duration_s, 3), "outcome": outcome,
                               "params": _trim(params)}
        if error:
            rec["error"] = {k: error.get(k) for k in ("code", "message")}
        if result:
            receipt = result.get("receipt") or {}
            for k in ("backup_path", "rev_before", "rev_after", "verification", "undo_supported"):
                if k in receipt:
                    rec[k] = receipt[k]
        if confirmed_by:
            rec["confirmed_by"] = confirmed_by
        if mutating:
            self._remember(method, params, outcome, error, result, confirmed_by)
        try:
            with open(self.folder / f"audit-{time.strftime('%Y%m%d')}.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        except OSError as e:
            log.warning("audit write failed: %s", e)

    def _remember(self, method: str, params: dict[str, Any], outcome: str, error: dict[str, Any] | None,
                  result: dict[str, Any] | None, confirmed_by: str | None = None) -> None:
        rec: dict[str, Any] = {"n": len(self.session) + 1, "ts": time.strftime("%H:%M:%S"), "method": method,
                               "doc": params.get("doc") or params.get("assembly"), "outcome": outcome}
        if confirmed_by:
            rec["confirmed_by"] = confirmed_by
        if self.remark:
            rec["remark"] = self.remark
        args = {k: v for k, v in params.items() if k not in ("doc", "assembly")}
        if args:
            rec["args"] = _trim(args)
        if error:
            rec["error"] = error.get("code")
        if result:
            receipt = result.get("receipt") or {}
            if not receipt:
                rec["undo"] = "not recorded"
            elif receipt.get("undo_supported", True) and receipt.get("undo_entries", 1):
                rec["undo"] = "ctrl_z"
            else:
                rec["undo"] = "explicit (see before)"
            for k in ("volume_delta_mm3", "new_features"):
                if receipt.get(k) not in (None, [], 0):
                    rec[k] = receipt[k]
            if receipt.get("before") is not None:
                rec["before"] = _trim(receipt["before"])
            for k in _KEEP:
                if result.get(k) not in (None, [], {}):
                    rec[k] = _trim(result[k])
        self.session.append(rec)
        del self.session[:-SESSION_MAX]
        self._persist(rec)

    def _persist(self, rec: dict[str, Any]) -> None:
        """The change record also goes to changes-YYYYMMDD.jsonl with who/what made it: it outlives the server
        (ESKD set review, item 3: the department needs the AI's changes after the session, e.g. for a notice)."""
        try:
            line = {"date": time.strftime("%Y-%m-%d"), **self.attribution, **rec}
            with open(self.folder / f"changes-{time.strftime('%Y%m%d')}.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
        except OSError as e:
            log.warning("change log write failed: %s", e)

    def read_changes(self, date_from: str | None = None, date_to: str | None = None,
                     session: str | None = None) -> list[dict[str, Any]]:
        """Change records on disk between two dates (YYYY-MM-DD, inclusive). This session's records are read from its
        start date on (perf d9d755f P3: not all 90 days of files)."""
        if session == self.session_id and not date_from:
            date_from = self.started
        out = []
        for f in sorted(self.folder.glob("changes-*.jsonl")):
            day = f.stem.split("-", 1)[1]
            day = f"{day[:4]}-{day[4:6]}-{day[6:8]}"
            if (date_from and day < date_from) or (date_to and day > date_to):
                continue
            for ln in f.read_text(encoding="utf-8").splitlines():
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if session is None or r.get("session") == session:
                    out.append(r)
        return out

    @staticmethod
    def changes_xlsx(rows: list[dict[str, Any]], path: Path) -> Path:
        from .xlsx_lite import write_xlsx
        head = ["Дата", "Время", "Сессия", "Клиент", "Версия сервера", "Действие", "Документ", "Результат",
                "Ошибка", "Откат", "Подтверждено", "Изменение объёма, мм3", "Новые элементы", "Было"]
        data = [[r.get("date", ""), r.get("ts", ""), r.get("session", ""), r.get("client", ""),
                 r.get("server", ""), r.get("method", ""), r.get("doc") or "", r.get("outcome", ""),
                 r.get("error", ""), r.get("undo", ""), r.get("confirmed_by", ""), r.get("volume_delta_mm3", ""),
                 ", ".join(r.get("new_features") or []),
                 json.dumps(r["before"], ensure_ascii=False) if r.get("before") is not None else ""] for r in rows]
        write_xlsx(path, head, data, sheet_name="Изменения ИИ")
        return path

    # plan 09 п. 3.7: what a change is, in the words of a change notice (ГОСТ 2.503 «Содержание изменения»)
    NOTICE_WHAT = {
        "variables_set": "Изменены переменные (размеры)", "feature_set": "Изменены параметры операции",
        "feature_pointer": "Перемещён указатель дерева", "variables_table": "Изменена таблица переменных",
        "feature_edit": "Переименована / исключена операция", "feature_delete": "Удалена операция",
        "sketch_create": "Создан / изменён эскиз", "part_extrude": "Добавлено выдавливание",
        "part_revolve": "Добавлена операция вращения", "part_hole": "Добавлено отверстие",
        "part_fillet_chamfer": "Добавлены скругления / фаски", "part_pattern": "Добавлен массив",
        "part_thread_rib_draft": "Добавлены резьба / ребро / уклон / элемент по ГОСТ",
        "part_gost_element": "Добавлен элемент по ГОСТ (канавка, проточка, паз)",
        "part_sheet_metal": "Листовое тело: тело, сгиб или развёртка",
        "part_set_properties": "Изменены обозначение / наименование", "material_apply": "Изменён материал",
        "drw_set_stamp": "Изменена основная надпись", "drw_add_dimension": "Добавлен размер",
        "drw_view_edit": "Изменён вид / размер на чертеже", "drw_rebuild": "Чертёж перестроен по модели",
        "drw_tech_requirements": "Изменены технические требования", "spec_edit": "Изменена спецификация",
        "asm_add_component": "Добавлен компонент", "asm_edit": "Изменена сборка", "asm_mate": "Добавлено сопряжение"}

    @classmethod
    def notice_xlsx(cls, rows: list[dict[str, Any]], path: Path, docs: dict[str, str]) -> Path:
        """Plan 09 п. 3.7: a DRAFT of a change notice from the change log — per successful change the document,
        what changed, was / became; the number, the reason, the change code, signatures and the release decision
        are left to people (ГОСТ 2.503)."""
        from .xlsx_lite import write_xlsx

        def short(v: Any) -> str:
            t = json.dumps(v, ensure_ascii=False, default=str) if not isinstance(v, str) else v
            return t if len(t) <= 300 else t[:297] + "…"
        head = ["№", "Документ", "Содержание изменения", "Было", "Стало", "Отменяется Ctrl+Z",
                "Причина изменения (конструктор)", "Код изменения (конструктор)"]
        data = []
        for r in rows:
            if r.get("outcome") != "ok" or r.get("method") in ("doc_save", "doc_close", "doc_create", "export"):
                continue
            data.append([len(data) + 1, docs.get(r.get("doc") or "", r.get("doc") or ""),
                         cls.NOTICE_WHAT.get(r.get("method", ""), r.get("method", "")),
                         short(r["before"]) if r.get("before") is not None else "",
                         short(r.get("args") or ""), "да" if r.get("undo") == "ctrl_z" else "нет", "", ""])
        data.append(["", "ЧЕРНОВИК ИИ из журнала изменений сервера. Номер извещения, причину, код изменения, "
                     "подписи и решение о выпуске заполняют люди (ГОСТ 2.503).", "", "", "", "", "", ""])
        write_xlsx(path, head, data, sheet_name="Черновик извещения", widths=[5, 30, 34, 40, 40, 10, 30, 14])
        return path

    @classmethod
    def remarks_xlsx(cls, rows: list[dict[str, Any]], path: Path, docs: dict[str, str]) -> Path | None:
        """Plan 09 п. 3.8 (research 07, H10): «remark — what was done — where — status» for the second round of norm
        control. Status is only «предложено»: a remark is closed by the norm-controller / technologist."""
        from .xlsx_lite import write_xlsx
        done = [r for r in rows if r.get("remark") and r.get("outcome") == "ok"
                and r.get("method") not in ("doc_save", "doc_close", "doc_create", "export")]
        if not done:
            return None

        def short(v: Any) -> str:
            t = json.dumps(v, ensure_ascii=False, default=str) if not isinstance(v, str) else v
            return t if len(t) <= 200 else t[:197] + "…"
        head = ["Замечание", "Документ", "Что сделано", "Было", "Стало", "Статус"]
        data = [[r["remark"], docs.get(r.get("doc") or "", r.get("doc") or ""),
                 cls.NOTICE_WHAT.get(r.get("method", ""), r.get("method", "")),
                 short(r["before"]) if r.get("before") is not None else "", short(r.get("args") or ""),
                 "предложено (закрывает нормоконтролёр / технолог)"]
                for r in sorted(done, key=lambda r: r["remark"])]
        write_xlsx(path, head, data, sheet_name="Работа по замечаниям", widths=[36, 28, 34, 34, 34, 26])
        return path

    SHORT = ("n", "ts", "method", "doc", "outcome", "error", "undo", "confirmed_by", "volume_delta_mm3",
             "new_features", "remark")

    def note(self, *, method: str, doc: str | None, what: str, confirmed_by: str) -> None:
        """A decision that is not a KOMPAS call (e.g. export despite the release check)."""
        rec = {"n": len(self.session) + 1, "ts": time.strftime("%H:%M:%S"), "method": method, "doc": doc,
               "outcome": what, "confirmed_by": confirmed_by}
        self.session.append(rec)
        del self.session[:-SESSION_MAX]
        self._persist(rec)

    def session_log(self, doc: str | None = None, limit: int = 30, full: bool = False) -> dict[str, Any]:
        """The last `limit` changes (perf 48fb3ec P2: 500 full records ≈ 300 KB in one answer); short form unless
        full=True (args, before/after)."""
        rows = [r for r in self.session if doc is None or r.get("doc") == doc]
        shown = rows[-limit:] if limit > 0 else rows
        if not full:
            shown = [{k: r[k] for k in self.SHORT if k in r} for r in shown]
        return {"changes": shown, "count": len(rows), "shown": len(shown),
                "note": "changes made through this server since it started (newest last); 'undo': ctrl_z = one "
                        "Ctrl+Z in KOMPAS reverts it, explicit = KOMPAS keeps no Undo, revert from 'before'"}
