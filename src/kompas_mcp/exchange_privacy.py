"""Strip local paths and the Windows user name from exchange-file headers before the file leaves the machine.

Spike s10: KOMPAS writes the full source path and the Windows login into the IGES global section (and STEP
FILE_NAME carries a name/author/organisation). Export goes through a staging folder, so those fields would leak
%TEMP%\\... and the user profile. We rewrite: file name -> bare basename, author/organisation -> given values
(default empty). Geometry is untouched.
"""

from __future__ import annotations

import os
import re
from pathlib import Path


def _hollerith(s: str) -> str:
    return f"{len(s)}H{s}"


def _iges_text(s: str) -> str:
    """IGES Hollerith text as KOMPAS writes it: cp1251 bytes (the file is handled as latin-1, 1 char = 1 byte)."""
    return s.encode("cp1251", errors="replace").decode("latin-1")


X2, X0 = "\\X2\\", "\\X0\\"


def _step_text(s: str) -> str:
    r"""ISO 10303-21 string encoding: non-ASCII as \X2\hhhh\X0\, backslash and quote doubled."""
    out, buf = [], []

    def flush() -> None:
        if buf:
            out.append(X2 + "".join(f"{ord(c):04X}" for c in buf) + X0)
            buf.clear()

    for ch in s:
        if 32 <= ord(ch) < 127:
            flush()
            out.append({"'": "''", "\\": "\\\\"}.get(ch, ch))
        else:
            buf.append(ch)
    flush()
    return "".join(out)


def clean_step(text: str, basename: str, author: str = "", organization: str = "") -> str:
    """FILE_NAME('name','time',('author'),('org'),'preproc','system','auth') in the HEADER section."""
    m = re.search(r"FILE_NAME\s*\((.*?)\)\s*;", text, flags=re.S)
    if not m:
        return text
    body = m.group(1)
    parts = _split_step_args(body)
    if len(parts) < 4:
        return text
    esc = lambda v: "'" + _step_text(v) + "'"  # noqa: E731
    parts[0] = esc(basename)
    parts[2] = f"({esc(author)})"
    parts[3] = f"({esc(organization)})"
    new = "FILE_NAME(" + ",".join(parts) + ");"
    return text[:m.start()] + new + text[m.end():]


def _split_step_args(body: str) -> list[str]:
    out, cur, depth, q = [], "", 0, False
    i = 0
    while i < len(body):
        ch = body[i]
        if q:
            cur += ch
            if ch == "'":
                if i + 1 < len(body) and body[i + 1] == "'":
                    cur += "'"
                    i += 1
                else:
                    q = False
        elif ch == "'":
            q = True
            cur += ch
        elif ch == "(":
            depth += 1
            cur += ch
        elif ch == ")":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
        i += 1
    out.append(cur.strip())
    return out


def _iges_split(glob: str) -> tuple[list[str], str, str]:
    """IGES global section -> raw parameter tokens (Hollerith kept as text), delimiters."""
    pd, rd = ",", ";"
    if glob.startswith("1H"):
        pd = glob[2]
        rest = glob[4:] if glob[3:4] == pd else glob[3:]
        if rest.startswith("1H"):
            rd = rest[2]
    toks, cur, i, raw_h = [], "", 0, False
    while i < len(glob):
        m = re.match(r"(\d+)H", glob[i:])
        if m and cur.strip() == "":
            n = int(m.group(1))
            start = i + len(m.group(0))
            cur, raw_h = glob[start:start + n], True
            i = start + n
            continue
        ch = glob[i]
        if ch in (pd, rd):
            toks.append(_hollerith(cur) if raw_h else cur.strip())
            cur, raw_h = "", False
            if ch == rd:
                break
        else:
            cur += ch
        i += 1
    return toks, pd, rd


def clean_iges(text: str, basename: str, author: str = "", organization: str = "") -> str:
    """Rewrite global params 4 (file name), 21 (author), 22 (organisation); re-flow G lines, fix the T record."""
    lines = text.splitlines()
    g_idx = [i for i, ln in enumerate(lines) if len(ln) >= 73 and ln[72] == "G"]
    if not g_idx:
        return text
    glob = "".join(lines[i][:72] for i in g_idx)
    toks, pd, rd = _iges_split(glob)
    if len(toks) < 22:
        return text
    toks[3] = _hollerith(_iges_text(basename))
    toks[20] = _hollerith(_iges_text(author)) if author else "0H"
    toks[21] = _hollerith(_iges_text(organization)) if organization else "0H"
    new_glob = pd.join(toks) + rd
    chunks = [new_glob[i:i + 72] for i in range(0, len(new_glob), 72)]
    g_lines = [f"{c:<72}G{n + 1:>7}" for n, c in enumerate(chunks)]
    out = lines[:g_idx[0]] + g_lines + lines[g_idx[-1] + 1:]
    # terminate record: S#######G#######D#######P####### then T sequence
    for k in range(len(out) - 1, -1, -1):
        ln = out[k]
        if len(ln) >= 73 and ln[72] == "T" and ln[8:9] == "G":  # fixed columns: S#######G#######D...
            out[k] = ln[:8] + f"G{len(g_lines):>7}" + ln[16:]
            break
    nl = "\r\n" if "\r\n" in text else "\n"
    return nl.join(out) + (nl if text.endswith(("\n", "\r\n")) else "")


def clean_file(path: str | os.PathLike, fmt: str, author: str = "", organization: str = "") -> bool:
    """In-place header cleaning for step*/iges; returns True if the file was rewritten."""
    p = Path(path)
    if not (fmt.startswith("step") or fmt == "iges"):
        return False
    text = p.read_text(encoding="latin-1")
    new = (clean_step if fmt.startswith("step") else clean_iges)(text, p.name, author, organization)
    if new != text:
        p.write_text(new, encoding="latin-1", newline="")
        return True
    return False


def leaks(path: str | os.PathLike, needles: list[str]) -> list[str]:
    """Which of `needles` (paths, user name) still occur in the file header region."""
    head = Path(path).read_bytes()[:20000].decode("latin-1", errors="replace").lower()
    return [n for n in needles if n and n.lower() in head]
