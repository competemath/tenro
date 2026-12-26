"""End-to-end unit tests for Phases 1B–5 of the Tengai Future-Prover pipeline:
toolchain_lens, executable_lens, curate, synth_intent, blueprints, and tengai_mcp."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "lens"))
sys.path.insert(0, str(ROOT / "tools" / "promote"))
sys.path.insert(0, str(ROOT / "tools" / "index"))
sys.path.insert(0, str(ROOT / "tools" / "harness"))

import blueprints  # noqa: E402
import curate  # noqa: E402
import executable_lens as el  # noqa: E402
import intent as bm25_intent  # noqa: E402
import synth_intent as si  # noqa: E402
import tengai_mcp as mcp  # noqa: E402
import toolchain_lens as tl  # noqa: E402


class ToolchainLensPipelineTests(unittest.TestCase):
    def test_compose_and_adapt_relocates_internal_proof_helpers(self):
        l1 = {"from_toolchain": "v4.37.1", "to_toolchain": "v4.36.0", "shifted": ["_private.Init.Nat.gcd._proof_1"]}
        l2 = {"from_toolchain": "v4.36.0", "to_toolchain": "v4.35.0", "shifted": ["compareOfLessAndEq_eq_eq"]}
        comp = tl.compose_toolchain_lenses(l1, l2)
        self.assertEqual(comp["shifted_count"], 2)
        ndjson = [
            '{"in":1,"str":{"pre":0,"str":"compareOfLessAndEq_eq_eq"}}',
            '{"in":2,"str":{"pre":0,"str":"Tengai"}}',
            '{"in":3,"str":{"pre":2,"str":"keep_me"}}',
            '{"thm":{"name":1,"levelParams":[],"type":1,"value":1}}',
            '{"thm":{"name":3,"levelParams":[],"type":1,"value":1}}',
        ]
        adapted, reloc = tl.adapt_ndjson(ndjson, set(comp["shifted"]) | {"Tengai.keep_me"}, prefix="_bf437")
        self.assertEqual(reloc, ["compareOfLessAndEq_eq_eq"])
        self.assertIn('"_bf437_compareOfLessAndEq_eq_eq"', adapted[0])
        self.assertIn('"keep_me"', adapted[2])


class ExecutableLensTests(unittest.TestCase):
    def test_strengthen_bridge_and_call_lens_composition_and_roll(self):
        br = el.make_strengthen_bridge("Tengai.Order.old_le", "Tengai.Order.new_le", 3, [1])
        self.assertEqual(br["kind"], "strengthen")
        self.assertEqual(br["fwd"], "fun hnew x0 _x1 x2 => hnew x0 x2")

        c1 = el.make_call_lens("v0.1", "v0.2", {"Old.gt_lem": {"new_name": "Mid.lt_lem", "arg_order": [1, 0]}})
        c2 = el.make_call_lens("v0.2", "v0.3", {"Mid.lt_lem": {"new_name": "Tengai.Order.lt_lem", "arg_order": [0]}})
        c13 = el.compose_call_lenses(c1, c2)
        self.assertEqual(c13["rules"]["Old.gt_lem"], {"new_name": "Tengai.Order.lt_lem", "arg_order": [1]})

        proof = (
            "-- comment mentioning Old.gt_lem a b stays untouched\n"
            'def msg : String := "Old.gt_lem a b"\n'
            "theorem t : P := Old.gt_lem h_dropped h_kept\n"
        )
        rolled, count = el.roll_proof_text(proof, c13)
        self.assertEqual(count, 1)
        self.assertIn("-- comment mentioning Old.gt_lem a b stays untouched", rolled)
        self.assertIn('"Old.gt_lem a b"', rolled)
        self.assertIn("theorem t : P := Tengai.Order.lt_lem h_kept", rolled)


class UnifiedCurateTests(unittest.TestCase):
    def test_distill_unified_deduplicates_excludes_contests_and_enforces_ratio(self):
        candidates = [
            {"id": "id_bridge", "name": "Bridge.parity_transfer", "module": "T.B", "topic": "Bridge", "library": "lib1"},
            {"id": "id_bridge", "name": "Other.parity_transfer_dup", "module": "T.O", "topic": "Bridge", "library": "lib2"},
            {"id": "id_comb", "name": "Comb.inv_parity", "module": "T.C", "topic": "Combinatorics", "library": "lib1"},
            {"id": "id_nt1", "name": "NT.zagier_inv", "module": "T.N", "topic": "NumberTheory", "library": "lib1"},
            {"id": "id_nt2", "name": "NT.helper_1", "module": "T.N", "topic": "NumberTheory", "library": "lib1"},
            {"id": "id_nt3", "name": "NT.helper_aux_9", "module": "T.N", "topic": "NumberTheory", "library": "lib1"},
            {"id": "id_imo", "name": "Comp.imo_1998_p3", "module": "T.Compfiles", "topic": "NumberTheory", "library": "compfiles"},
        ]
        graph = {
            "id_bridge": ["id_comb", "id_nt1"],
            "id_nt1": ["id_nt2"],
            "id_nt2": [],
            "id_nt3": [],
            "id_comb": [],
        }
        res = curate.distill_unified(
            candidates,
            nouns_by_topic={"Bridge": 1, "Combinatorics": 1, "NumberTheory": 1},
            graph=graph,
            max_ratio=2.0,
        )
        self.assertEqual(res["excluded_contest"], ["Comp.imo_1998_p3"])
        self.assertEqual(res["duplicate_theorems_collapsed"], 1)
        nt_pub = [r for r in res["public"] if r["topic"] == "NumberTheory"]
        nt_priv = [r for r in res["private_closure"] if r["topic"] == "NumberTheory"]
        self.assertEqual(len(nt_pub), 2)
        self.assertEqual(len(nt_priv), 1)
        self.assertEqual(nt_priv[0]["name"], "NT.helper_aux_9")

    def test_ext_transform_api_roots_and_negative_seeds(self):
        rows = [
            {"n": ["Tengai", "NT", "IsPrime"], "red": "semireducible"},
            {"n": ["Tengai", "NT", "instFoo"], "inst": {"prio": 1000, "keys": [["*"]], "synth": [0]}},
        ]
        tr = curate.transform_ext_rows(
            rows,
            topic_of_const={"Tengai.NT.instFoo": "NumberTheory"},
            noun_defs={"Tengai.NT.IsPrime"},
        )
        self.assertEqual(tr[0]["red"], "irreducible")
        self.assertNotIn("inst", tr[1])
        self.assertEqual(tr[1]["sinst"][0]["ns"], ["Tengai", "NumberTheory"])

        roots = curate.expand_api_roots(
            {"Tengai.NT.Pt", "Tengai.NT.zagier"},
            ["Tengai.NT.Pt.mk._flat_ctor", "Tengai.NT.Pt.z._default", "Tengai.NT.zagier._eq_1", "Unrelated._eq_1"],
        )
        self.assertIn("Tengai.NT.Pt.mk._flat_ctor", roots)
        self.assertIn("Tengai.NT.Pt.z._default", roots)
        self.assertIn("Tengai.NT.zagier._eq_1", roots)
        self.assertNotIn("Unrelated._eq_1", roots)

        seeds = curate.extract_negative_seeds(["rejected\tNT.two_sq\t1\tn=21"])
        self.assertEqual(len(seeds), 1)
        self.assertEqual(seeds[0]["witness"], "n=21")

    def test_consolidate_by_tawatur_beats_raw_silo_popularity(self):
        cands = [
            {"id": "silo_hot", "cites": 999, "bridge": False, "silo": True},
            {"id": "bridge_x", "cites": 12, "bridge": True, "silo": False},
            {"id": "pillar_dep", "cites": 8, "bridge": False, "silo": False},
            {"id": "pillar_a", "cites": 25, "bridge": True, "silo": False},
        ]
        res = curate.consolidate_by_tawatur(
            cands,
            landmark_routes=[{"id": "pillar_a", "route_count": 3, "union_footprint": ["pillar_dep"]}],
            budget=3,
        )
        self.assertEqual(res["selected_ids"], ["pillar_a", "pillar_dep", "bridge_x"])


class SynthIntentBlueprintsAndMcpTests(unittest.TestCase):
    def test_100_pct_zero_identifier_intent_int8_vectors_blueprints_and_mcp(self):
        stmts = [
            {"id": "s_fermat", "signature": "∀ p : Nat, IsPrime p -> p % 4 = 1 -> ∃ x y, x^2 + y^2 = p"},
            {
                "id": "s_parity",
                "signature": "InvolutionOn L f -> FixedPoints L f % 2 = length L % 2",
                "docstring": "Parity of `InvolutionOn` fixed points.",
            },
        ]
        declared = {"Tengai.NumberTheory.fermat_two_squares", "Tengai.Combinatorics.involution_fixed_parity"}
        built = si.build_full_coverage_intent(stmts, declared)
        self.assertEqual(built["stats"]["coverage_pct"], 100.0)

        with tempfile.TemporaryDirectory() as d:
            idx_dir = Path(d)
            bm25_intent.write(idx_dir, built)
            si.write_int8_embeddings(idx_dir, ["s_fermat", "s_parity"], [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
            (idx_dir / "shape.jsonl").write_text(json.dumps({"shape": "aabbccdd", "ids": ["s_fermat"]}) + "\n")
            (idx_dir / "graph.jsonl").write_text(
                json.dumps({"id": "s_fermat", "deps": ["s_parity"]}) + "\n" + json.dumps({"id": "s_parity", "deps": []}) + "\n"
            )
            bps = blueprints.mine_blueprints(
                {"s_fermat": "aabbccdd", "s_parity": "11223344", "s_nt": "55667788"},
                {"s_fermat": "NumberTheory", "s_parity": "Combinatorics", "s_nt": "Bridge"},
                {"s_fermat": ["s_parity", "s_nt"]},
            )
            (idx_dir / "blueprints.jsonl").write_text("".join(json.dumps(b) + "\n" for b in bps))
            (idx_dir / "negative.jsonl").write_text(
                json.dumps({"pattern": "n % 4 = 1 -> SumOfTwoSquares n", "witness": "n = 21", "keywords": ["sumoftwosquares"]}) + "\n"
            )

            ws = mcp.TengaiWorkspace(idx_dir)
            r_search = mcp.handle_rpc(
                ws,
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "tengai_search",
                        "arguments": {"query": "prime modular remainder square", "shape": "aabbccdd", "query_vector": [0.9, 0.1, 0.0]},
                    },
                },
            )
            hits = json.loads(r_search["result"]["content"][0]["text"])
            self.assertEqual(hits[0]["id"], "s_fermat")

            r_bp = mcp.handle_rpc(
                ws,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "tengai_blueprint", "arguments": {"target_shape": "aabbccdd"}},
                },
            )
            bp_hits = json.loads(r_bp["result"]["content"][0]["text"])
            self.assertEqual(len(bp_hits), 1)
            self.assertTrue(bp_hits[0]["cross_cone"])

            r_neg = mcp.handle_rpc(
                ws,
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "tengai_falsify", "arguments": {"subgoal": "∀ n, n % 4 = 1 -> SumOfTwoSquares n"}},
                },
            )
            self.assertTrue(json.loads(r_neg["result"]["content"][0]["text"])["falsified"])

            orig = "theorem t : True :=\n-- ==== PROOF ====\n"
            good_sub = orig + "  trivial\n"
            bad_sub = orig + "  sorry\n"
            self.assertTrue(ws.verify_submission(orig, good_sub)["accepted"])
            self.assertFalse(ws.verify_submission(orig, bad_sub)["accepted"])


if __name__ == "__main__":
    unittest.main()
