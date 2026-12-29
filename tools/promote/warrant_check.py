#!/usr/bin/env python3
"""warrant_check.py - independent kernel verification via OCaml WARRANT (competemath/warrant, format 3.2.0+).

  warrant_check.py EXPORT.ndjson --warrant WARRANT_BIN --out-report REPORT.json [--mode strict|statements]

Replaces legacy `nanoda` (capped at lean4export format 3.1 / Lean v4.34.0-rc2) as the default independent
Lean 4 kernel checker on Lean v4.37+. Standard library only.

- `--mode strict` (default, for proof exports such as Tengai Core): enforces `--allow-axioms` as the JSON array
  `["propext", "Classical.choice", "Quot.sound"]` and requires exit 0 (`verdict == "accepted"`).
- `--mode statements` (for Ring-2 statements snapshots where theorem statements stand as axioms of their type):
  first runs a negative control with `--allow-axioms ["propext", "Classical.choice", "Quot.sound"]` and requires
  WARRANT to refuse (`unpermitted axiom`), proving the control is live; then checks every definition, inductive
  type and Lean core declaration without `--allow-axioms` and writes `REPORT.json`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

STANDARD_AXIOMS = ("propext", "Classical.choice", "Quot.sound")
WARRANT_COMMIT = "82ae0cf9ef9b69c9593f41317562badf52bb2832"  # pragma: allowlist secret


def run_warrant(
    export_ndjson: Path,
    warrant_bin: Path,
    out_report: Path,
    mode: str = "strict",
) -> dict:
    if not export_ndjson.is_file():
        raise SystemExit(f"warrant_check: export {export_ndjson} does not exist")
    if not warrant_bin.is_file():
        raise SystemExit(f"warrant_check: warrant binary {warrant_bin} does not exist")
    out_report.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td:
        allow_json = Path(td) / "allowed_axioms.json"
        allow_json.write_text(json.dumps(list(STANDARD_AXIOMS)) + "\n", encoding="utf-8")

        if mode == "statements":
            ctrl_rep = Path(td) / "control_report.json"
            ctrl = subprocess.run(
                [str(warrant_bin), "--allow-axioms", str(allow_json), "--report", str(ctrl_rep), str(export_ndjson)],
                capture_output=True,
                text=True,
                check=False,
            )
            if ctrl.returncode == 0:
                raise SystemExit(
                    "warrant_check: negative control passed unexpectedly (found no statement axioms outside the standard three)"
                )
            combined_err = (ctrl.stdout + ctrl.stderr).lower()
            if "axiom" not in combined_err:
                raise SystemExit(f"warrant_check: negative control stopped for a non-axiom reason (rc={ctrl.returncode}): {ctrl.stderr}")
            cmd = [str(warrant_bin), "--report", str(out_report), str(export_ndjson)]
        else:
            cmd = [str(warrant_bin), "--allow-axioms", str(allow_json), "--report", str(out_report), str(export_ndjson)]

        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            raise SystemExit(f"warrant_check: WARRANT rejected export (rc={res.returncode}):\n{res.stdout}\n{res.stderr}")
        if not out_report.is_file():
            raise SystemExit(f"warrant_check: WARRANT exited 0 without writing {out_report}")
        rep = json.loads(out_report.read_text(encoding="utf-8"))
        if rep.get("verdict") != "accepted":
            raise SystemExit(f"warrant_check: unexpected verdict {rep.get('verdict')!r}")
        if mode == "strict":
            declared = set(rep.get("axioms_declared") or [])
            extra = sorted(declared - set(STANDARD_AXIOMS))
            if extra:
                raise SystemExit(f"warrant_check: unpermitted axioms in report: {extra}")
        return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export", type=Path)
    ap.add_argument("--warrant", required=True, type=Path)
    ap.add_argument("--out-report", required=True, type=Path)
    ap.add_argument("--mode", choices=("strict", "statements"), default="strict")
    a = ap.parse_args(argv)
    rep = run_warrant(a.export, a.warrant, a.out_report, a.mode)
    print(json.dumps({"mode": a.mode, "warrant_commit": WARRANT_COMMIT, **rep}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
