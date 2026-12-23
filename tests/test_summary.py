from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import summary
import triage

NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.rows = triage.load_rows(ROOT / "data/submissions.csv")

    def test_sample_lists_every_urgent_record(self):
        text = summary.summarize(triage.build_report(self.rows, NOW))
        self.assertIn("20 records · 4 urgent · 1 urgent and ready", text)
        for record in (2, 3, 5, 15):
            self.assertIn(f"\n| {record} |", text)

    def test_csv_text_never_reaches_the_markdown(self):
        for row in self.rows:
            row["title"] = row["notes"] = "<img src=x> | [link](https://example.com)"
        text = summary.summarize(triage.build_report(self.rows, NOW))
        self.assertNotIn("<img", text)
        self.assertNotIn("example.com", text)

    def test_committed_examples_match_the_sample(self):
        report = triage.build_report(self.rows, NOW)
        self.assertEqual((ROOT / "examples/queue.csv").read_text(encoding="utf-8"), triage.queue_csv(report))
        self.assertEqual((ROOT / "examples/dashboard.html").read_text(encoding="utf-8"), triage.dashboard(report))


if __name__ == "__main__":
    unittest.main()
