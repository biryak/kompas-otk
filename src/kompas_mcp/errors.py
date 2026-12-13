"""Single error vocabulary (PLAN §8). Every failure that reaches the model carries one of these codes."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Code(StrEnum):
    VALIDATION = "VALIDATION"
    NOT_FOUND = "NOT_FOUND"
    STALE_REF = "STALE_REF"
    SELECTION_MISMATCH = "SELECTION_MISMATCH"
    USER_BUSY = "USER_BUSY"
    BUSY = "BUSY"
    MODAL_DIALOG = "MODAL_DIALOG"
    TIMEOUT_UNKNOWN_OUTCOME = "TIMEOUT_UNKNOWN_OUTCOME"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    KOMPAS_DISCONNECTED = "KOMPAS_DISCONNECTED"
    KOMPAS_NOT_RUNNING = "KOMPAS_NOT_RUNNING"
    MULTIPLE_INSTANCES = "MULTIPLE_INSTANCES"
    KOMPAS_ERROR = "KOMPAS_ERROR"
    VERIFY_FAILED = "VERIFY_FAILED"
    ROLLBACK_INCOMPLETE = "ROLLBACK_INCOMPLETE"
    READ_ONLY_MANAGED = "READ_ONLY_MANAGED"
    PATH_DENIED = "PATH_DENIED"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    POLICY_DENIED = "POLICY_DENIED"
    LICENSE_UNAVAILABLE = "LICENSE_UNAVAILABLE"
    LICENSE_MODULE_MISSING = "LICENSE_MODULE_MISSING"
    CAPABILITY_MISSING = "CAPABILITY_MISSING"
    INTERNAL = "INTERNAL"


# Codes after which a blind retry is safe (nothing could have been changed).
_RETRYABLE = {Code.BUSY, Code.USER_BUSY, Code.MODAL_DIALOG, Code.KOMPAS_NOT_RUNNING}


# Was the document changed when the call failed? (ESKD practices plan 08, item 1.5: for the user this matters more
# than the code.) "no": refused before any change; "unknown": KOMPAS may have done part of it; "yes": a change
# stayed. A raise site that knows better passes `changed` itself.
_CHANGED = {
    Code.ROLLBACK_INCOMPLETE: "yes",
    Code.TIMEOUT_UNKNOWN_OUTCOME: "unknown", Code.NEEDS_REVIEW: "unknown", Code.KOMPAS_DISCONNECTED: "unknown",
    Code.KOMPAS_ERROR: "unknown", Code.VERIFY_FAILED: "unknown", Code.INTERNAL: "unknown",
}

# What the user (not the model) has to do, in Russian; only where the next step is theirs.
USER_ACTION = {
    Code.USER_BUSY: "Закончите команду в КОМПАС (Esc) — продолжу.",
    Code.MODAL_DIALOG: "В КОМПАС открыт диалог: закройте его — продолжу.",
    Code.KOMPAS_NOT_RUNNING: "Запустите КОМПАС-3D.",
    Code.MULTIPLE_INSTANCES: "Запущено несколько КОМПАС: оставьте один.",
    Code.KOMPAS_DISCONNECTED: "КОМПАС перестал отвечать или закрылся: проверьте его окно.",
    Code.LICENSE_UNAVAILABLE: "Нет свободной лицензии КОМПАС: проверьте менеджер лицензий.",
    Code.LICENSE_MODULE_MISSING: "Нет лицензии на нужный модуль КОМПАС.",
    Code.PATH_DENIED: "Папка вне разрешённых: добавьте её в KOMPAS_MCP_ROOTS или выберите другую.",
    Code.CONFIRMATION_REQUIRED: "Нужно ваше явное «да».",
    Code.READ_ONLY_MANAGED: "Файл под управлением PDM: возьмите его на редактирование в PDM.",
}


@dataclass
class KompasMcpError(Exception):
    code: Code
    message: str
    hint: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    changed: str | None = None

    def __post_init__(self) -> None:
        super().__init__(f"{self.code}: {self.message}")

    @property
    def retryable(self) -> bool:
        return self.code in _RETRYABLE

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"code": str(self.code), "message": self.message, "retryable": self.retryable,
                             "changed": self.changed or _CHANGED.get(self.code, "no")}
        if self.code in USER_ACTION:
            d["user_action"] = USER_ACTION[self.code]
        if self.hint:
            d["hint"] = self.hint
        if self.details:
            d["details"] = self.details
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> KompasMcpError:
        try:
            code = Code(d.get("code", "INTERNAL"))
        except ValueError:
            code = Code.INTERNAL
        return cls(code, d.get("message", ""), d.get("hint", ""), d.get("details") or {}, d.get("changed"))


# HRESULTs that mean the KOMPAS process is gone or unreachable (spike s06 / research 01).
DISCONNECT_HRESULTS = {
    -2147417848,  # RPC_E_DISCONNECTED        0x80010108
    -2147023174,  # RPC_S_SERVER_UNAVAILABLE  0x800706BA
    -2147023170,  # RPC_S_CALL_FAILED         0x800706BE
    -2147220995,  # CO_E_OBJNOTCONNECTED      0x800401FD
}
NOT_RUNNING_HRESULTS = {
    -2147221021,  # MK_E_UNAVAILABLE (GetActiveObject: not in ROT)  0x800401E3
}
