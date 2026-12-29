"""Tests for OCaml WARRANT integration, Ring-2 Leak snapshot mounter, and Tengai heavyweight provenance sync."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "promote"))
sys.path.insert(0, str(ROOT / "tools" / "release"))

import manifest as M  # noqa: E402
import mount_leak as ML  # noqa: E402
import notes as N  # noqa: E402
import pack as P  # noqa: E402
import sync_tengai_provenance as STP  # noqa: E402
import warrant_check as WC  # noqa: E402
from test_release_notes import MANIFEST, SHA  # noqa: E402


def _make_fake_warrant(path: Path, extra_axiom: str | None = None) -> Path:
    script = (
        "#!/usr/bin/env python3\n"
        "import json, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "axioms = ['Classical.choice', 'Quot.sound', 'propext']\n"
        + (f"axioms.append({extra_axiom!r})\n" if extra_axiom else "")
        + "if '--allow-axioms' in args:\n"
        "    ap = pathlib.Path(args[args.index('--allow-axioms') + 1])\n"
        "    allowed = json.loads(ap.read_text(encoding='utf-8'))\n"
        "    assert isinstance(allowed, list) and all(isinstance(x, str) for x in allowed)\n"
        "    for a in axioms:\n"
        "        if a not in allowed:\n"
        "            sys.stderr.write('rejected: unpermitted axiom ' + a + '\\n')\n"
        "            sys.exit(1)\n"
        "if '--report' in args:\n"
        "    rp = pathlib.Path(args[args.index('--report') + 1])\n"
        "    rp.write_text(json.dumps({\n"
        "        'verdict': 'accepted',\n"
        "        'declarations_checked': 5855,\n"
        "        'constants_admitted': 6329,\n"
        "        'axioms_declared': axioms,\n"
        "    }))\n"
        "print('accepted')\n"
    )
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


class WarrantCheckTests(unittest.TestCase):
    def test_strict_mode_accepts_standard_axioms_and_rejects_extra(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            exp = d / "tengai.ndjson"
            exp.write_text('{"format":"3.2.0"}\n', encoding="utf-8")
            ok_bin = _make_fake_warrant(d / "warrant_ok")
            rep = WC.run_warrant(exp, ok_bin, d / "warrant.report.json", mode="strict")
            self.assertEqual(rep["verdict"], "accepted")
            self.assertEqual(rep["declarations_checked"], 5855)

            bad_bin = _make_fake_warrant(d / "warrant_bad", extra_axiom="sorryAx")
            with self.assertRaises(SystemExit):
                WC.run_warrant(exp, bad_bin, d / "bad.report.json", mode="strict")

    def test_statements_mode_enforces_live_axiom_control_then_accepts_layers(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            exp = d / "layered.ndjson"
            exp.write_text('{"format":"3.2.0"}\n', encoding="utf-8")
            stmt_bin = _make_fake_warrant(d / "warrant_stmt", extra_axiom="TengaiData.Topic.Alpha.thm1")
            rep = WC.run_warrant(exp, stmt_bin, d / "warrant-layers.report.json", mode="statements")
            self.assertEqual(rep["verdict"], "accepted")

            vacuous_bin = _make_fake_warrant(d / "warrant_vacuous")
            with self.assertRaises(SystemExit):
                WC.run_warrant(exp, vacuous_bin, d / "vacuous.report.json", mode="statements")

    def test_manifest_and_release_notes_integrate_warrant_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "sample.jsonl").write_text(json.dumps({"name": "A.t1", "id": "i1", "library": "A", "module": "m"}) + "\n")
            (d / "warrant.report.json").write_text(
                json.dumps(
                    {
                        "verdict": "accepted",
                        "declarations_checked": 5855,
                        "constants_admitted": 6329,
                        "axioms_declared": ["Classical.choice", "Quot.sound", "propext"],
                    }
                )
            )
            m = M.build(d, None, None, {"warrant": WC.WARRANT_COMMIT})
            self.assertEqual(m["checks"]["warrant"]["status"], "ok")
            self.assertEqual(m["checks"]["warrant"]["declarations"], 5855)

        rel = copy.deepcopy(MANIFEST)
        rel["checks"]["warrant"] = {"status": "FAILED", "declarations": None}
        self.assertIn("warrant", " ".join(N.gates(rel)))
        rel["checks"]["warrant"] = {"status": "ok", "declarations": 5855}
        self.assertEqual(N.gates(rel), [])
        notes_txt = N.notes_md(rel, "snapshot-warrant", "99", 1000, SHA)
        self.assertIn("warrant, an OCaml Lean 4 kernel", notes_txt)
        self.assertIn("5,855 declarations", notes_txt)
        self.assertIn("**What was not checked.** A prover or a Leak environment", notes_txt)


class MountLeakAndProvenanceTests(unittest.TestCase):
    def test_mount_leak_verifies_layered_pack_and_emits_leak_env(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            oleans = d / "oleans"
            (oleans / "TengaiData" / "Topic").mkdir(parents=True)
            f_bytes = b"foundation-olean"
            a_bytes = b"alpha-olean"
            (oleans / "TengaiData" / "Foundation.olean").write_bytes(f_bytes)
            (oleans / "TengaiData" / "Topic" / "Alpha.olean").write_bytes(a_bytes)
            indexes = d / "indexes"
            indexes.mkdir()
            layers_jsonl = json.dumps({"layer": "TengaiData.Topic.Alpha", "library": "alpha", "name": "Alpha.main_thm"}) + "\n"
            (indexes / "layers.jsonl").write_text(layers_jsonl, encoding="utf-8")
            manifest = {
                "schema": 2,
                "pins": {"tengoku": "v2.0.0"},
                "layers": [
                    {
                        "module": "TengaiData.Foundation",
                        "topic": None,
                        "imports": [],
                        "constants": 100,
                        "olean": {"bytes": len(f_bytes), "sha256": hashlib.sha256(f_bytes).hexdigest()},
                    },
                    {
                        "module": "TengaiData.Topic.Alpha",
                        "topic": "alpha",
                        "imports": ["TengaiData.Foundation"],
                        "constants": 50,
                        "olean": {"bytes": len(a_bytes), "sha256": hashlib.sha256(a_bytes).hexdigest()},
                    },
                ],
                "indexes": {
                    "files": {
                        "layers.jsonl": {
                            "bytes": len(layers_jsonl.encode("utf-8")),
                            "sha256": hashlib.sha256(layers_jsonl.encode("utf-8")).hexdigest(),
                        }
                    }
                },
                "checks": {"kernel": "accepted", "warrant": {"status": "ok", "declarations": 150}},
            }
            mpath = d / "manifest.json"
            mpath.write_text(json.dumps(manifest), encoding="utf-8")
            tar_path = d / "snapshot.tar"
            packed = P.pack(oleans, mpath, tar_path, indexes=indexes)
            mounted = ML.mount_snapshot(tar_path, d / "mounted", sha256=packed["sha256"], topics=["alpha"])
            self.assertEqual(mounted["imports"], ["TengaiData.Topic.Alpha"])
            self.assertEqual(mounted["loads"], ["TengaiData.Foundation", "TengaiData.Topic.Alpha"])
            self.assertEqual(mounted["constants_loaded"], 150)
            self.assertEqual(mounted["env"]["TENGAI_EXTRA_IMPORTS"], "TengaiData.Topic.Alpha")

    def test_heavyweight_provenance_ledger_is_sorted_and_valid(self):
        ledger = ROOT / "ledger" / "tengai_heavyweight_provenance.jsonl"
        self.assertTrue(ledger.is_file())
        self.assertEqual(STP.main(["check", str(ledger)]), 0)
        rows = STP.read_ndjson(ledger)
        self.assertGreaterEqual(len(rows), 41)


if __name__ == "__main__":
    unittest.main()
