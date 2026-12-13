"""Security policy (PLAN §9) and path guard (PLAN §4).

Priority: HKLM\\Software\\Policies\\kompas-mcp  >  %ProgramData%\\kompas-mcp\\policy.json (trusted only if
owned by Administrators/SYSTEM and not writable by others)  >  env/client config (may only NARROW).
Without a trusted machine policy ("unmanaged") the power profile, allow_python and dialog_policy=dismiss
are unavailable: an agent that can edit .mcp.json must not be able to grant itself code execution.
"""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .errors import Code, KompasMcpError

PROFILES = ("read-only", "standard", "power")
POLICY_KEY = r"Software\Policies\kompas-mcp"
TOOLSETS = ("mechanics", "electric")   # plan 10-И §10 (Р20): electric is a separate, opt-in tool set


@dataclass(frozen=True)
class Policy:
    status: str = "unmanaged"  # managed | unmanaged | untrusted
    source: str = "none"
    roots: tuple[str, ...] = ()
    managed_pdm_dirs: tuple[str, ...] = ()
    profile: str = "standard"
    toolsets: tuple[str, ...] = ("mechanics",)
    enterprise: bool = False
    allow_python: bool = False
    dialog_policy: str = "report"  # report | dismiss
    redact: bool = False
    allow_screenshot: bool = True
    require_human_confirm: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def managed(self) -> bool:
        return self.status == "managed"

    def summary(self) -> dict[str, Any]:
        return {"status": self.status, "source": self.source, "profile": self.profile,
                "toolsets": list(self.toolsets),
                "enterprise": self.enterprise, "roots": list(self.roots),
                "managed_pdm_dirs": list(self.managed_pdm_dirs), "allow_python": self.allow_python,
                "dialog_policy": self.dialog_policy, "redact": self.redact,
                "allow_screenshot": self.allow_screenshot,
                "require_human_confirm": self.require_human_confirm, "notes": list(self.notes)}


# --------------------------------------------------------------------------------------------- sources
def _read_hklm() -> dict[str, Any] | None:
    try:
        import winreg
    except ImportError:
        return None
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, POLICY_KEY)
    except OSError:
        return None
    out: dict[str, Any] = {}
    with key:
        i = 0
        while True:
            try:
                name, value, _typ = winreg.EnumValue(key, i)
            except OSError:
                break
            out[name] = value
            i += 1
    return out


def _programdata_file() -> Path:
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "kompas-mcp" / "policy.json"


_TRUSTED_SIDS = {"S-1-5-32-544", "S-1-5-18", "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"}
_WRITE_MASK = (0x0002 | 0x0004 | 0x0040 | 0x00010000 | 0x00040000 | 0x00080000 | 0x40000000 | 0x10000000)
# FILE_WRITE_DATA|FILE_APPEND_DATA|FILE_DELETE_CHILD|DELETE|WRITE_DAC|WRITE_OWNER|GENERIC_WRITE|GENERIC_ALL


def _acl_is_trusted(path: Path) -> tuple[bool, str]:
    """Owner must be Administrators/SYSTEM; no non-admin trustee may write. Returns (ok, reason)."""
    import win32security

    info = win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION
    sd = win32security.GetFileSecurity(str(path), info)
    owner = win32security.ConvertSidToStringSid(sd.GetSecurityDescriptorOwner())
    if owner not in _TRUSTED_SIDS:
        return False, f"owner of {path} is {owner}, not Administrators/SYSTEM"
    dacl = sd.GetSecurityDescriptorDacl()
    if dacl is None:
        return False, f"{path} has a NULL DACL (everyone may write)"
    for i in range(dacl.GetAceCount()):
        (ace_type, ace_flags), mask, sid = dacl.GetAce(i)
        if ace_type != 0:  # ACCESS_ALLOWED_ACE_TYPE only
            continue
        if ace_flags & 0x08:  # INHERIT_ONLY_ACE: does not apply to this object
            continue
        sid_s = win32security.ConvertSidToStringSid(sid)
        if sid_s in _TRUSTED_SIDS:
            continue
        if mask & _WRITE_MASK:
            return False, f"{sid_s} may write {path}"
    return True, ""


def _as_list(v: Any) -> tuple[str, ...]:
    if v is None:
        return ()
    if isinstance(v, str):
        return tuple(p for p in v.split(os.pathsep) if p.strip())
    return tuple(str(p) for p in v if str(p).strip())


def _as_bool(v: Any, default: bool) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v != 0
    return str(v).strip().lower() in ("1", "true", "yes", "on")


# --------------------------------------------------------------------------------------------- load
def load_policy(env: Mapping[str, str] | None = None,
                hklm_reader: Callable[[], dict[str, Any] | None] = _read_hklm,
                policy_file: Path | None = None,
                acl_checker: Callable[[Path], tuple[bool, str]] = _acl_is_trusted) -> Policy:
    env = os.environ if env is None else env
    policy_file = policy_file or _programdata_file()
    notes: list[str] = []
    machine: dict[str, Any] | None = None
    status, source = "unmanaged", "none"

    reg = hklm_reader()
    if reg:
        machine, status, source = reg, "managed", f"HKLM\\{POLICY_KEY}"
    elif policy_file.is_file():
        ok_dir, why_dir = acl_checker(policy_file.parent)
        ok_file, why_file = acl_checker(policy_file) if ok_dir else (False, "")
        if ok_dir and ok_file:
            try:
                machine = json.loads(policy_file.read_text(encoding="utf-8"))
                status, source = "managed", str(policy_file)
            except (OSError, ValueError) as e:
                status, source = "untrusted", str(policy_file)
                notes.append(f"policy file unreadable: {e}")
        else:
            status, source = "untrusted", str(policy_file)
            notes.append(f"policy file ignored: {why_dir or why_file}")

    p = Policy(status=status, source=source)
    if machine:
        p = replace(
            p,
            roots=_as_list(machine.get("roots")),
            managed_pdm_dirs=_as_list(machine.get("managed_pdm_dirs")),
            profile=str(machine.get("profile", "standard")),
            enterprise=_as_bool(machine.get("enterprise"), False),
            allow_python=_as_bool(machine.get("allow_python"), False),
            dialog_policy=str(machine.get("dialog_policy", "report")),
            redact=_as_bool(machine.get("redact"), False),
            allow_screenshot=_as_bool(machine.get("allow_screenshot"), True),
            require_human_confirm=_as_bool(machine.get("require_human_confirm"), False),
        )

    # ---- env / client config: may only narrow
    env_roots = _as_list(env.get("KOMPAS_MCP_ROOTS"))
    if env_roots:
        if p.roots:
            kept = tuple(r for r in env_roots if any(_is_within(r, base) for base in p.roots))
            if len(kept) != len(env_roots):
                notes.append("some KOMPAS_MCP_ROOTS are outside machine-policy roots and were ignored")
            p = replace(p, roots=kept)
        else:
            p = replace(p, roots=env_roots)
    env_pdm = _as_list(env.get("KOMPAS_MCP_MANAGED_PDM_DIRS"))
    if env_pdm:
        p = replace(p, managed_pdm_dirs=tuple(dict.fromkeys(p.managed_pdm_dirs + env_pdm)))
    env_profile = env.get("KOMPAS_MCP_PROFILE")
    if env_profile:
        if env_profile not in PROFILES:
            notes.append(f"unknown KOMPAS_MCP_PROFILE={env_profile!r} ignored")
        elif PROFILES.index(env_profile) <= PROFILES.index(p.profile):
            p = replace(p, profile=env_profile)
        else:
            notes.append(f"KOMPAS_MCP_PROFILE={env_profile} cannot widen policy profile {p.profile}")
    # a comma-separated list is what people write; os.pathsep (the separator of this file's other settings) works too
    env_toolsets = tuple(x.strip() for part in _as_list(env.get("KOMPAS_MCP_TOOLSETS"))
                         for x in part.replace(",", os.pathsep).split(os.pathsep) if x.strip())
    if env_toolsets:
        unknown = [x for x in env_toolsets if x not in TOOLSETS]
        if unknown:
            notes.append(f"unknown KOMPAS_MCP_TOOLSETS={unknown} ignored (known: {', '.join(TOOLSETS)})")
        # mechanics is always on; electric is an addition (plan 10-И §10, Р20)
        p = replace(p, toolsets=tuple(dict.fromkeys(("mechanics", *[x for x in env_toolsets if x in TOOLSETS]))))
    if _as_bool(env.get("KOMPAS_MCP_ENTERPRISE"), False):
        p = replace(p, enterprise=True)
    if _as_bool(env.get("KOMPAS_MCP_REDACT"), False):
        p = replace(p, redact=True)
    if not _as_bool(env.get("KOMPAS_MCP_ALLOW_SCREENSHOT"), True):
        p = replace(p, allow_screenshot=False)
    if _as_bool(env.get("KOMPAS_MCP_REQUIRE_CONFIRM"), False):
        p = replace(p, require_human_confirm=True)
    if env.get("KOMPAS_MCP_ALLOW_PYTHON") and not p.managed:
        notes.append("KOMPAS_MCP_ALLOW_PYTHON ignored: code execution can only be enabled by machine policy")

    # ---- invariants
    if p.profile not in PROFILES:
        notes.append(f"unknown profile {p.profile!r}; using standard")
        p = replace(p, profile="standard")
    if p.profile == "read-only" and "electric" in p.toolsets:
        p = replace(p, toolsets=("mechanics",))
        notes.append("read-only: the electric tool set is off (its ECAD tools change documents)")
    if not p.managed:
        if p.profile == "power":
            p = replace(p, profile="standard")
        p = replace(p, allow_python=False, dialog_policy="report")
        notes.append("unmanaged: no protection against self-elevation via client config; "
                     "power profile, allow_python and dialog dismissal are disabled (two fixed answers stay, each "
                     "said in the call's warnings: «Да» to «Перестроить чертеж?», «Нет» to a specification's "
                     "«Открыть сборку?» — pass 66 F-B12)")
    if p.enterprise:
        p = replace(p, redact=True, allow_screenshot=False, require_human_confirm=True,
                    profile="standard" if p.profile == "power" else p.profile, allow_python=False)
    if p.profile != "power":
        p = replace(p, allow_python=False)
    return replace(p, notes=tuple(notes))


# --------------------------------------------------------------------------------------------- paths
_DEVICE_RE = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.I)


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(p))


def _is_within(path: str, base: str) -> bool:
    try:
        return os.path.commonpath([_norm(path), _norm(base)]) == _norm(base)
    except ValueError:  # different drives / UNC vs local
        return False


def check_path(path: str, policy: Policy, *, write: bool) -> Path:
    """Validate a user/model-supplied path against policy. Returns the resolved path."""
    def deny(msg: str, code: Code = Code.PATH_DENIED) -> KompasMcpError:
        return KompasMcpError(code, msg, hint="use an absolute path inside the allowed roots: "
                              + ", ".join(policy.roots or ["<none configured>"]))

    if not path or not isinstance(path, str):
        raise deny("empty path")
    if path.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./")):
        raise deny(f"device/extended paths are not allowed: {path!r}")
    if not os.path.isabs(path) or not (re.match(r"^[A-Za-z]:[\\/]", path) or path.startswith(("\\\\", "//"))):
        raise deny(f"path must be absolute: {path!r}")
    if ":" in path[2:]:
        raise deny(f"alternate data streams are not allowed: {path!r}")
    parts = re.split(r"[\\/]+", path)
    for part in parts[1:]:
        if part in ("..", "."):
            raise deny(f"relative components are not allowed: {path!r}")
        if part and (part.endswith((" ", ".")) or _DEVICE_RE.match(part)):
            raise deny(f"invalid path component {part!r}")
    if not policy.roots:
        raise deny("no allowed roots are configured (KOMPAS_MCP_ROOTS or machine policy)")

    if path.startswith(("\\\\", "//")):
        # security audit 3086633: a UNC path is judged by its TEXT before the file system is touched — exists() /
        # realpath() on \host\share go out to the network (SMB, the user's NTLM hash) and only then the refusal
        # came. Allowed only inside a root that is itself a UNC path
        norm = os.path.normpath(path)
        if not any(r.startswith(("\\\\", "//")) and _is_within(norm, os.path.normpath(r)) for r in policy.roots):
            raise deny(f"{path!r} is outside the allowed roots (a network path)")
    p = Path(path)
    # Resolve junctions/symlinks/subst of the existing part (realpath uses GetFinalPathNameByHandle).
    probe = p if p.exists() else p.parent
    real = Path(os.path.realpath(probe))
    if probe is not p:
        real = real / p.name
    if not any(_is_within(str(real), os.path.realpath(r)) for r in policy.roots):
        raise deny(f"{real} is outside the allowed roots")
    if write:
        if any(_is_within(str(real), os.path.realpath(d)) for d in policy.managed_pdm_dirs):
            raise deny(f"{real} is inside a PDM-managed directory (read-only for the agent)",
                       Code.READ_ONLY_MANAGED)
        if real.exists() and not (real.stat().st_mode & stat.S_IWRITE):
            raise deny(f"{real} is read-only (checked in to PDM?)", Code.READ_ONLY_MANAGED)
    return real
