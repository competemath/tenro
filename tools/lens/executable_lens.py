#!/usr/bin/env python3
"""executable_lens.py - Kernel-checkable proof bridges (`bridges.ndjson`) and zero-bloat RL trajectory call lenses (`calls.jsonl`).

Extends `tools/lens/lens.py` (`ADR-0003`) from statement-id maps to:
  1. `bridges.ndjson` records consumed by `tengai-lens-check` (`defeq`, `strengthen`, `equiv`, `split` with residual `R`),
     including automatic `I2` canonicalisation bridges and unused-hypothesis strengthening bridges;
  2. Off-`.olean` RL dataset forward-rolling (`calls.jsonl`): rewrites historical Lean proof transcripts on CPU across
     composed library evolutions (renames, argument permutations, dropped redundant hypothesis arguments) without
     retaining legacy aliases inside `Tengai` `.olean`s and without corrupting comments or string literals.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scramble"))
from scramble import split_code  # noqa: E402

IDENT_RE = re.compile(r"(?<![A-Za-z0-9_'.])([A-Za-z_][A-Za-z0-9_']*(?:\.[A-Za-z_][A-Za-z0-9_']*)*)(?![A-Za-z0-9_'])")


def make_defeq_bridge(old_name: str, new_name: str) -> dict:
    return {"kind": "defeq", "old": old_name.split("."), "new": new_name.split(".")}


def make_strengthen_bridge(old_name: str, new_name: str, total_binders: int, dropped_indices: list[int]) -> dict:
    """Build a `strengthen` bridge `New -> Old` when `new_name` drops the unused hypotheses at `dropped_indices`."""
    dropped = set(dropped_indices)
    if not dropped or any(i < 0 or i >= total_binders for i in dropped):
        raise ValueError(f"invalid dropped_indices {dropped_indices} for {total_binders} binders")
    params = [f"_x{i}" if i in dropped else f"x{i}" for i in range(total_binders)]
    kept = [f"x{i}" for i in range(total_binders) if i not in dropped]
    app = "hnew" if not kept else f"hnew {' '.join(kept)}"
    fwd = f"fun hnew {' '.join(params)} => {app}"
    return {
        "kind": "strengthen",
        "old": old_name.split("."),
        "new": new_name.split("."),
        "fwd": fwd,
        "dropped_indices": sorted(dropped),
    }


def make_equiv_bridge(old_name: str, new_name: str, fwd: str, bwd: str) -> dict:
    return {"kind": "equiv", "old": old_name.split("."), "new": new_name.split("."), "fwd": fwd, "bwd": bwd}


def make_split_bridge(old_name: str, new_name: str, residual_name: str, fwd: str, bwd: str) -> dict:
    return {
        "kind": "split",
        "old": old_name.split("."),
        "new": new_name.split("."),
        "residual": residual_name.split("."),
        "fwd": fwd,
        "bwd": bwd,
    }


def make_call_lens(v_from: str, v_to: str, rules: dict[str, dict]) -> dict:
    """`rules`: `old_name -> {"new_name": str, "arg_order": list[int] | None}` (`arg_order` selects/permutes explicit args)."""
    clean: dict[str, dict] = {}
    for old, spec in sorted(rules.items()):
        new_name = str(spec["new_name"])
        order = spec.get("arg_order")
        if old == new_name and order is None:
            continue
        clean[old] = {"new_name": new_name, "arg_order": list(order) if order is not None else None}
    return {"from": v_from, "to": v_to, "rules": clean}


def compose_call_lenses(first: dict, second: dict) -> dict:
    """Compose `v0 -> v1` with `v1 -> v2`, including argument permutations and hypothesis drops."""
    if first["to"] != second["from"]:
        raise ValueError(f"cannot compose call lens {first['from']}->{first['to']} with {second['from']}->{second['to']}")
    r1, r2 = first["rules"], second["rules"]
    merged: dict[str, dict] = {}
    for old, s1 in r1.items():
        mid = s1["new_name"]
        ord1 = s1.get("arg_order")
        if mid in r2:
            s2 = r2[mid]
            ord2 = s2.get("arg_order")
            if ord1 is None:
                comb_ord = ord2
            elif ord2 is None:
                comb_ord = ord1
            else:
                comb_ord = [ord1[i] for i in ord2]
            merged[old] = {"new_name": s2["new_name"], "arg_order": comb_ord}
        else:
            merged[old] = dict(s1)
    for mid, s2 in r2.items():
        if mid not in {v["new_name"] for v in r1.values()} and mid not in merged:
            merged[mid] = dict(s2)
    return make_call_lens(first["from"], second["to"], merged)


def _parse_atomic_args(text: str, pos: int, count: int) -> tuple[list[str], int] | None:
    """Parse `count` whitespace-separated atomic or parenthesised Lean arguments starting at `pos` on the same line."""
    args: list[str] = []
    cur = pos
    n = len(text)
    for _ in range(count):
        while cur < n and text[cur] in (" ", "\t"):
            cur += 1
        if cur >= n or text[cur] in ("\n", "\r", ",", ";", ")", "]", "}", ":"):
            return None
        if text[cur] == "(":
            depth = 1
            start = cur
            cur += 1
            while cur < n and depth > 0:
                if text[cur] == "(":
                    depth += 1
                elif text[cur] == ")":
                    depth -= 1
                cur += 1
            if depth != 0:
                return None
            args.append(text[start:cur])
        else:
            start = cur
            while cur < n and not text[cur].isspace() and text[cur] not in (",", ";", ")", "]", "}"):
                cur += 1
            tok = text[start:cur]
            if tok in (":=", "=>", "with", "where", "by", "in", "then", "else"):
                return None
            args.append(tok)
    return args, cur


def _rewrite_code_chunk(chunk: str, rules: dict[str, dict]) -> tuple[str, int]:
    out: list[str] = []
    idx = 0
    rewrites = 0
    while idx < len(chunk):
        m = IDENT_RE.search(chunk, idx)
        if not m:
            out.append(chunk[idx:])
            break
        out.append(chunk[idx : m.start()])
        ident = m.group(1)
        spec = rules.get(ident)
        if spec is None:
            out.append(ident)
            idx = m.end()
            continue
        order = spec.get("arg_order")
        if order is None:
            out.append(spec["new_name"])
            rewrites += 1
            idx = m.end()
            continue
        arity = (max(order) + 1) if order else 0
        parsed = _parse_atomic_args(chunk, m.end(), arity) if arity > 0 else ([], m.end())
        if parsed is None:
            out.append(spec["new_name"])
            rewrites += 1
            idx = m.end()
            continue
        args, end_pos = parsed
        selected = [args[i] for i in order]
        out.append(spec["new_name"] + ("" if not selected else " " + " ".join(selected)))
        rewrites += 1
        idx = end_pos
    return "".join(out), rewrites


def roll_proof_text(lean_source: str, call_lens: dict) -> tuple[str, int]:
    """Roll a Lean proof file forward through `call_lens`, preserving comments, docstrings, and string literals byte-for-byte."""
    rules = call_lens.get("rules", {})
    if not rules:
        return lean_source, 0
    pieces: list[str] = []
    total = 0
    for is_code, piece in split_code(lean_source):
        if is_code is True:
            new_piece, k = _rewrite_code_chunk(piece, rules)
            pieces.append(new_piece)
            total += k
        else:
            pieces.append(piece)
    return "".join(pieces), total


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    rl = sub.add_parser("roll")
    rl.add_argument("source", type=Path)
    rl.add_argument("--calls", type=Path, required=True)
    rl.add_argument("--out", type=Path, required=True)

    cp = sub.add_parser("compose-calls")
    cp.add_argument("first", type=Path)
    cp.add_argument("second", type=Path)
    cp.add_argument("--out", type=Path, required=True)

    a = ap.parse_args(argv)
    if a.cmd == "compose-calls":
        c = compose_call_lenses(
            json.loads(a.first.read_text(encoding="utf-8")),
            json.loads(a.second.read_text(encoding="utf-8")),
        )
        a.out.write_text(json.dumps(c, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({"rules": len(c["rules"])}, sort_keys=True))
        return 0
    rolled, count = roll_proof_text(
        a.source.read_text(encoding="utf-8"),
        json.loads(a.calls.read_text(encoding="utf-8")),
    )
    a.out.write_text(rolled, encoding="utf-8")
    print(json.dumps({"rewrites": count}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
