"""Unit tests for Tenro's append-only NDJSON provenance ledger (`tools/promote/provenance.py`)."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "promote"))
import provenance as P  # noqa: E402


class ProvenanceLedgerTests(unittest.TestCase):
    def test_live_repository_ledger_is_valid_and_populated(self):
        ledger = ROOT / "ledger" / "provenance.jsonl"
        self.assertEqual(P.check_ledger(ledger), [])
        rows = P.load_ledger(ledger)
        self.assertGreaterEqual(len(rows), 7)
        rec = P.lookup_record(ledger, "ex.0h1v.s8.a1b2c3d4e501")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["tengai_name"], "Tengai.Arithmetic.exists_prime_gt")

    def test_upsert_lookup_and_validation_reject_bad_rows(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d) / "provenance.jsonl"
            P.upsert_record(
                ledger,
                "eq.0h1v.s6.a1b2c3d4e503",
                "Tengai.Combinatorics.sum_first_odds",
                "Tengai.Combinatorics.Sums",
                ["Tengoku v2.0.0 absorptioncutoff:sq_eq_sum_odd_below_natAbs"],
                tengoku_release="v2.0.0",
            )
            P.upsert_record(
                ledger,
                "cop.0h1v.s6.a1b2c3d4e506",
                "Tengai.Combinatorics.fib_coprime_succ",
                "Tengai.Combinatorics.Fibonacci",
                ["Tengoku v2.0.0 mathlib-data:fib_add_two"],
                tengoku_release="v2.0.0",
            )
            self.assertEqual(P.check_ledger(ledger), [])
            rows = P.load_ledger(ledger)
            self.assertEqual([r["tengai_id"] for r in rows], ["cop.0h1v.s6.a1b2c3d4e506", "eq.0h1v.s6.a1b2c3d4e503"])

            # Duplicate IDs and unsorted entries are rejected
            bad = Path(d) / "bad.jsonl"
            bad.write_text(
                '{"tengai_id":"eq.0h1v.s6.a1b2c3d4e503","tengai_name":"A","tengai_module":"M","sources":["S"]}\n'
                '{"tengai_id":"cop.0h1v.s6.a1b2c3d4e506","tengai_name":"B","tengai_module":"M","sources":[]}\n'
                '{"tengai_id":"eq.0h1v.s6.a1b2c3d4e503","tengai_name":"A","tengai_module":"M","sources":["S"]}\n',
                encoding="utf-8",
            )
            probs = "\n".join(P.check_ledger(bad))
            self.assertIn("not sorted", probs)
            self.assertIn("sources must be a non-empty list", probs)
            self.assertIn("duplicate tengai_id", probs)


if __name__ == "__main__":
    unittest.main()
