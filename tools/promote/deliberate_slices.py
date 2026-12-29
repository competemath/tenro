#!/usr/bin/env python3
"""deliberate_slices.py - build conflict-free LCA-layered Tengoku general-math slices for Tengai Modes.

  deliberate_slices.py build EXPORT.ndjson --topics TOPICS.json --tengai-replay BIN --out-dir DIR
      [--slices-toml slices.toml] [--from-sigs SRC.tsv --to-sigs DST.tsv --toolchain-lens LENS.py]
      [--pack-out SNAPSHOT.tar]

Takes a `lean4export` format-3 NDJSON export of deliberate `Tengoku` general-mathematics slices:
  1. Verifies zero namespace collision with `Tengai.*` and `TengaiSolver.*` (so every slice can be loaded
     alongside any `Tengai.Modes.*` specialism without `already contains` kernel errors).
  2. Optionally forward-lenses shifted `Init` helpers across Lean toolchains (e.g. `v4.34.0-rc2 -> v4.37.1`)
     under `--prefix _tengoku_bf` (disjoint from Tengai's `_bf` back-lens prefix).
  3. Computes the exact Lowest-Common-Ancestor dependency closure (`tools/promote/layers.py`) into
     `TengaiData.Foundation` + `TengaiData.Topic.<Slice>` so ANY subset of slices can be mounted together.
  4. Replays each layer through `tengai-replay` (`Environment.addDecl`), writes schema-2 `manifest.json`
     enriched with routing keywords from `slices.toml`, and optionally packs `SNAPSHOT.tar` (`pack.py`).
Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (HERE, ROOT / "tools" / "closure", ROOT / "tools" / "release"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import layers as L  # noqa: E402
import pack as P  # noqa: E402

RESERVED_TENGAI_PREFIXES = ("Tengai.", "TengaiSolver.", "TengaiData.")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def load_export_full(ndjson_path: Path) -> L.Full:
    ex = L.Full()
    ex.read(ndjson_path)
    return ex


def check_no_tengai_collision(ex: L.Full) -> list[str]:
    bad: list[str] = []
    for nid in ex.decl:
        nm = ex.name(nid)
        if nm in ("Tengai", "TengaiSolver") or nm.startswith(RESERVED_TENGAI_PREFIXES):
            bad.append(nm)
    return sorted(bad)


def load_slice_keywords(slices_toml: Path | None) -> dict[str, list[str]]:
    if slices_toml is None or not slices_toml.is_file():
        return {}
    cfg = tomllib.loads(slices_toml.read_text(encoding="utf-8"))
    out: dict[str, list[str]] = {}
    for name, body in (cfg.get("slice") or {}).items():
        kws = [str(x) for x in (body.get("keywords") or [])]
        out[name] = kws
        out[name.lower()] = kws
    return out


def maybe_forward_lens(
    export_ndjson: Path,
    from_sigs: Path | None,
    to_sigs: Path | None,
    toolchain_lens_py: Path | None,
    work_dir: Path,
    prefix: str = "_tengoku_bf",
) -> tuple[Path, int]:
    if from_sigs is None or to_sigs is None:
        return export_ndjson, 0
    if toolchain_lens_py is None or not toolchain_lens_py.is_file():
        raise SystemExit("deliberate_slices: --toolchain-lens path to toolchain_lens.py is required with --from-sigs/--to-sigs")
    spec = importlib.util.spec_from_file_location("tengai_toolchain_lens", toolchain_lens_py)
    assert spec and spec.loader
    tl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tl)
    hi = tl.read_sigs(from_sigs)
    lo = tl.read_sigs(to_sigs)
    diff = tl.diff_sigs(hi, lo, "source", "target")
    lines = export_ndjson.read_text(encoding="utf-8").splitlines()
    adapted, relocated = tl.adapt_ndjson(lines, set(diff["shifted"]), prefix=prefix, protected_prefixes=("Tengoku", "Mathlib"))
    out_ndjson = work_dir / "adapted_slices.ndjson"
    out_ndjson.write_text("\n".join(adapted) + "\n", encoding="utf-8")
    return out_ndjson, len(relocated)


def build_slice_pack(
    export_ndjson: Path,
    topics: dict[str, list[str]],
    replay_bin: Path,
    out_dir: Path,
    slices_toml: Path | None = None,
    from_sigs: Path | None = None,
    to_sigs: Path | None = None,
    toolchain_lens_py: Path | None = None,
    pack_out: Path | None = None,
    lean_env: dict[str, str] | None = None,
) -> dict:
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(lean_env if lean_env is not None else os.environ)
    keywords_map = load_slice_keywords(slices_toml)

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        active_export, relocated_count = maybe_forward_lens(export_ndjson, from_sigs, to_sigs, toolchain_lens_py, tdp, prefix="_tengoku_bf")
        added_jsonl = tdp / "added_only.jsonl"
        r_add = subprocess.run(
            [str(replay_bin), str(active_export), "--added-only", str(added_jsonl)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if r_add.returncode != 0:
            raise RuntimeError(f"tengai-replay --added-only failed:\n{r_add.stdout}\n{r_add.stderr}")
        universe = L.read_names(added_jsonl)

        ex = load_export_full(active_export)
        collisions = check_no_tengai_collision(ex)
        if collisions:
            raise ValueError(f"slice export collides with reserved Tengai namespace: {collisions[:10]}")

        planned = L.plan(ex, topics, universe, prefix="TengaiData", foundation="Foundation")
        tables_bin = tdp / "export.tables"
        r_tab = subprocess.run(
            [str(replay_bin), str(active_export), "--save-tables", str(tables_bin)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if r_tab.returncode != 0:
            raise RuntimeError(f"tengai-replay --save-tables failed:\n{r_tab.stdout}\n{r_tab.stderr}")

        base_lp = env.get("LEAN_PATH", "")
        replay_env = {**env, "LEAN_PATH": f"{out_dir}:{base_lp}" if base_lp else str(out_dir)}
        manifest_layers: list[dict] = []
        index_rows: list[dict] = []
        owner_by_name: dict[str, str] = {}

        for layer in planned["layers"]:
            mod = layer["module"]
            only_file = tdp / f"{mod}.names.jsonl"
            unit_names = planned["names"][mod]
            cmd = [str(replay_bin), "--tables", str(tables_bin), "--module", mod, "--out", str(out_dir), "--only", str(only_file)]
            for imp in layer["imports"]:
                cmd.extend(["--import", imp])
            only_lines = "".join(json.dumps(c) + "\n" for c in unit_names)
            only_file.write_text(only_lines, encoding="utf-8")
            for c in unit_names:
                owner_by_name[".".join(str(x) for x in c)] = mod

            r_rep = subprocess.run(cmd, env=replay_env, capture_output=True, text=True, check=False)
            if r_rep.returncode != 0:
                raise RuntimeError(f"tengai-replay layer {mod} failed:\n{r_rep.stdout}\n{r_rep.stderr}")
            rep_stats = json.loads(r_rep.stdout.strip().splitlines()[-1])
            olean_path = out_dir / (mod.replace(".", "/") + ".olean")
            topic_name = layer.get("topic")
            kws = keywords_map.get(topic_name or "", keywords_map.get((topic_name or "").lower(), []))
            manifest_layers.append(
                {
                    "module": mod,
                    "topic": topic_name,
                    "imports": layer["imports"],
                    "units": layer["units"],
                    "constants": layer["constants"],
                    "keywords": kws,
                    "replay": rep_stats.get("replay"),
                    "olean": {"bytes": olean_path.stat().st_size, "sha256": sha256_file(olean_path)},
                }
            )

        for topic_name, thm_names in sorted(topics.items()):
            for tname in sorted(thm_names):
                if tname in owner_by_name:
                    index_rows.append({"layer": owner_by_name[tname], "library": topic_name, "name": tname})
        index_rows.sort(key=lambda r: r["name"])
        idx_dir = out_dir / "indexes"
        idx_dir.mkdir(parents=True, exist_ok=True)
        idx_body = "".join(json.dumps(r, sort_keys=True) + "\n" for r in index_rows)
        idx_file = idx_dir / "layers.jsonl"
        idx_file.write_text(idx_body, encoding="utf-8")

        manifest = {
            "schema": 2,
            "pins": {"relocated_init_helpers": str(relocated_count)},
            "libraries": sorted(topics.keys()),
            "theorems": index_rows,
            "layers": manifest_layers,
            "indexes": {
                "files": {
                    "layers.jsonl": {
                        "bytes": len(idx_body.encode("utf-8")),
                        "sha256": hashlib.sha256(idx_body.encode("utf-8")).hexdigest(),
                    }
                }
            },
            "totals": {
                "olean_bytes": sum(x["olean"]["bytes"] for x in manifest_layers),
                "constants_added": sum((x["replay"] or {}).get("added", 0) for x in manifest_layers),
                "theorems": len(index_rows),
            },
            "checks": {"kernel": "accepted"},
        }
        manifest_path = out_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        packed = None
        if pack_out is not None:
            packed = P.pack(out_dir, manifest_path, pack_out, indexes=idx_dir)

        return {
            "out_dir": str(out_dir),
            "layers": [x["module"] for x in manifest_layers],
            "theorems_indexed": len(index_rows),
            "relocated_init_helpers": relocated_count,
            "pack": packed,
        }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("export", type=Path)
    b.add_argument("--topics", required=True, type=Path)
    b.add_argument("--tengai-replay", required=True, type=Path)
    b.add_argument("--out-dir", required=True, type=Path)
    b.add_argument("--slices-toml", type=Path, default=ROOT / "slices.toml")
    b.add_argument("--from-sigs", type=Path, default=None)
    b.add_argument("--to-sigs", type=Path, default=None)
    b.add_argument("--toolchain-lens", type=Path, default=None)
    b.add_argument("--pack-out", type=Path, default=None)
    a = ap.parse_args(argv)
    topics = json.loads(a.topics.read_text(encoding="utf-8"))
    res = build_slice_pack(
        a.export,
        topics,
        a.tengai_replay,
        a.out_dir,
        slices_toml=a.slices_toml,
        from_sigs=a.from_sigs,
        to_sigs=a.to_sigs,
        toolchain_lens_py=a.toolchain_lens,
        pack_out=a.pack_out,
    )
    print(json.dumps(res, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
