"""Opaque, self-describing handles (PLAN §3).

doc:<gen>:<key>              document; <gen> = connection generation, <key> = 8 hex chars
obj:<gen>:<key>:<b64id>      model-tree object; <b64id> = urlsafe-base64 of KOMPAS GetObjectId JSON
topo:<gen>:<key>:r<rev>:<n>  face/edge; valid only for revision <rev> of that document

A handle from an older generation (worker restarted / KOMPAS reconnected) is STALE_REF.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass

from .errors import Code, KompasMcpError

_KEY = r"[0-9a-f]{8}"
_DOC_RE = re.compile(rf"^doc:(\d+):({_KEY})$")
_OBJ_RE = re.compile(rf"^obj:(\d+):({_KEY}):([A-Za-z0-9_\-=]+)$")
_TOPO_RE = re.compile(rf"^topo:(\d+):({_KEY}):r(\d+):(\d+)$")


@dataclass(frozen=True)
class DocRef:
    gen: int
    key: str

    def __str__(self) -> str:
        return f"doc:{self.gen}:{self.key}"


@dataclass(frozen=True)
class ObjRef:
    doc: DocRef
    kompas_id: str  # raw GetObjectId JSON

    def __str__(self) -> str:
        b = base64.urlsafe_b64encode(self.kompas_id.encode("utf-8")).decode("ascii")
        return f"obj:{self.doc.gen}:{self.doc.key}:{b}"


@dataclass(frozen=True)
class TopoRef:
    doc: DocRef
    rev: int
    n: int

    def __str__(self) -> str:
        return f"topo:{self.doc.gen}:{self.doc.key}:r{self.rev}:{self.n}"


def _bad(kind: str, value: str) -> KompasMcpError:
    return KompasMcpError(Code.VALIDATION, f"malformed {kind} handle: {value!r}",
                          hint=f"pass a {kind} handle exactly as returned by the server")


def _check_gen(gen: int, current: int, value: str) -> None:
    if gen != current:
        raise KompasMcpError(Code.STALE_REF, f"handle {value!r} belongs to connection generation {gen}, "
                             f"current is {current}", hint="call doc_list to get fresh handles")


def parse_doc(value: str, current_gen: int) -> DocRef:
    m = _DOC_RE.match(value or "")
    if not m:
        raise _bad("doc", value)
    _check_gen(int(m[1]), current_gen, value)
    return DocRef(int(m[1]), m[2])


def parse_obj(value: str, current_gen: int) -> ObjRef:
    m = _OBJ_RE.match(value or "")
    if not m:
        raise _bad("obj", value)
    _check_gen(int(m[1]), current_gen, value)
    try:
        raw = base64.urlsafe_b64decode(m[3].encode("ascii")).decode("utf-8")
    except Exception as e:  # noqa: BLE001
        raise _bad("obj", value) from e
    # Spike s03: FindObjectById("") crashes inside KOMPAS — never let an empty/garbage id through.
    if not raw.startswith("{") or '"data"' not in raw:
        raise _bad("obj", value)
    return ObjRef(DocRef(int(m[1]), m[2]), raw)


def parse_topo(value: str, current_gen: int, current_rev: int) -> TopoRef:
    m = _TOPO_RE.match(value or "")
    if not m:
        raise _bad("topo", value)
    _check_gen(int(m[1]), current_gen, value)
    rev = int(m[3])
    if rev != current_rev:
        raise KompasMcpError(Code.STALE_REF, f"topology handle {value!r} is from revision {rev}, model is at "
                             f"{current_rev}", hint="re-run select to get fresh face/edge handles")
    return TopoRef(DocRef(int(m[1]), m[2]), rev, int(m[4]))
