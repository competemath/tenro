#!/usr/bin/env python3
"""provenance.py - Scalable append-only NDJSON provenance ledger (`ledger/provenance.jsonl`) in Tenro.

Tengai carries zero per-theorem upstream Tengoku links so its core stays self-contained and timeless.
All `tengai_id -> upstream source` lineage lives here in Tenro as one-JSON-object-per-line NDJSON,
scaling cleanly to hundreds of thousands of theorems without nested-JSON merge conflicts.

  provenance.py check [--ledger ledger/provenance.jsonl]
  provenance.py lookup <tengai_id> [--ledger ledger/provenance.jsonl]
  provenance.py record --id ID --name NAME --module MOD --source SRC [--source SRC ...] [--ledger ledger/provenance.jsonl]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ID_RE = re.compile(r"[a-z0-9]{1,8}\.\d+h\d+v\.s\d+\.[0-9a-f]{12}")
DEFAULT_LEDGER = Path(__file__).resolve().parents[2] / "ledger" / "provenance.jsonl"


def load_ledger(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows: list[dict] = []
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError as exc:
            raise ValueError(f"{path}:{idx}: invalid JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError(f"{path}:{idx}: expected JSON object")
        rows.append(obj)
    return rows


def check_ledger(path: Path) -> list[str]:
    problems: list[str] = []
    if not path.is_file():
        return [f"provenance: {path} does not exist"]
    seen: set[str] = set()
    prev_id = ""
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            problems.append(f"provenance:{idx}: blank line not allowed in NDJSON ledger")
            continue
        try:
            rec = json.loads(line)
        except ValueError as exc:
            problems.append(f"provenance:{idx}: invalid JSON ({exc})")
            continue
        if not isinstance(rec, dict):
            problems.append(f"provenance:{idx}: record must be a JSON object")
            continue
        tid = rec.get("tengai_id")
        if not isinstance(tid, str) or not ID_RE.fullmatch(tid):
            problems.append(f"provenance:{idx}: invalid tengai_id {tid!r}")
            continue
        if tid in seen:
            problems.append(f"provenance:{idx}: duplicate tengai_id {tid}")
        seen.add(tid)
        if prev_id and tid < prev_id:
            problems.append(f"provenance:{idx}: ledger not sorted by tengai_id ({tid} < {prev_id})")
        prev_id = tid
        for key in ("tengai_name", "tengai_module"):
            if not isinstance(rec.get(key), str) or not rec[key].strip():
                problems.append(f"provenance:{idx}: missing or empty {key}")
        sources = rec.get("sources")
        if not isinstance(sources, list) or not sources or not all(isinstance(s, str) and s.strip() for s in sources):
            problems.append(f"provenance:{idx}: sources must be a non-empty list of non-empty strings")
    return problems


def upsert_record(
    path: Path,
    tengai_id: str,
    tengai_name: str,
    tengai_module: str,
    sources: list[str],
    tengoku_release: str = "",
) -> dict:
    if not ID_RE.fullmatch(tengai_id):
        raise ValueError(f"invalid tengai_id: {tengai_id!r}")
    if not sources or not all(isinstance(s, str) and s.strip() for s in sources):
        raise ValueError("sources must be a non-empty list of strings")
    rows = {r["tengai_id"]: r for r in load_ledger(path)}
    entry: dict = {
        "tengai_id": tengai_id,
        "tengai_name": tengai_name,
        "tengai_module": tengai_module,
        "sources": list(dict.fromkeys(s.strip() for s in sources)),
    }
    if tengoku_release:
        entry["tengoku_release"] = tengoku_release
    rows[tengai_id] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = [json.dumps(rows[k], sort_keys=True, separators=(",", ":")) for k in sorted(rows)]
    path.write_text("\n".join(ordered) + "\n", encoding="utf-8")
    return entry


def lookup_record(path: Path, tengai_id: str) -> dict | None:
    for row in load_ledger(path):
        if row.get("tengai_id") == tengai_id:
            return row
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    ck = sub.add_parser("check", help="Validate provenance NDJSON ledger")
    ck.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)

    lk = sub.add_parser("lookup", help="Look up upstream lineage for one Tengai statement id")
    lk.add_argument("tengai_id")
    lk.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)

    rc = sub.add_parser("record", help="Insert or update one Tengai statement lineage record")
    rc.add_argument("--id", dest="tengai_id", required=True)
    rc.add_argument("--name", dest="tengai_name", required=True)
    rc.add_argument("--module", dest="tengai_module", required=True)
    rc.add_argument("--release", dest="tengoku_release", default="")
    rc.add_argument("--source", dest="sources", action="append", required=True)
    rc.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)

    a = ap.parse_args(argv)
    if a.cmd == "check":
        probs = check_ledger(a.ledger)
        for p in probs:
            print(p)
        print(f"provenance: {len(probs)} problem(s)" if probs else "provenance: ok")
        return 1 if probs else 0
    if a.cmd == "lookup":
        rec = lookup_record(a.ledger, a.tengai_id)
        if rec is None:
            print(f"provenance: not found: {a.tengai_id}", file=sys.stderr)
            return 1
        print(json.dumps(rec, indent=2, sort_keys=True))
        return 0
    if a.cmd == "record":
        entry = upsert_record(a.ledger, a.tengai_id, a.tengai_name, a.tengai_module, a.sources, a.tengoku_release)
        print(json.dumps(entry, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
