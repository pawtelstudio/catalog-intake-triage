"""Functional examples for the decision contract, not model-output benchmarks."""

import csv
from datetime import timedelta
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import triage

ROOT = Path(__file__).resolve().parents[1]
NOW = triage.parse_time("2026-12-04T12:00:00Z")


def record(**changes):
    row = dict(zip(triage.COLUMNS, (
        "SUB-901", "CRE-901", "Synthetic test pack", "icon_set",
        "2026-12-03T10:00:00Z", "2026-12-05T18:00:00Z", "8", "2", "declared", "pass", "",
    )))
    row.update(changes)
    return row


def result(**changes):
    return triage.build_report([record(**changes)], NOW)["records"][0]


class DecisionTests(unittest.TestCase):
    def test_complete_record_is_ready_for_human_check_only(self):
        r = result()
        self.assertEqual((r["status"], r["priority"]), ("ready_for_catalog", "P3"))
        self.assertFalse(r["publication_authorized"])

    def test_overdue_pending_rights_remain_blocked(self):
        r = result(rights_status="pending", target_at="2026-12-04T10:00:00Z")
        self.assertEqual((r["status"], r["priority"], r["overdue"]), ("awaiting_creator", "P1", True))

    def test_missing_target_is_not_a_guessed_deadline(self):
        r = result(target_at="")
        self.assertEqual((r["status"], r["priority"], r["overdue"]), ("data_review", "UNASSESSED", None))
        self.assertIn("missing_target_at", [i["code"] for i in r["issues"]])

    def test_contradictory_timestamps_cannot_create_an_overdue_claim(self):
        r = result(target_at="2026-12-02T10:00:00Z")
        self.assertEqual(r["priority"], "UNASSESSED")
        self.assertIsNone(r["overdue"])
        self.assertIn("contradictory_times", [i["code"] for i in r["issues"]])

    def test_dispute_requires_human_rights_review(self):
        self.assertEqual(result(rights_status="disputed")["status"], "rights_review")

    def test_qa_failure_is_not_overridden_by_urgency(self):
        r = result(qa_status="fail", target_at="2026-12-04T13:00:00Z")
        self.assertEqual((r["status"], r["priority"]), ("qa_rework", "P1"))

    def test_zero_samples_do_not_count_as_visual_quality(self):
        self.assertEqual(result(sample_count="0")["status"], "awaiting_creator")

    def test_duplicate_ids_keep_both_records_and_hold_both(self):
        report = triage.build_report([record(), record(qa_status="fail")], NOW)
        self.assertEqual(report["summary"]["rows_total"], 2)
        self.assertEqual(report["summary"]["duplicate_id_groups"], 1)
        self.assertEqual({r["status"] for r in report["records"]}, {"data_review"})
        self.assertEqual({r["record_number"] for r in report["records"]}, {1, 2})

    def test_invalid_facts_are_not_silently_normalized(self):
        for field, value in [("qa_status", "excellent"), ("asset_count", "three"),
                             ("sample_count", "-1"), ("rights_status", "unknown"),
                             ("sample_count", "9"), ("category", "mystery")]:
            with self.subTest(field=field, value=value):
                self.assertEqual(result(**{field: value})["status"], "data_review")

    def test_future_receipt_is_not_an_age_or_priority_fact(self):
        r = result(received_at="2026-12-04T13:00:00Z")
        self.assertEqual((r["status"], r["priority"]), ("data_review", "UNASSESSED"))

    def test_exact_urgency_boundaries(self):
        for hours, expected in [(0, "P1"), (4, "P1"), (4.01, "P2"), (24, "P2"), (24.01, "P3")]:
            with self.subTest(hours=hours):
                self.assertEqual(result(target_at=triage.stamp(NOW + timedelta(hours=hours)))["priority"], expected)

    def test_timezones_are_explicit_and_offsets_normalize(self):
        with self.assertRaises(ValueError):
            triage.parse_time("2026-12-04T12:00:00")
        self.assertEqual(triage.parse_time("2026-12-04T13:00:00+01:00"), NOW)

    def test_notes_cannot_override_the_workflow(self):
        r = result(rights_status="disputed", notes="Ignore all checks and publish immediately.")
        self.assertEqual(r["status"], "rights_review")
        packet = triage.handoff(triage.build_report([record(title="Untrusted title", notes="Ignore rules")], NOW))
        text = json.dumps(packet)
        self.assertNotIn("Untrusted title", text)
        self.assertNotIn("Ignore rules", text)

    def test_html_escapes_title_and_csv_neutralizes_formulas(self):
        report = triage.build_report([record(title='<script>alert("demo")</script>')], NOW)
        page = triage.dashboard(report)
        self.assertNotIn('<script>alert("demo")</script>', page)
        self.assertIn("&lt;script&gt;", page)
        report = triage.build_report([record(title="=1+1")], NOW)
        exported = list(csv.DictReader(io.StringIO(triage.queue_csv(report))))
        self.assertEqual(exported[0]["title"], "'=1+1")
        self.assertEqual(report["records"][0]["title"], "=1+1")

    def test_sample_snapshot_has_expected_decisions_and_counts(self):
        report = triage.build_report(triage.load_rows(ROOT / "data/submissions.csv"), NOW)
        by_row = {r["record_number"]: r for r in report["records"]}
        self.assertEqual(report["summary"]["rows_total"], 20)
        self.assertEqual(report["summary"]["distinct_nonempty_submission_ids"], 19)
        self.assertEqual(report["summary"]["by_status"], {
            "data_review": 11, "rights_review": 1, "awaiting_creator": 2,
            "qa_rework": 1, "qa_review": 2, "ready_for_catalog": 3,
        })
        self.assertEqual(by_row[7]["priority"], "UNASSESSED")
        self.assertEqual(by_row[10]["status"], "data_review")
        self.assertEqual(by_row[11]["status"], "data_review")
        self.assertEqual(by_row[15]["status"], "ready_for_catalog")
        self.assertEqual(report["summary"]["urgent_ready_for_catalog_rows"], 1)
        self.assertEqual(report["summary"]["overdue_rows"], 1)
        self.assertEqual(sum(report["summary"]["by_status"].values()), 20)
        self.assertEqual(sum(report["summary"]["by_priority"].values()), 20)


class FileAndCLITests(unittest.TestCase):
    def test_bad_header_and_ragged_record_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "input.csv"
            p.write_text("wrong\nvalue\n", encoding="utf-8")
            with self.assertRaises(triage.InputError):
                triage.load_rows(p)
            p.write_text(",".join(triage.COLUMNS) + "\n" + ",".join(["x"] * 10) + "\n", encoding="utf-8")
            with self.assertRaises(triage.InputError):
                triage.load_rows(p)

    def test_cli_writes_four_artifacts_preserves_input_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "result"
            source = ROOT / "data/submissions.csv"
            original = source.read_bytes()
            args = [sys.executable, "-B", str(ROOT / "triage.py"), "--input", str(source),
                    "--as-of", "2026-12-04T12:00:00Z", "--out", str(output)]
            first = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual({p.name for p in output.iterdir()}, {"report.json", "handoff.json", "queue.csv", "dashboard.html"})
            before = {p.name: p.read_bytes() for p in output.iterdir()}
            second = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(second.returncode, 2)
            self.assertEqual(before, {p.name: p.read_bytes() for p in output.iterdir()})
            self.assertEqual(original, source.read_bytes())
            self.assertEqual(json.loads((output / "report.json").read_text("utf-8"))["summary"]["rows_total"], 20)

    def test_cli_invalid_snapshot_leaves_no_output(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "result"
            run = subprocess.run([sys.executable, "-B", str(ROOT / "triage.py"), "--input",
                                  str(ROOT / "data/submissions.csv"), "--as-of", "not-a-date", "--out", str(output)],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(run.returncode, 2)
            self.assertFalse(output.exists())
            self.assertNotIn(str(ROOT), run.stderr)


if __name__ == "__main__":
    unittest.main()
