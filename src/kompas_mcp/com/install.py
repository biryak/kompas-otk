"""Locate a KOMPAS-3D installation and its type libraries without starting KOMPAS."""

from __future__ import annotations

import hashlib
import winreg
from dataclasses import dataclass
from pathlib import Path

PROGID_7 = "KOMPAS.Application.7"

# File names inside <install>\Bin. Keys are our logical names.
TLB_FILES = {
    "api7": "kAPI7.tlb",
    "api5": "kAPI5.tlb",
    "const": "ksConstants.tlb",
    "const3d": "ksConstants3D.tlb",
}


@dataclass(frozen=True)
class KompasInstall:
    exe: Path
    bin_dir: Path
    tlbs: dict[str, Path]

    def tlb_fingerprint(self) -> str:
        """sha256 over all type libraries (order-stable). Used as the gen_py cache key."""
        h = hashlib.sha256()
        for key in sorted(self.tlbs):
            h.update(key.encode())
            h.update(self.tlbs[key].read_bytes())
        return h.hexdigest()


def _read_default(root: int, sub: str) -> str:
    with winreg.OpenKey(root, sub) as k:
        return winreg.QueryValueEx(k, "")[0]


def find_install(progid: str = PROGID_7) -> KompasInstall:
    """Resolve ProgID -> CLSID -> LocalServer32 -> exe; TLBs live next to the exe."""
    clsid = _read_default(winreg.HKEY_CLASSES_ROOT, rf"{progid}\CLSID")
    server = _read_default(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\LocalServer32")
    exe = Path(server.strip().strip('"').split('" ')[0].split(" /")[0])
    bin_dir = exe.parent
    tlbs = {k: bin_dir / name for k, name in TLB_FILES.items()}
    missing = [str(p) for p in tlbs.values() if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"KOMPAS type libraries not found: {missing}")
    return KompasInstall(exe=exe, bin_dir=bin_dir, tlbs=tlbs)
