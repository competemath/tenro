#!/usr/bin/env python3
"""curate.py - Unified Tengai distillation (no Atlas split), I4/I5 extension transformation, bridge detection, and Negative Math extraction.

Implements the locked unified promotion pipeline:
  1. `distill_unified`: deduplicates statements by `isnad` id (`0%` duplicates), excludes benchmark/contest problem leaks (`I8`),
     scores statements by dependency PageRank * cross-library tawatur * cross-cone bridge centrality, and enforces Gate 1's
     `<= 4:1` public fact-to-noun ratio per cone (keeping overflow `_aux` helpers as unindexed `private_closure` kernel support).
  2. `transform_ext_rows`: enforces `I5` (`"red": "irreducible"` on promoted Noun definitions) and `I4` (converting non-core
     global `"inst"` rows into topic-scoped `"sinst"` rows under `["Tengai", <Topic>]`).
  3. `expand_api_roots`: appends defining equation theorems (`_eq_1..N`) and structure literal helpers (`.mk._flat_ctor`, `._default`)
     so `{ field := val }` notation and controlled API rewriting survive `@[irreducible]` sealing.
  4. `extract_negative_seeds`: converts `Probes.lean` `cx-sweep` `rejected` findings into structured `Tengai.Negative` sharpness records.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CONTEST_RE = re.compile(
    r"(?:^|[._])(?:imo_\d{4}|putnam_\d{4}|usamo_\d{4}|minif2f|proofnet|amc\d*_\d{4}|aime_\d{4})(?:[._]|$)",
    re.I,
)
API_EQ_RE = re.compile(r"^(.+)\._eq_\d+$")
FLAT_CTOR_RE = re.compile(r"^(.+)\.mk\._flat_ctor$")
DEFAULT_FIELD_RE = re.compile(r"^(.+)\._default$")


def is_contest_problem(name: str, module: str = "") -> bool:
    return bool(CONTEST_RE.search(name) or CONTEST_RE.search(module))


def pagerank(graph: dict[str, list[str]], damping: float = 0.85, iterations: int = 20) -> dict[str, float]:
    """Citation centrality: if A's proof depends on B (`B in graph[A]`), A votes for B."""
    nodes = sorted(set(graph) | {d for deps in graph.values() for d in deps})
    if not nodes:
        return {}
    n = len(nodes)
    score = {u: 1.0 / n for u in nodes}
    for _ in range(iterations):
        base = (1.0 - damping) / n
        nxt = {u: base for u in nodes}
        dangling = 0.0
        for u in nodes:
            deps = [d for d in graph.get(u, []) if d in score and d != u]
            if not deps:
                dangling += score[u]
            else:
                share = damping * score[u] / len(deps)
                for d in deps:
                    nxt[d] += share
        if dangling:
            add = damping * dangling / n
            for u in nodes:
                nxt[u] += add
        score = nxt
    return score


def detect_bridge_candidates(
    topic_of_id: dict[str, str],
    graph: dict[str, list[str]],
) -> dict[str, list[str]]:
    """Return `statement_id -> sorted distinct external topics` for statements bridging >= 2 disjoint topics."""
    bridges: dict[str, list[str]] = {}
    for sid, deps in graph.items():
        own = topic_of_id.get(sid)
        touched = {topic_of_id[d] for d in deps if d in topic_of_id}
        if own:
            touched.add(own)
        if len(touched) >= 2:
            bridges[sid] = sorted(touched)
    return bridges


def distill_unified(
    candidates: list[dict],
    nouns_by_topic: dict[str, int],
    graph: dict[str, list[str]],
    max_ratio: float = 4.0,
) -> dict:
    """Distill raw candidates (`{id, name, module, topic, library}`) into public vs. private-closure sets (`0%` duplicates, `<= max_ratio`)."""
    pr = pagerank(graph)
    by_id: dict[str, list[dict]] = {}
    excluded_contest: list[str] = []
    for row in candidates:
        if is_contest_problem(row["name"], row.get("module", "")):
            excluded_contest.append(row["name"])
            continue
        by_id.setdefault(row["id"], []).append(row)

    topic_of_id: dict[str, str] = {}
    canonical_of_id: dict[str, dict] = {}
    libs_of_id: dict[str, set[str]] = {}
    for sid, group in sorted(by_id.items()):
        # Prefer standard snake_case names without `_aux` / private suffixes (Mathlib-compatible tie-break)
        winner = min(
            group,
            key=lambda r: (
                "_aux" in r["name"].lower(),
                not r["name"].split(".")[-1][:1].islower(),
                len(r["name"]),
                r["name"],
            ),
        )
        canonical_of_id[sid] = winner
        topic_of_id[sid] = winner["topic"]
        libs_of_id[sid] = {r.get("library", "") for r in group if r.get("library")}

    bridges = detect_bridge_candidates(topic_of_id, graph)
    by_topic: dict[str, list[tuple[float, str]]] = {}
    for sid, winner in canonical_of_id.items():
        tawatur_mult = max(1, len(libs_of_id[sid]))
        bridge_mult = 1.5 if sid in bridges else 1.0
        sc = pr.get(sid, 1e-6) * tawatur_mult * bridge_mult
        by_topic.setdefault(winner["topic"], []).append((sc, sid))

    public: list[dict] = []
    private_closure: list[dict] = []
    for topic, items in sorted(by_topic.items()):
        items.sort(key=lambda pair: (-pair[0], pair[1]))
        noun_count = max(1, nouns_by_topic.get(topic, 1))
        cap = int(noun_count * max_ratio)
        for rank, (sc, sid) in enumerate(items):
            entry = {
                **canonical_of_id[sid],
                "score": round(sc, 8),
                "cross_library_count": len(libs_of_id[sid]),
                "bridges_topics": bridges.get(sid, []),
            }
            if rank < cap:
                public.append({**entry, "visibility": "public"})
            else:
                private_closure.append({**entry, "visibility": "private_closure"})

    return {
        "public": public,
        "private_closure": private_closure,
        "excluded_contest": sorted(set(excluded_contest)),
        "duplicate_theorems_collapsed": sum(len(g) - 1 for g in by_id.values()),
        "bridge_count": len(bridges),
    }


def transform_ext_rows(
    rows: list[dict],
    topic_of_const: dict[str, str],
    noun_defs: set[str],
    keep_global_instances: set[str] | None = None,
) -> list[dict]:
    """Enforce `I5` (`irreducible` on Noun definitions) and `I4` (demote global `inst` to topic-scoped `sinst`)."""
    keep_global = keep_global_instances or set()
    out: list[dict] = []
    for r in rows:
        row = json.loads(json.dumps(r))
        full = ".".join(str(c) for c in row.get("n", []))
        if full in noun_defs and not row.get("class") and "proj" not in row and "inst" not in row and "sinst" not in row:
            row["red"] = "irreducible"
        if "inst" in row and full not in keep_global:
            inst = row.pop("inst")
            topic = topic_of_const.get(full, "Core")
            ns = ["Tengai", *topic.split(".")]
            scoped_entry = {"ns": ns, "prio": inst.get("prio", 1000)}
            if "keys" in inst:
                scoped_entry["keys"] = inst["keys"]
            if "synth" in inst:
                scoped_entry["synth"] = inst["synth"]
            existing = list(row.get("sinst", []))
            if not any(e.get("ns") == ns for e in existing):
                existing.append(scoped_entry)
            row["sinst"] = existing
        out.append(row)
    return out


def expand_api_roots(promoted_roots: set[str], all_available_constants: list[str]) -> list[str]:
    """Include defining equation lemmas (`_eq_k`) and structure literal helpers (`.mk._flat_ctor`, `._default`) for promoted Nouns."""
    extra: set[str] = set()
    for c in all_available_constants:
        for rx in (API_EQ_RE, FLAT_CTOR_RE):
            m = rx.match(c)
            if m and m.group(1) in promoted_roots:
                extra.add(c)
        m_def = DEFAULT_FIELD_RE.match(c)
        if m_def:
            parent = m_def.group(1).rsplit(".", 1)[0]
            if parent in promoted_roots:
                extra.add(c)
    return sorted(promoted_roots | extra)


def consolidate_by_tawatur(
    candidates: list[dict],
    landmark_routes: list[dict],
    budget: int,
    max_routes: int = 3,
) -> dict:
    """Consolidate a large candidate pool into a compact Tengai Core of size `budget` by Tawatur (not raw popularity).

    Preserves (1) `gold_pillar` (3/3) and `verified_tawatur` (2/3) landmark route footprints, (2) cross-topic bridges,
    and (3) non-silo core vocabulary APIs before filling any remaining slots by citation count.
    """
    by_id = {c["id"]: c for c in candidates}
    selected: list[str] = []
    seen: set[str] = set()

    def take(tid: str) -> None:
        if tid in by_id and tid not in seen and len(selected) < budget:
            seen.add(tid)
            selected.append(tid)

    ranked_landmarks = sorted(
        landmark_routes,
        key=lambda lm: (-min(max_routes, int(lm.get("route_count", 1))), str(lm.get("id", ""))),
    )
    for lm in ranked_landmarks:
        if int(lm.get("route_count", 1)) >= 2:
            take(lm["id"])
            for dep in lm.get("union_footprint", []):
                take(dep)

    for c in sorted(candidates, key=lambda x: (-int(x.get("cites", 0)), str(x["id"]))):
        if c.get("bridge"):
            take(c["id"])

    for c in sorted(candidates, key=lambda x: (bool(x.get("silo", False)), -int(x.get("cites", 0)), str(x["id"]))):
        take(c["id"])

    return {
        "budget": budget,
        "selected_count": len(selected),
        "selected_ids": selected,
        "dropped_count": max(0, len(candidates) - len(selected)),
    }


def extract_negative_seeds(cx_sweep_lines: list[str]) -> list[dict]:
    """Parse `Probes.lean` `cx-sweep` `rejected<TAB>theorem<TAB>hyp_index<TAB>values` lines into Negative-Math sharpness records."""
    seeds: list[dict] = []
    for ln in cx_sweep_lines:
        cols = ln.rstrip("\n").split("\t")
        if len(cols) >= 4 and cols[0] == "rejected":
            thm, idx_s, vals = cols[1], cols[2], cols[3]
            seeds.append(
                {
                    "source_theorem": thm,
                    "dropped_hypothesis_index": int(idx_s),
                    "witness": vals,
                    "sharpness": f"Hypothesis #{idx_s} of {thm} is sharp; dropping it fails at {vals}.",
                }
            )
    return seeds


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ng = sub.add_parser("negative-seeds")
    ng.add_argument("cx_sweep", type=Path)
    ng.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    seeds = extract_negative_seeds(a.cx_sweep.read_text(encoding="utf-8").splitlines())
    a.out.write_text("".join(json.dumps(s, sort_keys=True) + "\n" for s in seeds), encoding="utf-8")
    print(json.dumps({"negative_seeds": len(seeds)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
