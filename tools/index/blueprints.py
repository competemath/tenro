#!/usr/bin/env python3
"""blueprints.py - Mine recurring multi-step cross-cone Proof Blueprints (`blueprints.jsonl`) from verified proof dependency graphs.

Instead of returning only flat isolated lemmas, `blueprints.py` inspects verified proof dependency DAGs (`graph.jsonl` +
`shape_of_id` + `cone_of_id`) and extracts recurring ordered decomposition skeletons (`target_shape -> [move_shapes]`
and `cones_bridged`), completely name-blind. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path


def mine_blueprints(
    shape_of_id: dict[str, str],
    cone_of_id: dict[str, str],
    graph: dict[str, list[str]],
    min_moves: int = 2,
) -> list[dict]:
    """Group verified proof dependency footprints by `(target_shape, move_shapes, cones_bridged)` and rank by support & cross-cone reach."""
    by_target: dict[str, Counter[tuple[tuple[str, ...], tuple[str, ...]]]] = {}
    for sid, deps in graph.items():
        t_shape = shape_of_id.get(sid)
        if not t_shape:
            continue
        dep_shapes = tuple(sorted({shape_of_id[d] for d in deps if d in shape_of_id and shape_of_id[d] != t_shape}))
        if len(dep_shapes) < min_moves:
            continue
        cones = {cone_of_id[d] for d in deps if d in cone_of_id}
        if sid in cone_of_id:
            cones.add(cone_of_id[sid])
        cones_tup = tuple(sorted(cones))
        by_target.setdefault(t_shape, Counter())[(dep_shapes, cones_tup)] += 1

    out: list[dict] = []
    for t_shape, counts in sorted(by_target.items()):
        ranked = sorted(
            counts.items(),
            key=lambda kv: (-kv[1], -len(kv[0][1]), kv[0][0]),
        )
        for (move_shapes, cones_tup), support in ranked[:3]:
            out.append(
                {
                    "target_shape": t_shape,
                    "move_shapes": list(move_shapes),
                    "cones_bridged": list(cones_tup),
                    "cross_cone": len(cones_tup) >= 2,
                    "support": support,
                }
            )
    return out


def lookup_blueprints(blueprints: list[dict], target_shape: str) -> list[dict]:
    return [b for b in blueprints if b["target_shape"] == target_shape]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--records", type=Path, required=True, help="JSONL of {id, shape, cone, deps: [id]}")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    rows = [json.loads(ln) for ln in a.records.read_text(encoding="utf-8").splitlines() if ln.strip()]
    shape_of = {r["id"]: r["shape"] for r in rows}
    cone_of = {r["id"]: r["cone"] for r in rows}
    graph = {r["id"]: list(r.get("deps", [])) for r in rows}
    mined = mine_blueprints(shape_of, cone_of, graph)
    a.out.write_text("".join(json.dumps(b, sort_keys=True) + "\n" for b in mined), encoding="utf-8")
    print(json.dumps({"blueprints": len(mined)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
