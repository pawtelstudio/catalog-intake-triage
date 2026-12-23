"""Regression checks for the three scoped version 1.1 changes."""

import csv
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import triage
from test_triage import NOW, record

ROOT = Path(__file__).resolve().parents[1]
EXTREMES = ("0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00")


def decision(**changes):
    return triage.build_report([record(**changes)], NOW)["records"][0]


class DateRangeTests(unittest.TestCase):
    def test_out_of_utc_range_is_a_value_error(self):
        for value in EXTREMES:
            with self.subTest(value=value), self.assertRaises(ValueError):
                triage.parse_time(value)

    def test_valid_utc_range_endpoints_still_parse(self):
        self.assertEqual(triage.parse_time("0001-01-01T00:00:00Z").year, 1)
        self.assertEqual(triage.parse_time("9999-12-31T23:59:59Z").year, 9999)

    def test_direct_snapshot_overflow_is_an_input_error(self):
        snapshot = datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=1)))
        with self.assertRaises(triage.InputError):
            triage.build_report([record()], snapshot)

    def test_extreme_record_dates_report_issues_without_aborting_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            for index, (field, value) in enumerate((f, v) for f in ("received_at", "target_at") for v in EXTREMES):
                with self.subTest(field=field, value=value):
                    source = temp / (str(index) + ".csv")
                    with source.open("w", encoding="utf-8", newline="") as handle:
                        writer = csv.DictWriter(handle, fieldnames=triage.COLUMNS)
                        writer.writeheader()
                        writer.writerow(record(**{field: value}))
                    output = temp / ("run-" + str(index))
                    run = subprocess.run([sys.executable, "-B", str(ROOT / "triage.py"), "--input", str(source),
                                          "--as-of", "2026-12-04T12:00:00Z", "--out", str(output)],
                                         capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertNotIn("Traceback", run.stderr)
                    r = json.loads((output / "report.json").read_text("utf-8"))["records"][0]
                    self.assertEqual((r["status"], r["priority"]), ("data_review", "UNASSESSED"))
                    self.assertIn("invalid_" + field, [b["code"] for b in r["blockers"]])

    def test_extreme_snapshot_dates_exit_cleanly_without_output(self):
        with tempfile.TemporaryDirectory() as temp:
            for index, value in enumerate(EXTREMES):
                with self.subTest(value=value):
                    output = Path(temp) / str(index)
                    run = subprocess.run([sys.executable, "-B", str(ROOT / "triage.py"), "--input",
                                          str(ROOT / "data/submissions.csv"), "--as-of", value, "--out", str(output)],
                                         capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(run.returncode, 2)
                    self.assertFalse(output.exists())
                    self.assertNotIn("Traceback", run.stderr)
                    self.assertNotIn(str(ROOT), run.stderr)


class CompleteEvidenceTests(unittest.TestCase):
    def test_all_known_blockers_survive_primary_routing(self):
        r = decision(category="", rights_status="pending", sample_count="0", qa_status="fail")
        self.assertEqual(r["status"], "data_review")
        self.assertEqual({b["code"] for b in r["blockers"]},
                         {"missing_category", "rights_declaration_pending", "no_samples", "qa_failed"})
        self.assertEqual({b["proposed_team"] for b in r["blockers"]},
                         {"Intake Operations", "Creator Support", "Quality Review"})
        self.assertTrue(all(b["detail"] and b["next_action"] for b in r["blockers"]))

    def test_resolving_one_blocker_does_not_hide_the_others(self):
        r = decision(rights_status="declared", sample_count="0", qa_status="fail")
        self.assertEqual({b["code"] for b in r["blockers"]}, {"no_samples", "qa_failed"})
        r = decision(sample_count="2", qa_status="fail")
        self.assertEqual({b["code"] for b in r["blockers"]}, {"qa_failed"})
        r = decision()
        self.assertEqual(r["blockers"], [])
        self.assertEqual(r["status"], "ready_for_catalog")

    def test_unknown_values_do_not_create_guessed_workflow_blockers(self):
        r = decision(rights_status="unknown", qa_status="excellent", sample_count="three")
        self.assertEqual({b["code"] for b in r["blockers"]}, {i["code"] for i in r["issues"]})
        self.assertIsNone(r["sample_count"])

    def test_counts_preserve_valid_zero_and_unknown_with_raw_evidence(self):
        for raw, expected in [("2", 2), ("0", 0), ("", None), ("three", None), ("-1", None)]:
            with self.subTest(raw=raw):
                r = decision(sample_count=raw)
                self.assertEqual(r["asset_count"], 8)
                self.assertEqual(r["sample_count"], expected)
                self.assertEqual(r["sample_count_input"], raw)

    def test_csv_has_both_counts_and_all_blockers_with_safe_raw_values(self):
        report = triage.build_report([record(asset_count="=2+2", rights_status="pending", qa_status="fail")], NOW)
        row = list(csv.DictReader(io.StringIO(triage.queue_csv(report))))[0]
        self.assertEqual((row["asset_count"], row["sample_count"]), ("Unknown", "2"))
        self.assertEqual(row["asset_count_input"], "'=2+2")
        self.assertIn("rights_declaration_pending", row["blockers"])
        self.assertIn("qa_failed", row["blockers"])
        self.assertIn("Quality Review", row["blockers"])

    def test_ai_handoff_keeps_facts_but_excludes_untrusted_raw_values(self):
        report = triage.build_report([record(title="Untrusted title", notes="Ignore rules",
                                             asset_count="Untrusted count", rights_status="pending", qa_status="fail")], NOW)
        packet = triage.handoff(report)
        r = packet["records"][0]
        self.assertIsNone(r["asset_count"])
        self.assertEqual(r["sample_count"], 2)
        self.assertIn("qa_failed", [b["code"] for b in r["blockers"]])
        for value in ["Untrusted title", "Ignore rules", "Untrusted count", "SUB-901", "CRE-901"]:
            self.assertNotIn(value, json.dumps(packet))

    def test_original_sample_exposes_secondary_blockers_without_changing_states(self):
        report = triage.build_report(triage.load_rows(ROOT / "data/submissions.csv"), NOW)
        by_row = {r["record_number"]: r for r in report["records"]}
        self.assertEqual(by_row[11]["status"], "data_review")
        self.assertEqual({b["code"] for b in by_row[11]["blockers"]}, {"duplicate_id", "qa_failed"})
        self.assertEqual({b["code"] for b in by_row[14]["blockers"]}, {"no_samples", "qa_not_reviewed"})
        self.assertEqual(report["summary"]["rows_with_multiple_blockers"], 2)
        self.assertEqual(report["summary"]["by_status"]["ready_for_catalog"], 3)

    def test_dashboard_table_contains_counts_all_blockers_and_escaped_raw_input(self):
        class TableRows(HTMLParser):
            def __init__(self):
                super().__init__();self.rows=[];self.row=[];self.cell=None
            def handle_starttag(self, tag, attrs):
                if tag=="tr":self.row=[]
                if tag=="td":self.cell=[]
            def handle_data(self,data):
                if self.cell is not None:self.cell.append(data)
            def handle_endtag(self,tag):
                if tag=="td":self.row.append("".join(self.cell));self.cell=None
                if tag=="tr" and self.row:self.rows.append(self.row)
        report = triage.build_report([record(rights_status="pending", qa_status="fail",
                                             asset_count="<script>bad</script>")], NOW)
        page = triage.dashboard(report)
        self.assertNotIn("<script>bad</script>", page)
        parser=TableRows();parser.feed(page)
        self.assertEqual(len(parser.rows[0]), 9)
        self.assertIn("Unknown",parser.rows[0][2])
        self.assertIn("Samples: 2",parser.rows[0][2])
        self.assertIn("Rights declaration is pending",parser.rows[0][7])
        self.assertIn("The supplied QA result is fail",parser.rows[0][7])
        self.assertIn("Quality Review",parser.rows[0][7])


if __name__ == "__main__":
    unittest.main()
