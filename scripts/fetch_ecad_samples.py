"""Downloads public ECAD samples used to check the readers: a REAL KiCad BOM export and a REAL IDF pair (.emn/.emp).

Sources (fetched, not vendored: the repo keeps no third-party files):
  * https://github.com/Nitrokey/nitrokey-pro-hardware — «cryptostick-pro», a KiCad project; its `idf/`
    folder holds the IDFv3 pair produced by KiCad's IDF exporter, `fabrication/v3|v6/BOM.csv` the BOM exports of
    the fabrication runs.
    Licence: hardware CC BY 3.0 / CC BY-SA 3.0 (attribution below), so the files stay on this machine, not in git.
  * https://github.com/KiCad/kicad-source-mirror `demos/pic_programmer` — a real KiCad board+schematic, handy to build
    another BOM/IDF with KiCad itself when it is installed.

Usage: uv run python scripts/fetch_ecad_samples.py [--dir <folder>] [--demo]
Exit codes: 0 all files present, 1 something could not be fetched (a URL or the network).
"""
from __future__ import annotations

import argparse
import pathlib
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request

RAW = "https://raw.githubusercontent.com"
FILES = {
    "nitrokey-kicad/cryptostick-pro.emn": f"{RAW}/Nitrokey/nitrokey-pro-hardware/master/idf/cryptostick-pro.emn",
    "nitrokey-kicad/cryptostick-pro.emp": f"{RAW}/Nitrokey/nitrokey-pro-hardware/master/idf/cryptostick-pro.emp",
    "nitrokey-kicad/README.md": f"{RAW}/Nitrokey/nitrokey-pro-hardware/master/idf/README.md",
    "nitrokey-kicad/BOM_v6.csv": f"{RAW}/Nitrokey/nitrokey-pro-hardware/master/fabrication/v6/BOM.csv",
    "nitrokey-kicad/BOM_v3.csv": f"{RAW}/Nitrokey/nitrokey-pro-hardware/master/fabrication/v3/BOM.csv",
}
DEMO = {
    "kicad-demo/pic_programmer.kicad_pcb":
        f"{RAW}/KiCad/kicad-source-mirror/master/demos/pic_programmer/pic_programmer.kicad_pcb",
    "kicad-demo/pic_programmer.kicad_sch":
        f"{RAW}/KiCad/kicad-source-mirror/master/demos/pic_programmer/pic_programmer.kicad_sch",
}
NOTE = """ECAD samples for kompas-mcp (downloaded, not part of the repository)
  nitrokey-kicad/ — Nitrokey pro-hardware: a KiCad project's IDFv3 export (.emn/.emp) and the BOM exports of two
  fabrication runs. Licence: CC BY 3.0 / CC BY-SA 3.0, (c) Nitrokey / the board's authors,
  https://github.com/Nitrokey/nitrokey-pro-hardware
  kicad-demo/ — KiCad source demos, (c) the KiCad developers, GPL/CC BY-SA as the demo states; used only locally to
  make a BOM or an IDF with an installed KiCad.
Nothing here is redistributed with the server: the folder is a local test input.
"""


def fetch(url: str, target: pathlib.Path) -> bool:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(url, timeout=60, context=ssl.create_default_context()) as r:
            target.write_bytes(r.read())
        return True
    except (urllib.error.URLError, ssl.SSLError, TimeoutError, OSError) as e:
        # Windows here answers CRYPT_E_NO_REVOCATION_CHECK to a strict TLS stack (no CRL on the network): curl with
        # --ssl-no-revoke is the same download without that check. The URL is HTTPS and public; the check is the only
        # skipped step.
        curl = shutil.which("curl")
        if curl:
            r = subprocess.run([curl, "-sS", "--ssl-no-revoke", "-L", "--max-time", "90", url, "-o", str(target)],
                               capture_output=True, text=True)
            if r.returncode == 0 and target.is_file() and target.stat().st_size > 0:
                return True
            print(f"  FAILED {url}: {e}", file=sys.stderr)
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", default=str(pathlib.Path(__file__).resolve().parents[1] / ".gt-tmp" / "ecad-samples"))
    ap.add_argument("--demo", action="store_true", help="also the KiCad demo board+schematic")
    args = ap.parse_args(argv)
    out = pathlib.Path(args.dir)
    out.mkdir(parents=True, exist_ok=True)
    todo = {**FILES, **(DEMO if args.demo else {})}
    ok = 0
    for rel, url in todo.items():
        target = out / rel
        good = target.is_file() and target.stat().st_size > 0 or fetch(url, target)
        ok += bool(good)
        print(("  ok  " if good else "  FAIL") + f" {target} ({target.stat().st_size if good else 0} B)")
    (out / "SOURCE.txt").write_text(NOTE, encoding="utf-8")
    print(f"{ok}/{len(todo)} files in {out}")
    return 0 if ok == len(todo) else 1


if __name__ == "__main__":
    raise SystemExit(main())
