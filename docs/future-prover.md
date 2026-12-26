# Future-Prover Architecture in Tenro and Tengai

This document describes the production promotion, lens, retrieval, and harness tools connecting immutable
[`Tengoku v2.0.0`](https://github.com/competemath/tengoku/releases/tag/v2.0.0) to `Tengai`.

## Pillars

1. **One Unified `Tengai` (No `Atlas` Split) — `tools/promote/curate.py`:**
   - Deduplicates statements by `isnad` ID (`0%` structural duplicates), filters out contest/benchmark theorems (`I8`),
     and ranks statements by dependency PageRank, cross-library `tawatur` consensus, and cross-topic bridge reach.
   - Enforces Gate 1 (`<= 4:1` public fact-to-noun ratio) per cone while retaining single-caller helpers as unindexed
     private proof-closure support constants.
   - `transform_ext_rows` seals Noun definitions `@[irreducible]` (`I5`) and converts global instances into cone-scoped
     `sinst` entries (`I4`); `expand_api_roots` preserves `_eq_*`, `.mk._flat_ctor`, and `._default` API surfaces.
2. **Single Latest-Lean `HEAD` + Stepped Toolchain Back-Lenses — `tools/lens/toolchain_lens.py`:**
   - Diffs compiler-independent structural FNV-1a AST digests across `Init` (both public constants and internal
     `_private.Init.*._proof_N` subproofs) and adapts format-3 `lean4export` NDJSON streams across Lean minor versions.
   - `tools/mirror/mirror.py` enforces `I6` tree equality while validating explicit `toolchain_bridge` locks against `core/tracks.toml`.
3. **Executable Proof Bridges & Zero-Bloat RL Call Lenses — `tools/lens/executable_lens.py`:**
   - Emits `bridges.ndjson` (`defeq`, `strengthen`, `equiv`, `split`) verified by `Tengai`'s `tengai-lens-check` (`Environment.addDeclCore`).
   - Emits off-`.olean` `calls.jsonl` rules to mechanically roll historical RL proof transcripts forward on CPU without keeping legacy aliases inside `.olean`s.
4. **100%-Coverage Name-Blind Intent & Proof Blueprints — `tools/index/synth_intent.py`, `tools/index/blueprints.py`:**
   - Synthesizes zero-identifier mathematical intent prose for 100% of promoted statements (eliminating the human-docstring coverage gap)
     with an automated zero-declared-identifier audit, plus compact `int8` quantized vector storage (`embed.int8.bin`).
   - Mines recurring multi-step cross-cone Proof Blueprints (`blueprints.jsonl`) from verified proof dependency DAGs.
5. **4-Tool MCP Proving Server — `tools/harness/tengai_mcp.py`:**
   - Exposes `tengai_search`, `tengai_blueprint`, `tengai_falsify`, and `tengai_verify_submission` (`tamper.py` Gate 4 lock) over JSON-RPC 2.0.
