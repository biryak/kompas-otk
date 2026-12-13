"""Confirmation by a PERSON, not by a flag the model sets (ESKD set review, item 2: the three roles agreed that
`confirmed_by_user` / `release_override` coming from the model are not a confirmation).

When the client supports MCP elicitation the server asks the user itself, in the client's own dialog, and the
model's flag does not count. On protocol 2026-07-28 that is an `InputRequiredResult`: the tool returns the question,
the client shows it and retries the same call with the answer; on older protocols the server sends
`elicitation/create` during the call. Without elicitation the flag is the only way (otherwise such clients could not
fill a title block at all) and the change log records `confirmed_by: "model_flag"`; the require_human_confirm policy
does not accept it."""

from __future__ import annotations

from typing import Any

import mcp_types as types
from pydantic import BaseModel, Field

from .errors import Code, KompasMcpError

KEY = "kompas_confirm"
_SCHEMA = {"type": "object", "properties": {"confirm": {"type": "boolean", "title": "Подтверждаю",
                                                         "description": "Да — подтверждаю именно эти значения"}},
           "required": ["confirm"]}


class _Confirm(BaseModel):
    confirm: bool = Field(description="Да — подтверждаю именно эти значения")


def can_ask(ctx: Any) -> bool:
    try:
        caps = ctx.client_capabilities
    except (AttributeError, ValueError):
        return False
    return caps is not None and getattr(caps, "elicitation", None) is not None


def _declined() -> KompasMcpError:
    return KompasMcpError(Code.CONFIRMATION_REQUIRED, "the user did not confirm",
                          hint="nothing was changed; ask what should be different")


async def ask_user(ctx: Any, message: str) -> str | types.InputRequiredResult | None:
    """'elicitation' when the user confirmed in the client's dialog; an InputRequiredResult the tool must return
    as is (2026-07-28: the client asks and retries); None when the client cannot ask; raises when the user declined
    or cancelled."""
    if not can_ask(ctx):
        return None
    if (ctx.protocol_version or "") >= "2026-07-28":
        # the answer is bound to THIS question: request_state carries a hash of the shown values, so a retry with
        # other arguments and an old answer is asked again (sec d055091)
        import hashlib
        state = "kompas-confirm:" + hashlib.sha256(message.encode("utf-8")).hexdigest()[:32]
        answers = ctx.input_responses or {}
        r = answers.get(KEY)
        if r is None or getattr(ctx, "request_state", None) != state:
            return types.InputRequiredResult(input_requests={KEY: types.ElicitRequest(
                params=types.ElicitRequestFormParams(message=message, requested_schema=_SCHEMA))},
                request_state=state)
        content = getattr(r, "content", None) or {}
        if getattr(r, "action", None) == "accept" and content.get("confirm") is True:
            return "elicitation"
        raise _declined()
    try:
        r = await ctx.elicit(message, _Confirm)
    except Exception as e:  # noqa: BLE001
        from mcp.shared.exceptions import NoBackChannelError
        if isinstance(e, NoBackChannelError):        # declared but this transport cannot carry the request
            return None
        raise
    if r.action == "accept" and getattr(r.data, "confirm", False):
        return "elicitation"
    raise _declined()
