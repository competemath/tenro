#!/usr/bin/env python3
"""synth_intent.py - 100%-coverage zero-identifier mathematical intent synthesis & compact int8 dense vector storage.

Fixes the 16.3% docstring coverage bottleneck in `tools/index/intent.py`:
  1. For every statement (`id`), combines cleaned human prose tokens (when present) with deterministic, identifier-free
     mathematical concept prose synthesized from operator/quantifier/domain structure (`<` -> strict order inequality,
     `%` / `∣` -> modular divisibility remainder, `∀ ... ∃` -> universal existence witness, etc.).
  2. Audits that ZERO declared identifier tokens leak into the generated prose/index (preserving Gate 2 `< 5%` scramble drop).
  3. Provides a standard-library quantized `int8` vector packager & cosine searcher (`embed.int8.bin` + `embed-meta.json`)
     for dense embeddings computed on GPU (e.g. Google Colab).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import intent as bm25_intent  # noqa: E402

CONCEPT_LEXICON: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"<|lt", re.I), "strict order inequality smaller bound"),
    (re.compile(r"≤|<=|le", re.I), "order inequality upper lower bound monotone"),
    (re.compile(r"≠|!=|ne", re.I), "disequality distinct unequal"),
    (re.compile(r"%|mod", re.I), "modular arithmetic remainder congruence residue"),
    (re.compile(r"∣|dvd", re.I), "divisibility factor multiple quotient"),
    (re.compile(r"prime", re.I), "prime arithmetic irreducible factor"),
    (re.compile(r"sq|square|\^\s*2", re.I), "square quadratic power"),
    (re.compile(r"involution", re.I), "involution self inverse symmetry"),
    (re.compile(r"fixed", re.I), "fixed point invariant stationary"),
    (re.compile(r"biject|equiv|iso", re.I), "bijection equivalence isomorphism one to one correspondence"),
    (re.compile(r"inject", re.I), "injective distinct image embedding"),
    (re.compile(r"surject", re.I), "surjective onto image covering"),
    (re.compile(r"list|finset|array|set", re.I), "finite collection membership cardinality subset"),
    (re.compile(r"length|card", re.I), "cardinality size count length"),
    (re.compile(r"parity|%\s*2|even|odd", re.I), "parity even odd modulo two"),
    (re.compile(r"sum|\+", re.I), "addition sum additive combination"),
    (re.compile(r"prod|\*", re.I), "multiplication product multiplicative factor"),
    (re.compile(r"continuous|topology|open|compact", re.I), "continuous topological space open compact"),
    (re.compile(r"measure|integral|probab", re.I), "measure integration probability expectation"),
    (re.compile(r"∃|exists", re.I), "existence witness construction"),
    (re.compile(r"∀|->", re.I), "universal implication condition"),
    (re.compile(r"↔|<->", re.I), "logical equivalence necessary sufficient characterization"),
    (re.compile(r"¬|not|false", re.I), "negation impossibility refutation contradiction"),
]


def forbidden_identifier_stems(declared_names: set[str]) -> set[str]:
    """Identifier tokens specific to multi-part/snake/camel declared names that must never appear in a name-blind index."""
    banned: set[str] = set()
    for full in declared_names:
        last = full.split(".")[-1].lower()
        if "_" in last and len(last) >= 3:
            banned.add(bm25_intent.stem(last.replace("_", "")))
        # Exact full dotted lowercase collapse
        collapsed = re.sub(r"[^a-z]", "", full.lower())
        if len(collapsed) >= 6:
            banned.add(bm25_intent.stem(collapsed))
    return banned


def synthesize_prose(signature_hint: str, human_docstring: str = "", banned_stems: set[str] | None = None) -> str:
    """Produce non-empty, strictly identifier-free mathematical intent prose for a statement."""
    banned = banned_stems or set()
    chunks: list[str] = []
    if human_docstring:
        clean_human = [t for t in bm25_intent.tokens(human_docstring) if t not in banned]
        if clean_human:
            chunks.append(" ".join(clean_human))
    for rx, phrase in CONCEPT_LEXICON:
        if rx.search(signature_hint):
            chunks.append(phrase)
    if not chunks:
        chunks.append("mathematical proposition relation property equality implication")
    raw = " ".join(chunks)
    safe_tokens = [t for t in bm25_intent.tokens(raw) if t not in banned]
    if not safe_tokens:
        safe_tokens = ["mathematical", "proposition", "relation"]
    return " ".join(safe_tokens)


def build_full_coverage_intent(
    statements: list[dict],
    declared_names: set[str],
) -> dict:
    """`statements`: list of `{"id": str, "signature": str, "docstring": str (optional)}`. Guarantees 100% document coverage."""
    banned = forbidden_identifier_stems(declared_names)
    synthetic_docs: list[tuple[str, str]] = []
    id_of: dict[str, str] = {}
    for i, row in enumerate(statements):
        key = f"__stmt_{i}"
        sid = row["id"]
        id_of[key] = sid
        prose = synthesize_prose(row.get("signature", ""), row.get("docstring", ""), banned)
        synthetic_docs.append((key, prose))
    built = bm25_intent.build(synthetic_docs, id_of)
    indexed_tokens = {entry["token"] for entry in built["index"]}
    leaked = sorted(indexed_tokens & banned)
    if leaked:
        raise ValueError(f"identifier leakage in synthesized intent index: {leaked[:5]}")
    unique_ids = {r["id"] for r in statements}
    built["stats"]["total_statements"] = len(unique_ids)
    built["stats"]["coverage_pct"] = round(100.0 * built["stats"]["documents"] / max(1, len(unique_ids)), 2)
    return built


def write_int8_embeddings(out_dir: Path, ids: list[str], vectors: list[list[float]]) -> dict:
    """Quantize L2-normalized float vectors to symmetric `int8` (`[-127, 127]`) for compact zero-dependency cosine retrieval."""
    if len(ids) != len(vectors) or (vectors and len({len(v) for v in vectors}) != 1):
        raise ValueError("ids and vectors must align with uniform dimension")
    dim = len(vectors[0]) if vectors else 0
    out_dir.mkdir(parents=True, exist_ok=True)
    buf = bytearray()
    for vec in vectors:
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        q = [max(-127, min(127, round(127.0 * (x / norm)))) for x in vec]
        buf.extend(struct.pack(f"<{dim}b", *q))
    bin_path = out_dir / "embed.int8.bin"
    bin_path.write_bytes(bytes(buf))
    meta = {
        "count": len(ids),
        "dim": dim,
        "ids": ids,
        "sha256": hashlib.sha256(bytes(buf)).hexdigest(),
    }
    (out_dir / "embed-meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return meta


def search_int8_embeddings(out_dir: Path, query_vec: list[float], k: int = 10) -> list[tuple[str, float]]:
    meta = json.loads((out_dir / "embed-meta.json").read_text(encoding="utf-8"))
    count, dim, ids = int(meta["count"]), int(meta["dim"]), meta["ids"]
    if count == 0 or len(query_vec) != dim:
        return []
    qnorm = math.sqrt(sum(x * x for x in query_vec)) or 1.0
    qn = [x / qnorm for x in query_vec]
    raw = (out_dir / "embed.int8.bin").read_bytes()
    scored: list[tuple[str, float]] = []
    fmt = f"<{dim}b"
    stride = dim
    for i in range(count):
        row = struct.unpack_from(fmt, raw, i * stride)
        rnorm = math.sqrt(sum(v * v for v in row)) or 1.0
        cos = sum(a * b for a, b in zip(qn, row, strict=False)) / rnorm
        scored.append((ids[i], round(cos, 6)))
    scored.sort(key=lambda p: (-p[1], p[0]))
    return scored[:k]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--statements", type=Path, required=True, help="JSONL of {id, signature, docstring?}")
    ap.add_argument("--names", type=Path, required=True, help="File of declared names (one per line)")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    stmts = [json.loads(ln) for ln in a.statements.read_text(encoding="utf-8").splitlines() if ln.strip()]
    names = {ln.strip() for ln in a.names.read_text(encoding="utf-8").splitlines() if ln.strip()}
    built = build_full_coverage_intent(stmts, names)
    stats = bm25_intent.write(a.out, built)
    stats["coverage_pct"] = built["stats"]["coverage_pct"]
    (a.out / "intent-stats.json").write_text(json.dumps(stats, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(stats, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
