"""`kompas-mcp connect | disconnect`: register the server in MCP clients (Claude, VS Code/Copilot, Cursor, Windsurf,
Gemini CLI, Codex CLI, LM Studio). kompas-mcp is a plain stdio MCP server, so any MCP client with any model works;
this module only writes each client's own config file the way that client documents it.

    kompas-mcp connect                      list clients found on this computer and whether kompas is registered
    kompas-mcp connect cursor [--roots D:\\CAD] [--profile read-only]
    kompas-mcp connect --all                every client found
    kompas-mcp connect --print              JSON block for any other MCP client (copy into its settings)
    kompas-mcp connect dsh [--dsh-profile web]   DeepSeek Harness: a row in $DSH_HOME/profiles/<p>/cordis.patch.yml
    kompas-mcp connect --print dsh          the same row as YAML
    kompas-mcp disconnect cursor | --all

Rules: an existing config is backed up to `<file>.bak-kompas-mcp` before the first change (the path is printed;
`disconnect --remove-backups` deletes it); other entries and
settings are kept; files are written atomically in UTF-8. A config that is not plain JSON (JSON with comments) is
not rewritten: the user gets the block to paste.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NAME = "kompas"


@dataclass(frozen=True)
class Client:
    id: str
    title: str
    find: Callable[[], Path | None]                 # config file to use; None = client not found
    kind: str = "mcpServers"                        # mcpServers | vscode | codex | claude-code | dsh
    note: str = ""


def _home() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home())


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or _home() / "AppData" / "Roaming")


def _localappdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or _home() / "AppData" / "Local")


def _in(dir_: Path, file: str) -> Path | None:
    return dir_ / file if dir_.is_dir() else None


def _claude_desktop() -> Path | None:
    """Classic installer: %APPDATA%\\Claude. Windows-package builds: %LOCALAPPDATA%\\Claude-Data\\<pkg> or the
    package's LocalCache. An existing config wins, then the newest layout that exists."""
    dirs = sorted(p for p in (_localappdata() / "Claude-Data").glob("*") if p.is_dir())
    dirs += [p / "LocalCache" / "Roaming" / "Claude" for p in sorted((_localappdata() / "Packages").glob("Claude_*"))
             if (p / "LocalCache" / "Roaming" / "Claude").is_dir()]
    dirs.append(_appdata() / "Claude")
    for d in dirs:
        if (d / "claude_desktop_config.json").is_file():
            return d / "claude_desktop_config.json"
    return next((d / "claude_desktop_config.json" for d in dirs if d.is_dir()), None)


def _claude_code_cfg() -> Path | None:
    """The `claude` CLI when it is on PATH (it is the documented way to add a server); otherwise ~/.claude.json —
    Claude Code inside the Claude desktop app has no CLI on PATH but reads its user-scope servers from that file
    (seen live: the desktop app's Code tab started `kompas` from ~/.claude.json mcpServers)."""
    w = shutil.which("claude")
    if w:
        return Path(w)
    cfg = _home() / ".claude.json"
    return cfg if cfg.is_file() else None


def _dsh_home() -> Path:
    return Path(os.environ.get("DSH_HOME") or _home() / ".dsh")


def _dsh_profile() -> str:
    return os.environ.get("KOMPAS_MCP_DSH_PROFILE") or "web"


def _dsh() -> Path | None:
    """DeepSeek Harness has no mcp.json: a server is a row of the @deepseek-ai/dsh-mcp-client plugin in a Cordis
    patch file. The PROFILE patch ($DSH_HOME/profiles/<profile>/cordis.patch.yml, profile web by default) is used,
    not the home-level one that applies to every profile: a row whose plugin a profile has not installed stops that
    profile from starting (deepseek-ai/deepseek-harness docs, discussion 2815)."""
    if not (_dsh_home().is_dir() or shutil.which("dsh")):
        return None
    return _dsh_home() / "profiles" / _dsh_profile() / "cordis.patch.yml"


def _codex() -> Path | None:
    d = Path(os.environ.get("CODEX_HOME") or _home() / ".codex")
    return d / "config.toml" if d.is_dir() or shutil.which("codex") else None


def _gemini() -> Path | None:
    d = _home() / ".gemini"
    return d / "settings.json" if d.is_dir() or shutil.which("gemini") else None


CLIENTS: dict[str, Client] = {c.id: c for c in (
    Client("claude-desktop", "Claude Desktop", _claude_desktop),
    Client("claude-code", "Claude Code", _claude_code_cfg, kind="claude-code",
           note="also Claude Code in the Claude desktop app; restart its sessions or run /mcp, then check that "
                "this list still says registered (a running Claude Code also rewrites ~/.claude.json)"),
    Client("vscode", "VS Code (GitHub Copilot, agent mode)", lambda: _in(_appdata() / "Code" / "User", "mcp.json"),
           kind="vscode", note="Copilot Chat: agent mode; models chosen in VS Code"),
    Client("cursor", "Cursor", lambda: _in(_home() / ".cursor", "mcp.json")),
    Client("windsurf", "Windsurf", lambda: _in(_home() / ".codeium" / "windsurf", "mcp_config.json")),
    Client("gemini", "Gemini CLI", _gemini),
    Client("codex", "Codex CLI (OpenAI)", _codex, kind="codex"),
    Client("dsh", "DeepSeek Harness (dsh)", _dsh, kind="dsh",
           note="needs its MCP plugin in the profile: dsh plugin --profile web add @deepseek-ai/dsh-mcp-client"),
    Client("lmstudio", "LM Studio (local models)", lambda: _in(_home() / ".lmstudio", "mcp.json"),
           note="use a model with tool calling (e.g. Qwen3, gpt-oss); small models handle 46 tools poorly"),
)}


# ------------------------------------------------------------------------------------------------------ entry
def server_command() -> str:
    """Absolute path of the kompas-mcp launcher (clients do not share the user's PATH reliably)."""
    w = shutil.which("kompas-mcp")
    if w:
        return str(Path(w).resolve())
    me = Path(sys.argv[0])
    if me.suffix.lower() == ".exe" and me.exists():
        return str(me.resolve())
    return "kompas-mcp"


_CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")


def entry(roots: str, profile: str | None = None, command: str | None = None) -> dict[str, Any]:
    """The server entry; a value with a line break or another control character is refused for every client
    (in a YAML / TOML / JSON config it would be folded, cut at our markers or break the file — sec bab12a3)."""
    for what, v in (("--roots", roots), ("--profile", profile or ""), ("--command", command or "")):
        if _CONTROL.search(v):
            raise ValueError(f"{what} contains a line break or a control character")
    env = {"KOMPAS_MCP_ROOTS": roots}
    if profile:
        env["KOMPAS_MCP_PROFILE"] = profile
    return {"command": command or server_command(), "args": ["serve"], "env": env}


def default_roots() -> str:
    if os.environ.get("KOMPAS_MCP_ROOTS"):
        return os.environ["KOMPAS_MCP_ROOTS"]
    return str(_home() / "Documents")


# ------------------------------------------------------------------------------------------------------ files
def _read_json(path: Path) -> dict[str, Any] | None:
    """{} for a missing/empty file, None when it is not plain JSON (comments, trailing commas)."""
    if not path.is_file() or not path.read_text(encoding="utf-8-sig").strip():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def backup_of(path: Path) -> Path:
    return path.with_name(path.name + ".bak-kompas-mcp")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    bak = backup_of(path)
    if path.is_file() and not bak.exists():
        shutil.copy2(path, bak)
    tmp = path.with_name(path.name + ".tmp-kompas-mcp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:                                        # security audit 0.6.0: no stray copy after a failed write
        tmp.unlink(missing_ok=True)


def _json_set(path: Path, key: str, value: dict[str, Any] | None) -> str:
    data = _read_json(path)
    if data is None:
        raise ValueError(f"{path} is not plain JSON (comments?): add the block from `kompas-mcp connect --print`")
    servers = data.get(key)
    if not isinstance(servers, dict):
        servers = {}
    if value is None:
        if NAME not in servers:
            return "not registered"
        del servers[NAME]
    else:
        servers[NAME] = value
    data[key] = servers
    _write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return "removed" if value is None else "registered"


_TOML_SECTION = re.compile(r"(?ms)^\[mcp_servers\.kompas(?:\.[^\]\n]*)?\][ \t]*\n.*?(?=^\[|\Z)")


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)      # a TOML basic string is a JSON string for our values


def _codex_set(path: Path, value: dict[str, Any] | None) -> str:
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    had = bool(_TOML_SECTION.search(text))
    text = _TOML_SECTION.sub("", text).rstrip("\n")
    if value is None and not had:
        return "not registered"
    if value is not None:
        env = ", ".join(f"{k} = {_toml_str(v)}" for k, v in value["env"].items())
        block = (f"[mcp_servers.kompas]\ncommand = {_toml_str(value['command'])}\nargs = [\"serve\"]\n"
                 f"env = {{ {env} }}\nstartup_timeout_sec = 60\ntool_timeout_sec = 300\n")
        text = (text + "\n\n" if text else "") + block
    _write(path, text + ("\n" if text and not text.endswith("\n") else ""))
    return "removed" if value is None else "registered"


_DSH_BEGIN, _DSH_END = "# >>> kompas-mcp (kompas-mcp connect dsh) >>>", "# <<< kompas-mcp <<<"
_DSH_BLOCK = re.compile(r"(?ms)^" + re.escape(_DSH_BEGIN) + r".*?^" + re.escape(_DSH_END) + r"[ \t]*\n?")
DSH_TOOL_TIMEOUT_MS = 660_000      # material_pick waits up to 600 s for the user; dsh's default is 60 s


def _yq(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"         # YAML single-quoted: backslashes stay literal


def dsh_row(value: dict[str, Any]) -> str:
    """The insert row of the @deepseek-ai/dsh-mcp-client plugin (fields from its README) as YAML text."""
    env = "".join(f"\n          {k}: {_yq(v)}" for k, v in value["env"].items())
    return (f"- insert:\n"
            f"    - id: mcp-{NAME}\n"
            f"      name: '@deepseek-ai/dsh-mcp-client'\n"
            f"      config:\n"
            f"        serverName: {NAME}\n"
            f"        transport: stdio\n"
            f"        command: {_yq(value['command'])}\n"
            f"        args: [{', '.join(_yq(a) for a in value['args'])}]\n"
            f"        env:{env}\n"
            f"        toolCallTimeoutMs: {DSH_TOOL_TIMEOUT_MS}\n"
            f"        startupTimeoutMs: 60000\n")


def _dsh_set(path: Path, value: dict[str, Any] | None) -> str:
    """The row lives between our marker comments, so it is replaced or removed without parsing the user's YAML.
    A patch file is a YAML LIST of operations: appending one more list item keeps it valid; a file whose top level
    is not a list is not touched (the user gets the block)."""
    text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    had = bool(_DSH_BLOCK.search(text))
    rest = _DSH_BLOCK.sub("", text).rstrip("\n")
    if value is None and not had:
        return "not registered"
    first = next((ln for ln in rest.splitlines() if ln.strip() and not ln.lstrip().startswith("#")), "")
    if value is not None and first and not first.startswith("- ") and first.strip() != "[]":
        raise ValueError(f"{path} is not a YAML list of patch operations: add the block from "
                         "`kompas-mcp connect --print dsh`")
    if rest.strip() == "[]":
        rest = ""
    if value is not None:
        rest = (rest + "\n" if rest else "") + f"{_DSH_BEGIN}\n{dsh_row(value)}{_DSH_END}"
    _write(path, rest + "\n" if rest else "")
    return "removed" if value is None else "registered"


def _run(*cmd: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(cmd), capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=120, check=False)


def _claude_code(exe: Path, value: dict[str, Any] | None) -> str:
    if exe.name.lower() == ".claude.json":          # no CLI (the desktop app): user scope in the file itself
        bak = backup_of(exe)
        fresh = not bak.exists()
        res = _json_set(exe, "mcpServers", None if value is None else {"type": "stdio", **value})
        # ~/.claude.json also holds the account, every project's state and other servers' env (API keys): a full
        # copy must not outlive the write. Kept only if the file does not read back as written (sec bab12a3)
        data = _read_json(exe)
        servers = (data or {}).get("mcpServers") or {}
        if fresh and bak.exists() and data is not None and ((NAME in servers) == (value is not None)):
            bak.unlink()
        return res
    _run(str(exe), "mcp", "remove", NAME, "-s", "user")
    if value is None:
        return "removed"
    env = [x for k, v in value["env"].items() for x in ("-e", f"{k}={v}")]
    r = _run(str(exe), "mcp", "add", NAME, "-s", "user", *env, "--", value["command"], *value["args"])
    if r.returncode != 0:
        raise RuntimeError(f"claude mcp add failed: {(r.stderr or r.stdout).strip()[:300]}")
    return "registered"


def status(c: Client) -> str:
    path = c.find()
    if path is None:
        return "not found"
    if c.kind == "claude-code":                     # user-scope servers live in ~/.claude.json (perf 62bfcab: no
        data = _read_json(_home() / ".claude.json")  # 1-3 s `claude mcp get` start per listing)
        servers = (data or {}).get("mcpServers")
        return "registered" if isinstance(servers, dict) and NAME in servers else "found"
    if c.kind == "codex":
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        return "registered" if _TOML_SECTION.search(text) else "found"
    if c.kind == "dsh":
        text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
        return "registered" if _DSH_BLOCK.search(text) else "found"
    data = _read_json(path)
    if data is None:
        return "found (config is not plain JSON)"
    servers = data.get("servers" if c.kind == "vscode" else "mcpServers")
    return "registered" if isinstance(servers, dict) and NAME in servers else "found"


def connect(c: Client, value: dict[str, Any]) -> str:
    path = c.find()
    if path is None:
        raise LookupError(f"{c.title} is not found on this computer")
    if c.kind == "claude-code":
        return _claude_code(path, value)
    if c.kind == "codex":
        return _codex_set(path, value)
    if c.kind == "dsh":
        return _dsh_set(path, value)
    if c.kind == "vscode":
        return _json_set(path, "servers", {"type": "stdio", **value})
    return _json_set(path, "mcpServers", value)


def disconnect(c: Client) -> str:
    path = c.find()
    if path is None:
        return "not found"
    if c.kind == "claude-code":
        return _claude_code(path, None)
    if c.kind == "codex":
        return _codex_set(path, None)
    if c.kind == "dsh":
        return _dsh_set(path, None)
    return _json_set(path, "servers" if c.kind == "vscode" else "mcpServers", None)


# ------------------------------------------------------------------------------------------------------ CLI
def _args(argv: list[str]) -> tuple[list[str], dict[str, str], set[str]]:
    pos, opts, flags = [], {}, set()
    it = iter(argv)
    for a in it:
        if a in ("--roots", "--profile", "--command", "--dsh-profile"):
            opts[a[2:]] = next(it, "")
        elif a.startswith("--"):
            flags.add(a[2:])
        else:
            pos.append(a)
    return pos, opts, flags


def main(argv: list[str], remove: bool = False) -> int:
    pos, opts, flags = _args(argv)
    if "help" in flags or "h" in flags:
        print(__doc__)
        return 0
    profile = opts.get("profile") or None
    if profile not in (None, "standard", "read-only"):
        print("--profile: standard | read-only", file=sys.stderr)
        return 2
    try:
        value = entry(opts.get("roots") or default_roots(), profile, opts.get("command") or None)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    if opts.get("dsh-profile"):
        os.environ["KOMPAS_MCP_DSH_PROFILE"] = opts["dsh-profile"]
    if "print" in flags and pos == ["dsh"]:
        print(dsh_row(value), end="")
        return 0
    if "print" in flags:
        block = {"mcpServers": {NAME: value}}
        try:
            print(json.dumps(block, ensure_ascii=False, indent=2))
        except UnicodeEncodeError:                  # piped stdout in an ANSI code page: \u escapes are valid JSON
            print(json.dumps(block, indent=2))
        return 0
    unknown = [p for p in pos if p not in CLIENTS]
    if unknown:
        print(f"unknown client {unknown[0]!r}; known: {', '.join(CLIENTS)}", file=sys.stderr)
        return 2
    targets = [CLIENTS[p] for p in pos] or ([c for c in CLIENTS.values() if c.find()] if "all" in flags else [])
    if not targets:                                 # list
        if "list" in flags:                         # machine-readable for install.ps1: id<TAB>status<TAB>title
            for c in CLIENTS.values():
                print(f"{c.id}\t{status(c)}\t{c.title}")
            return 0
        print("MCP clients on this computer (kompas-mcp connect <id>):")
        for c in CLIENTS.values():
            print(f"  {c.id:15} {status(c):12} {c.title}" + (f"  - {c.note}" if c.note else ""))
        print("Any other MCP client: kompas-mcp connect --print  (JSON block for its settings)")
        return 0
    rc = 0
    for c in targets:
        try:
            res = disconnect(c) if remove else connect(c, value)
            path = c.find()                         # for Claude Code without the CLI: ~/.claude.json (its backup
            bak = backup_of(path) if path is not None else None   # is reported and removed too, perf a487c0a)
            if c.kind == "claude-code":             # a copy of ~/.claude.json left by an older version, also when
                bak = backup_of(_home() / ".claude.json")          # the CLI has appeared since (sec bab12a3)
            note = ""
            if bak is not None and bak.exists():
                # the backup may hold other servers' API keys (security audit 0.6.0): say where it is, remove it
                # on `disconnect --remove-backups`
                if remove and "remove-backups" in flags:
                    bak.unlink()
                    note = " (backup of its config deleted)"
                else:
                    note = f" (backup of its config: {bak})"
            print(f"{c.id}: {res}" + ("" if remove else " - restart the client") + note)
        except (OSError, ValueError, LookupError, RuntimeError, subprocess.SubprocessError) as e:  # noqa: PERF203
            print(f"{c.id}: FAILED {e}", file=sys.stderr)
            rc = 1
    return rc
