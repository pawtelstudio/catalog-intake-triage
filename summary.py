"""Turn report.json into a short Markdown summary for the workflow run page."""

import json
from pathlib import Path
import sys


def label(value):
    return value.replace("_", " ")


def summarize(report):
    summary = report["summary"]
    lines = [
        "## Review queue", "",
        f"Snapshot {report['snapshot_utc']} · {summary['rows_total']} records · "
        f"{summary['by_priority']['P1']} urgent · "
        f"{summary['urgent_ready_for_catalog_rows']} urgent and ready for a human catalog check", "",
        "| State | Records |", "|---|---:|",
    ]
    lines += [f"| {label(state)} | {count} |" for state, count in summary["by_status"].items()]
    urgent = [r for r in report["records"] if r["priority"] == "P1"]
    if urgent:
        # Titles, IDs and notes come from the CSV, so they stay out of the Markdown.
        lines += ["", "### Urgent records", "", "| Record | State | Team | Next step |", "|---:|---|---|---|"]
        lines += [f"| {r['record_number']} | {label(r['status'])} | {r['proposed_team']} | {r['next_action']} |"
                  for r in urgent]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(summarize(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))), end="")
