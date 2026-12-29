"""Tests for `tools/promote/deliberate_slices.py` and `slices.toml` LCA Tengoku slice builder."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "promote"))
sys.path.insert(0, str(ROOT / "tests"))

import deliberate_slices as DS  # noqa: E402
import mount_leak as ML  # noqa: E402
from test_closure import Builder  # noqa: E402


def _write_sample_export(path: Path, include_collision: bool = False) -> None:
    b = Builder()
    b.decl("axiom", "Shared.helper", b.sort())
    h = b.const("Shared.helper")
    b.decl("thm", "Mathlib.Algebra.ring_thm", b.sort(), h)
    b.decl("thm", "Mathlib.NumberTheory.prime_thm", b.sort(), h)
    if include_collision:
        b.decl("axiom", "Tengai.clash", b.sort())
    b.write(path)


def _make_fake_replay(path: Path) -> Path:
    script = (
        "#!/usr/bin/env python3\n"
        "import json, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "if '--added-only' in args:\n"
        "    out = pathlib.Path(args[args.index('--added-only') + 1])\n"
        "    names = [\n"
        "        ['Shared', 'helper'],\n"
        "        ['Mathlib', 'Algebra', 'ring_thm'],\n"
        "        ['Mathlib', 'NumberTheory', 'prime_thm'],\n"
        "    ]\n"
        "    exp_txt = pathlib.Path(args[0]).read_text(encoding='utf-8')\n"
        "    if '\"clash\"' in exp_txt:\n"
        "        names.append(['Tengai', 'clash'])\n"
        "    out.write_text(''.join(json.dumps(n) + '\\n' for n in names), encoding='utf-8')\n"
        "    sys.exit(0)\n"
        "if '--save-tables' in args:\n"
        "    tp = pathlib.Path(args[args.index('--save-tables') + 1])\n"
        "    tp.write_bytes(b'tables-v1')\n"
        "    sys.exit(0)\n"
        "mod = args[args.index('--module') + 1]\n"
        "out_dir = pathlib.Path(args[args.index('--out') + 1])\n"
        "only = pathlib.Path(args[args.index('--only') + 1])\n"
        "count = len([ln for ln in only.read_text(encoding='utf-8').splitlines() if ln.strip()])\n"
        "olean = out_dir / (mod.replace('.', '/') + '.olean')\n"
        "olean.parent.mkdir(parents=True, exist_ok=True)\n"
        "olean.write_bytes(('olean:' + mod).encode('utf-8'))\n"
        "print(json.dumps({'module': mod, 'replay': {'added': count, 'skipped_in_env': 0}}))\n"
    )
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


class DeliberateSlicesTests(unittest.TestCase):
    def test_slices_toml_keywords_loaded(self):
        kws = DS.load_slice_keywords(ROOT / "slices.toml")
        self.assertIn("AlgebraRingsLinear", kws)
        self.assertIn("NumberTheoryPrimes", kws)
        self.assertIn("polynomial", kws["AlgebraRingsLinear"])
        self.assertIn("prime", kws["numbertheoryprimes"])

    def test_rejects_reserved_tengai_namespace_collision(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            bad_exp = d / "bad.ndjson"
            _write_sample_export(bad_exp, include_collision=True)
            ex = DS.load_export_full(bad_exp)
            self.assertEqual(DS.check_no_tengai_collision(ex), ["Tengai.clash"])
            replay = _make_fake_replay(d / "fake_replay")
            with self.assertRaises(ValueError):
                DS.build_slice_pack(
                    bad_exp,
                    {"AlgebraRingsLinear": ["Mathlib.Algebra.ring_thm"]},
                    replay,
                    d / "out",
                    slices_toml=ROOT / "slices.toml",
                )

    def test_builds_lca_layered_multi_slice_pack_and_mounts_in_leak(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            exp = d / "slices.ndjson"
            _write_sample_export(exp, include_collision=False)
            replay = _make_fake_replay(d / "fake_replay")
            tar_out = d / "tengoku_slices.tar"
            topics = {
                "AlgebraRingsLinear": ["Mathlib.Algebra.ring_thm"],
                "NumberTheoryPrimes": ["Mathlib.NumberTheory.prime_thm"],
            }
            res = DS.build_slice_pack(
                exp,
                topics,
                replay,
                d / "out",
                slices_toml=ROOT / "slices.toml",
                pack_out=tar_out,
            )
            self.assertEqual(
                res["layers"],
                [
                    "TengaiData.Foundation",
                    "TengaiData.Topic.AlgebraRingsLinear",
                    "TengaiData.Topic.NumberTheoryPrimes",
                ],
            )
            self.assertEqual(res["theorems_indexed"], 2)
            self.assertTrue(tar_out.is_file())

            manifest = json.loads((d / "out" / "manifest.json").read_text(encoding="utf-8"))
            by_mod = {x["module"]: x for x in manifest["layers"]}
            self.assertIn("polynomial", by_mod["TengaiData.Topic.AlgebraRingsLinear"]["keywords"])
            self.assertIn("prime", by_mod["TengaiData.Topic.NumberTheoryPrimes"]["keywords"])

            mounted = ML.mount_snapshot(
                tar_out,
                d / "mounted",
                sha256=res["pack"]["sha256"],
                topics=["AlgebraRingsLinear", "NumberTheoryPrimes"],
            )
            self.assertEqual(
                mounted["loads"],
                [
                    "TengaiData.Foundation",
                    "TengaiData.Topic.AlgebraRingsLinear",
                    "TengaiData.Topic.NumberTheoryPrimes",
                ],
            )


if __name__ == "__main__":
    unittest.main()
