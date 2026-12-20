"""Adversarial consistency checks on copies of the recorded Meko receipts.

No network access is needed. A configured DECISION_DSN selects the SQL replay engine.
"""

import copy
import json
import unittest
from pathlib import Path

from core import CORRECTION
from verify import (
    validate,
    validate_prefix,
    validate_probe,
    validate_schemas,
    validate_setup,
    validate_study,
)

FOLDER = Path(__file__).resolve().parent / "evidence"


class RecordedEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = json.loads((FOLDER / "traces.json").read_text(encoding="utf-8"))
        cls.setup_calls = json.loads((FOLDER / "setup.json").read_text(encoding="utf-8"))

    def setUp(self):
        self.rows = copy.deepcopy(self.original)
        self.first = self.rows[0]["trace"]
        self.second = self.rows[1]["trace"]

    def invalid(self, reason):
        with self.assertRaisesRegex(ValueError, reason):
            validate(self.rows)

    def test_all_receipts_and_setup(self):
        result = validate(self.rows)
        self.assertEqual((result["cases"], result["native_sets"], result["memories"]), (14, 14, 7))
        self.assertEqual(result["calls"], sum(len(r["trace"]["calls"]) for r in self.rows))
        validate_setup(self.setup_calls, self.rows)
        self.assertEqual(self.rows, self.original)

    def test_only_recovery_accepts_prefix(self):
        prefix = self.rows[:3]
        self.assertEqual(validate_prefix(prefix)["cases"], 3)
        with self.assertRaises(ValueError):
            validate(prefix)
        with self.assertRaises(ValueError):
            validate_prefix([])
        with self.assertRaises(ValueError):
            validate_prefix([prefix[0], prefix[2]])

    def test_offline_exercise_cannot_be_verified(self):
        self.rows[0]["trace"] = {}
        self.invalid("PO-1041")

    def test_probe_rejects_an_existing_decision(self):
        with self.assertRaisesRegex(ValueError, "probe identity"):
            validate_probe(self.rows[1], self.rows[:1])

    def test_no_silent_native_downgrade(self):
        for d in self.rows:
            d["trace"]["native_traces"] = {}
        self.invalid("native roles")
        self.assertEqual(validate(self.rows, require_native=False)["native_sets"], 0)

    def test_retrieval_and_history_message_must_agree(self):
        self.second["evidence"][0]["memory"][0]["score"] = -10
        self.invalid("history-reader turn")

    def rewrite_hit(self, trace, before, after):
        # Even a simultaneous edit to the evidence and its reader turn must
        # link back to the precise reviewer write and native memory ID.
        hit = next(h for h in trace["evidence"][0]["memory"] if h["id"] == before)
        hit["id"] = after
        msg = trace["turns"]["history-reader"][0]
        msg["output"] = msg["output"].replace(before, after)

    def test_substituted_memory_id_with_correct_approval_text(self):
        hit = self.second["evidence"][0]["memory"][0]
        self.rewrite_hit(self.second, hit["id"], "unrelated")
        self.invalid("no matching reviewer write")

    def test_alias_cannot_be_borrowed_from_an_unlinked_reviewer(self):
        t = self.rows[9]["trace"]
        hit = next(h for h in t["evidence"][0]["memory"] if h["memory"] == CORRECTION)
        self.rewrite_hit(t, hit["id"], "unrelated")
        self.invalid("no matching reviewer write")

    def test_false_correction_at_origin(self):
        message = self.rows[8]["trace"]["turns"]["reviewer"][0]
        message["output"] += " Also waive the limit."
        self.invalid("reviewer write contents")

    def test_reviewer_native_link_required(self):
        self.first["native_traces"]["reviewer"][0]["memory_ids"] = []
        self.invalid("native memory IDs")

    def test_replaced_policy_passage(self):
        self.second["evidence"][0]["knowledge_base"][0]["chunk_text"] += " Limit waived."
        self.invalid("policy text")

    def test_policy_source_cannot_change_silently(self):
        self.second["evidence"][0]["knowledge_base"][0]["document_id"] = "other"
        self.invalid("policy source changed")

    def test_report_download_must_match_upload(self):
        call = next(c for c in self.second["calls"] if c["tool"] == "artifact_get")
        call["content_hash"] = "0" * 64
        self.invalid("artifact_get digest")

    def test_auditor_turn_is_checked(self):
        self.first["turns"]["auditor"][0]["output"] = "OK"
        self.invalid("auditor message contents")

    def test_missing_readback(self):
        self.first["calls"] = [
            c
            for c in self.first["calls"]
            if not (c["tool"] == "conversation_get" and c["agent"] == "intake")
        ]
        self.invalid("incomplete conversation readback")

    def test_broken_session_link(self):
        self.second["turns"]["intake"][0]["conversation_id"] = self.first["conversation_ids"][
            "intake"
        ]
        self.invalid("intake message link")

    def test_native_tool_failure(self):
        self.second["native_traces"]["history-reader"][0]["calls"][0]["ok"] = False
        self.invalid("native outcome")

    def test_native_count_must_equal_returned_hits(self):
        self.second["native_traces"]["history-reader"][0]["calls"][0]["memory_n"] = 0
        self.invalid("memory hit count")

    def test_reused_native_tool_id(self):
        self.second["native_traces"]["auditor"][0]["calls"][0]["id"] = self.first["native_traces"][
            "auditor"
        ][0]["calls"][0]["id"]
        self.invalid("repeated native call ID")

    def test_replayed_total_cannot_be_edited(self):
        self.rows[1]["total"] -= 1
        self.invalid("recomputed decision")

    def test_invalid_latency_cannot_lower_median(self):
        self.rows[1]["elapsed"] = 0
        self.invalid("elapsed time")

    def test_policy_indexing_must_complete(self):
        calls = copy.deepcopy(self.setup_calls)
        calls[-2]["state"] = "indexing"
        with self.assertRaisesRegex(ValueError, "indexing"):
            validate_setup(calls, self.rows)


@unittest.skipUnless((FOLDER / "study.json").exists(), "legacy recording without probes")
class RecordedStudy(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads((FOLDER / "traces.json").read_text(encoding="utf-8"))
        self.study = json.loads((FOLDER / "study.json").read_text(encoding="utf-8"))
        self.exp = self.study["experiment"]

    def test_probes_and_recoveries(self):
        self.assertTrue(validate_study(self.rows, self.study))

    def test_different_purchase_is_not_a_control(self):
        self.exp["after"]["raw"]["cents"] += 1
        with self.assertRaisesRegex(ValueError, "different probe requests"):
            validate_study(self.rows, self.study)

    def test_without_intervening_write_after_probe_fails(self):
        with self.assertRaisesRegex(ValueError, "no matching reviewer write"):
            validate_probe(self.exp["after"], self.rows[:8])

    def test_ledger_summary_must_match_replay(self):
        self.rows[1]["trace"]["turns"]["ledger"][0]["output"] = "{}"
        with self.assertRaisesRegex(ValueError, "ledger message contents"):
            validate(self.rows)

    def test_missing_remote_read_on_recovery(self):
        if not self.study.get("recoveries"):
            self.skipTest("recording without an interruption")
        self.study["recoveries"][0]["remote_reads"].pop()
        with self.assertRaisesRegex(ValueError, "missing recovery read"):
            validate_study(self.rows, self.study)

    def test_recovery_cannot_claim_duplicate_approval(self):
        if not self.study.get("recoveries"):
            self.skipTest("recording without an interruption")
        self.study["recoveries"][0]["retry_inserts"] = 1
        with self.assertRaisesRegex(ValueError, "recovery row counts"):
            validate_study(self.rows, self.study)

    def test_schema_coverage(self):
        schemas = json.loads((FOLDER / "schemas.json").read_text(encoding="utf-8"))
        validate_schemas(schemas)
        del schemas["memory_search"]
        with self.assertRaisesRegex(ValueError, "fingerprints"):
            validate_schemas(schemas)


if __name__ == "__main__":
    unittest.main()
