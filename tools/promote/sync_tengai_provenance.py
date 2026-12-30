#!/usr/bin/env python3
"""sync_tengai_provenance.py - sync and merge Tengai pillar lineage into Tenro's append-only NDJSON ledger.

  sync_tengai_provenance.py sync --tengai-data ../tengai/data --out ledger/tengai_heavyweight_provenance.jsonl
  sync_tengai_provenance.py merge --src ledger/tengai_heavyweight_provenance.jsonl --into ledger/provenance.jsonl
  sync_tengai_provenance.py check ledger/tengai_heavyweight_provenance.jsonl

Keeps per-theorem upstream provenance strictly out of Tengai (`data/*.json` stays timeless and self-contained)
while tracking every Tengai pillar's Tenro/Tengoku/specialist lineage in sorted NDJSON without merge conflicts.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ID_RE = re.compile(r"[a-z0-9]{1,8}\.\d+h\d+v\.s\d+\.[0-9a-f]{12}")

BASELINE_SEVEN = frozenset(
    {
        "cop.0h1v.s6.a1b2c3d4e506",
        "eq.0h1v.s6.a1b2c3d4e503",
        "eq.0h1v.s7.a1b2c3d4e505",
        "ex.0h1v.s8.a1b2c3d4e501",
        "le.0h4v.s12.a1b2c3d4e507",
        "ne.1h2v.s10.a1b2c3d4e502",
        "s4.2h2v.s9.a1b2c3d4e504",
    }
)

TOPIC_SOURCE_MAP = {
    "Algebra": ["Tengoku v2.0.0 mathlib-algebra (canonical Init distillation)", "competemath/tengai Cone:Algebra"],
    "Arithmetic": ["Tengoku v2.0.0 mathlib-numbertheory (canonical Init distillation)", "competemath/tengai Cone:Arithmetic"],
    "Bounds": ["Tengoku v2.0.0 mathlib-analysis/convex (canonical Init distillation)", "competemath/tengai Cone:Bounds"],
    "Combinatorics": ["Tengoku v2.0.0 mathlib-combinatorics (canonical Init distillation)", "competemath/tengai Cone:Combinatorics"],
    "Geometry": ["competemath/tengai SpecialistCone:Geometry (SO(3)/SE(3) integer kinematics)"],
    "Physics": ["competemath/tengai SpecialistCone:Physics (Symplectic/Minkowski/Maxwell exact invariants)"],
    "Robotics": ["competemath/tengai SpecialistCone:Robotics (Surgical RCM/CBF/Teleoperation passivity)"],
}


def validate_rows(rows: list[dict]) -> list[str]:
    problems: list[str] = []
    seen: set[str] = set()
    prev = ""
    for idx, rec in enumerate(rows, start=1):
        tid = rec.get("tengai_id")
        if not isinstance(tid, str) or not ID_RE.fullmatch(tid):
            problems.append(f"row {idx}: invalid tengai_id {tid!r}")
            continue
        if tid in seen:
            problems.append(f"row {idx}: duplicate tengai_id {tid}")
        seen.add(tid)
        if prev and tid < prev:
            problems.append(f"row {idx}: unsorted tengai_id ({tid} < {prev})")
        prev = tid
        for k in ("tengai_name", "tengai_module"):
            if not isinstance(rec.get(k), str) or not rec[k].strip():
                problems.append(f"row {idx}: missing {k}")
        srcs = rec.get("sources")
        if not isinstance(srcs, list) or not srcs or not all(isinstance(x, str) and x.strip() for x in srcs):
            problems.append(f"row {idx}: invalid sources")
    return problems


def read_ndjson(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out: list[dict] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            out.append(json.loads(ln))
    return out


def write_ndjson(path: Path, rows: list[dict]) -> None:
    rows_sorted = sorted(rows, key=lambda r: r["tengai_id"])
    problems = validate_rows(rows_sorted)
    if problems:
        raise SystemExit("sync_tengai_provenance:\n  - " + "\n  - ".join(problems))
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows_sorted)
    path.write_text(body, encoding="utf-8")


def sync_from_tengai(tengai_data: Path, out_ledger: Path, skip_baseline: bool = True) -> int:
    by_id: dict[str, dict] = {r["tengai_id"]: r for r in read_ndjson(out_ledger)}
    for p in sorted(tengai_data.glob("*.json")):
        if skip_baseline and p.stem in BASELINE_SEVEN:
            continue
        rec = json.loads(p.read_text(encoding="utf-8"))
        tid = rec["id"]
        topic = rec.get("topic", "")
        sources = list(TOPIC_SOURCE_MAP.get(topic, ["competemath/tengai"]))
        row: dict = {
            "sources": sources,
            "tengai_id": tid,
            "tengai_module": rec["module"],
            "tengai_name": rec["name"],
        }
        if topic in ("Algebra", "Arithmetic", "Bounds", "Combinatorics"):
            row["tengoku_release"] = "v2.0.0"
        by_id[tid] = row
    write_ndjson(out_ledger, list(by_id.values()))
    return len(by_id)


def merge_ledgers(src: Path, into: Path) -> int:
    by_id: dict[str, dict] = {r["tengai_id"]: r for r in read_ndjson(into)}
    for r in read_ndjson(src):
        by_id.setdefault(r["tengai_id"], r)
    write_ndjson(into, list(by_id.values()))
    return len(by_id)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_sync = sub.add_parser("sync")
    p_sync.add_argument("--tengai-data", required=True, type=Path)
    p_sync.add_argument("--out", required=True, type=Path)
    p_merge = sub.add_parser("merge")
    p_merge.add_argument("--src", required=True, type=Path)
    p_merge.add_argument("--into", required=True, type=Path)
    p_chk = sub.add_parser("check")
    p_chk.add_argument("ledger", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "sync":
        n = sync_from_tengai(a.tengai_data, a.out)
        print(json.dumps({"records": n, "out": str(a.out)}, sort_keys=True))
    elif a.cmd == "merge":
        n = merge_ledgers(a.src, a.into)
        print(json.dumps({"into": str(a.into), "records": n}, sort_keys=True))
    else:
        if not a.ledger.is_file():
            print(f"sync_tengai_provenance: {a.ledger} does not exist", file=sys.stderr)
            return 1
        raw_lines = a.ledger.read_text(encoding="utf-8").splitlines()
        if any(not ln.strip() for ln in raw_lines):
            print("sync_tengai_provenance: blank line in ledger", file=sys.stderr)
            return 1
        rows = [json.loads(ln) for ln in raw_lines]
        problems = validate_rows(rows)
        if problems:
            print("sync_tengai_provenance:\n  - " + "\n  - ".join(problems), file=sys.stderr)
            return 1
        print(json.dumps({"ok": True, "records": len(rows)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
