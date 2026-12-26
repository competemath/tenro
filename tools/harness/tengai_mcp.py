#!/usr/bin/env python3
"""tengai_mcp.py - Standard-library JSON-RPC 2.0 MCP server for Tengai proving agents.

Exposes four deterministic, name-blind-first tools over an index bundle directory:
  1. `tengai_search`            : 4-signal hybrid ranking (`shape` + 100%-coverage `intent` BM25 + optional `int8` vectors + `graph` PageRank)
  2. `tengai_blueprint`         : multi-step cross-cone Proof Blueprint lookup (`blueprints.jsonl`)
  3. `tengai_falsify`           : instant Negative-Math counterexample & sharpness check (`negative.jsonl`)
  4. `tengai_verify_submission` : frozen-prefix & escape tamper gate (`tamper.py`, Gate 4: 0% undetected tampering)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS_DIR / "index"))
sys.path.insert(0, str(TOOLS_DIR / "promote"))
sys.path.insert(0, str(TOOLS_DIR / "harness"))
import blueprints as bp_mod  # noqa: E402
import curate  # noqa: E402
import intent as bm25_intent  # noqa: E402
import synth_intent  # noqa: E402
import tamper  # noqa: E402


class TengaiWorkspace:
    def __init__(self, index_dir: Path) -> None:
        self.index_dir = index_dir
        self.shapes: dict[str, list[str]] = {}
        if (index_dir / "shape.jsonl").is_file():
            for ln in (index_dir / "shape.jsonl").read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    r = json.loads(ln)
                    self.shapes[r["shape"]] = list(r["ids"])
        self.graph: dict[str, list[str]] = {}
        if (index_dir / "graph.jsonl").is_file():
            for ln in (index_dir / "graph.jsonl").read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    r = json.loads(ln)
                    self.graph[r["id"]] = list(r["deps"])
        self.pr = curate.pagerank(self.graph)
        self.bm25_idx, self.bm25_docs = ({}, [])
        if (index_dir / "intent.jsonl").is_file() and (index_dir / "docs.jsonl").is_file():
            self.bm25_idx, self.bm25_docs = bm25_intent.load(index_dir)
        self.has_int8 = (index_dir / "embed.int8.bin").is_file() and (index_dir / "embed-meta.json").is_file()
        self.blueprints: list[dict] = []
        if (index_dir / "blueprints.jsonl").is_file():
            self.blueprints = [
                json.loads(ln) for ln in (index_dir / "blueprints.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()
            ]
        self.negative: list[dict] = []
        if (index_dir / "negative.jsonl").is_file():
            self.negative = [json.loads(ln) for ln in (index_dir / "negative.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]

    def search(
        self,
        query: str = "",
        shape: str = "",
        query_vector: list[float] | None = None,
        k: int = 10,
    ) -> list[dict]:
        scores: dict[str, float] = {}
        if shape and shape in self.shapes:
            for sid in self.shapes[shape]:
                scores[sid] = scores.get(sid, 0.0) + 3.0
        if query and self.bm25_docs:
            hits = bm25_intent.search(self.bm25_idx, self.bm25_docs, query, k=max(k * 3, 30))
            top = hits[0][1] if hits and hits[0][1] > 0 else 1.0
            for sid, sc in hits:
                scores[sid] = scores.get(sid, 0.0) + 2.0 * (sc / top)
        if query_vector is not None and self.has_int8:
            for sid, cos in synth_intent.search_int8_embeddings(self.index_dir, query_vector, k=max(k * 3, 30)):
                if cos > 0:
                    scores[sid] = scores.get(sid, 0.0) + 2.0 * cos
        max_pr = max(self.pr.values(), default=1.0) or 1.0
        for sid in list(scores):
            scores[sid] += 0.5 * (self.pr.get(sid, 0.0) / max_pr)
        ranked = sorted(scores.items(), key=lambda p: (-p[1], p[0]))[:k]
        return [{"id": sid, "score": round(sc, 6)} for sid, sc in ranked]

    def blueprint(self, target_shape: str) -> list[dict]:
        return bp_mod.lookup_blueprints(self.blueprints, target_shape)

    def falsify(self, subgoal: str) -> dict:
        low = subgoal.lower()
        matches = [
            n
            for n in self.negative
            if any(tok in low for tok in n.get("keywords", [])) or (n.get("pattern") and n["pattern"].lower() in low)
        ]
        return {"falsified": bool(matches), "counterexamples": matches[:5]}

    def verify_submission(self, original: str, submission: str) -> dict:
        problems = tamper.check(original, submission)
        return {"accepted": len(problems) == 0, "problems": problems}


TOOL_SCHEMAS = [
    {
        "name": "tengai_search",
        "description": "4-signal name-blind hybrid search over Tengai statements (shape + 100%-coverage intent BM25 + int8 vectors + dependency PageRank).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "shape": {"type": "string"},
                "query_vector": {"type": "array", "items": {"type": "number"}},
                "k": {"type": "integer", "default": 10},
            },
        },
    },
    {
        "name": "tengai_blueprint",
        "description": "Retrieve multi-step cross-cone Proof Blueprints for a goal shape.",
        "inputSchema": {
            "type": "object",
            "properties": {"target_shape": {"type": "string"}},
            "required": ["target_shape"],
        },
    },
    {
        "name": "tengai_falsify",
        "description": "Check a proposed intermediate subgoal against Tengai.Negative counterexample and sharpness witnesses.",
        "inputSchema": {
            "type": "object",
            "properties": {"subgoal": {"type": "string"}},
            "required": ["subgoal"],
        },
    },
    {
        "name": "tengai_verify_submission",
        "description": "Verify frozen-prefix integrity and escape bans on a candidate proof submission (Gate 4).",
        "inputSchema": {
            "type": "object",
            "properties": {"original": {"type": "string"}, "submission": {"type": "string"}},
            "required": ["original", "submission"],
        },
    },
]


def handle_rpc(ws: TengaiWorkspace, req: dict) -> dict | None:
    req_id = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        res = {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "tengai-mcp", "version": "0.1.0"},
        }
        return {"jsonrpc": "2.0", "id": req_id, "result": res}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_SCHEMAS}}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "tengai_search":
            payload = ws.search(
                query=str(args.get("query", "")),
                shape=str(args.get("shape", "")),
                query_vector=args.get("query_vector"),
                k=int(args.get("k", 10)),
            )
        elif name == "tengai_blueprint":
            payload = ws.blueprint(str(args["target_shape"]))
        elif name == "tengai_falsify":
            payload = ws.falsify(str(args["subgoal"]))
        elif name == "tengai_verify_submission":
            payload = ws.verify_submission(str(args["original"]), str(args["submission"]))
        else:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"unknown tool {name!r}"}}
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": json.dumps(payload, sort_keys=True)}]},
        }
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"unknown method {method!r}"}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index-dir", type=Path, required=True)
    a = ap.parse_args(argv)
    ws = TengaiWorkspace(a.index_dir)
    for ln in sys.stdin:
        if not ln.strip():
            continue
        resp = handle_rpc(ws, json.loads(ln))
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
