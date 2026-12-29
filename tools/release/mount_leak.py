#!/usr/bin/env python3
"""mount_leak.py - verify and mount a Ring-2 TengaiData layered snapshot for Leak XI / XII / XIV.

  mount_leak.py SNAPSHOT.tar[.zst|.gz] --into DIR [--sha256 H] [--topic LIBRARY ...] [--theorem NAME ...] [--shell]

Unpacks and verifies every `.olean`, retrieval index and licence file in `SNAPSHOT` against `manifest.json`
(`tools/release/pack.py`), computes the minimal topic/foundation `import` set (`tools/release/use.py`) when
topics or theorems are requested, and prints the `TENGAI_SNAPSHOT_DIR` / `TENGAI_EXTRA_IMPORTS` configuration
consumed directly by `competemath/leak-xi`, `competemath/leak-xii` and `competemath/leak-xiv`.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import pack as P  # noqa: E402
import use as U  # noqa: E402


def mount_snapshot(
    snapshot: Path,
    into: Path,
    sha256: str | None = None,
    topics: list[str] | None = None,
    theorems: list[str] | None = None,
) -> dict:
    verified = P.verify(snapshot, into, sha256)
    snap_dir = Path(verified["into"])
    imports: list[str] = []
    constants_loaded = 0
    loads: list[str] = []
    if topics or theorems:
        planned = U.plan(snap_dir, theorems or [], topics or [])
        imports = planned["imports"]
        loads = planned["loads"]
        constants_loaded = planned["constants_loaded"]
    return {
        "snapshot_dir": str(snap_dir),
        "lean_path_entry": verified["lean_path"],
        "modules_available": len(verified["modules"]),
        "imports": imports,
        "loads": loads,
        "constants_loaded": constants_loaded,
        "env": {
            "TENGAI_SNAPSHOT_DIR": str(snap_dir),
            "TENGAI_EXTRA_IMPORTS": ",".join(imports),
        },
        "checks": verified["checks"],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("snapshot", type=Path)
    ap.add_argument("--into", required=True, type=Path)
    ap.add_argument("--sha256")
    ap.add_argument("--topic", action="append", default=[])
    ap.add_argument("--theorem", action="append", default=[])
    ap.add_argument("--shell", action="store_true", help="print POSIX `export VAR=...` lines instead of JSON")
    a = ap.parse_args(argv)
    out = mount_snapshot(a.snapshot, a.into, a.sha256, a.topic, a.theorem)
    if a.shell:
        for k, v in sorted(out["env"].items()):
            print(f"export {k}={shlex.quote(v)}")
    else:
        print(json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
