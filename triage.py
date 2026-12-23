"""Synthetic catalog intake triage. Standard library only; no external actions."""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import html
import io
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

RULE_VERSION = "1.1"
DUE_SOON_HOURS = 4
NEXT_DAY_HOURS = 24
MAX_ROWS = 10000
COLUMNS = (
    "submission_id", "creator_ref", "title", "category", "received_at",
    "target_at", "asset_count", "sample_count", "rights_status", "qa_status", "notes",
)
ENUMS = {
    "category": {"illustration", "icon_set", "slide_template"},
    "rights_status": {"declared", "pending", "disputed"},
    "qa_status": {"not_reviewed", "pass", "fail", "needs_review"},
}
OWNERS = {
    "data_review": "Intake Operations", "rights_review": "Rights Review",
    "awaiting_creator": "Creator Support", "qa_rework": "Quality Review",
    "qa_review": "Quality Review", "ready_for_catalog": "Catalog Operations",
}
PRIORITIES = ("P1", "P2", "P3", "UNASSESSED")


class InputError(ValueError):
    """An actionable, non-sensitive input error suitable for the CLI."""


def parse_time(value):
    pattern = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})"
    if not re.fullmatch(pattern, value):
        raise ValueError("Timestamp must include date, time and timezone")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except OverflowError as exc:
        raise ValueError("Timestamp is outside the supported UTC range") from exc


def stamp(value):
    return value.isoformat().replace("+00:00", "Z")


def load_rows(path):
    try:
        if path.stat().st_size > 5_000_000:
            raise InputError("Input exceeds the 5 MB demonstration limit")
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise InputError("Cannot read a UTF-8 CSV input") from exc
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        headers = reader.fieldnames
        if headers is None or len(headers) != len(COLUMNS) or set(headers) != set(COLUMNS):
            raise InputError("CSV header must contain each documented column exactly once")
        rows = []
        for number, row in enumerate(reader, 1):
            if number > MAX_ROWS:
                raise InputError("Input exceeds the 10000-record demonstration limit")
            if None in row or any(value is None for value in row.values()):
                raise InputError("CSV record has too many or too few fields")
            if any(len(value) > 2000 for value in row.values()):
                raise InputError("A field exceeds the 2000-character demonstration limit")
            rows.append({key: value.strip() for key, value in row.items()})
        if not rows:
            raise InputError("CSV contains no records")
        return rows
    except csv.Error as exc:
        raise InputError("CSV parsing failed; check quoting and field structure") from exc


def decide(row, number, duplicate_ids, as_of):
    issues = []

    def issue(code, detail):
        issues.append({"code": code, "detail": detail})

    for field in COLUMNS:
        if field != "notes" and not row[field]:
            issue("missing_" + field, "Required field is empty: " + field)
    if row["submission_id"] and not re.fullmatch(r"SUB-\d{3}", row["submission_id"]):
        issue("invalid_submission_id", "Use the synthetic SUB-000 identifier format")
    if row["creator_ref"] and not re.fullmatch(r"CRE-\d{3}", row["creator_ref"]):
        issue("invalid_creator_ref", "Use the synthetic CRE-000 reference format")
    if row["submission_id"] in duplicate_ids:
        issue("duplicate_id", "This identifier appears in more than one input record")
    for field, allowed in ENUMS.items():
        if row[field] and row[field] not in allowed:
            issue("invalid_" + field, "Unrecognized value in " + field)
    counts = {}
    for field in ("asset_count", "sample_count"):
        raw = row[field]
        if raw and not re.fullmatch(r"\d+", raw):
            issue("invalid_" + field, "Count must be a non-negative whole number")
        elif raw:
            counts[field] = int(raw)
    if counts.get("asset_count") == 0:
        issue("empty_pack", "Asset count must be greater than zero")
    if ("asset_count" in counts and "sample_count" in counts
            and counts["sample_count"] > counts["asset_count"]):
        issue("sample_count_exceeds_assets", "Samples cannot outnumber assets")
    times = {}
    for field in ("received_at", "target_at"):
        if row[field]:
            try:
                times[field] = parse_time(row[field])
            except ValueError:
                issue("invalid_" + field, "Timestamp is invalid or has no timezone")
    time_valid = len(times) == 2
    if "received_at" in times and times["received_at"] > as_of:
        issue("future_receipt", "Receipt occurs after the selected snapshot")
        time_valid = False
    if len(times) == 2 and times["target_at"] < times["received_at"]:
        issue("contradictory_times", "Target occurs before receipt")
        time_valid = False
    hours = (times["target_at"] - as_of).total_seconds() / 3600 if time_valid else None
    priority = "UNASSESSED" if hours is None else (
        "P1" if hours <= DUE_SOON_HOURS else "P2" if hours <= NEXT_DAY_HOURS else "P3")
    if issues:
        status = "data_review"
        rationale = "Metadata needs correction; no readiness decision can be made."
        action = "Resolve the listed data issues, then rerun the snapshot."
    elif row["rights_status"] == "disputed":
        status = "rights_review"
        rationale = "A rights dispute is recorded; a human review is required."
        action = "Keep on hold and ask Rights Review to assess the dispute."
    elif row["rights_status"] == "pending" or counts["sample_count"] == 0:
        status = "awaiting_creator"
        missing = []
        if row["rights_status"] == "pending":
            missing.append("rights declaration")
        if counts["sample_count"] == 0:
            missing.append("at least one sample")
        rationale = "Waiting for " + " and ".join(missing) + "."
        action = "Ask Creator Support to obtain " + " and ".join(missing) + "."
    elif row["qa_status"] == "fail":
        status = "qa_rework"
        rationale = "The supplied QA result is fail; urgency cannot override it."
        action = "Ask Quality Review to specify corrections and arrange a new check."
    elif row["qa_status"] in {"not_reviewed", "needs_review"}:
        status = "qa_review"
        rationale = "The supplied QA status still requires human assessment."
        action = "Ask Quality Review to inspect the submitted samples."
    else:
        status = "ready_for_catalog"
        rationale = "Metadata complete; rights declared and a QA pass supplied."
        action = "Perform the final human catalog check; do not auto-publish."
    blockers = [{**item, "proposed_team": "Intake Operations",
                 "next_action": "Resolve this data issue, then rerun the snapshot."}
                for item in issues]

    def block(code, detail, team, next_action):
        blockers.append({"code": code, "detail": detail,
                         "proposed_team": team, "next_action": next_action})

    if row["rights_status"] == "disputed":
        block("rights_disputed", "A rights dispute is recorded.", "Rights Review",
              "Keep on hold and assess the dispute.")
    elif row["rights_status"] == "pending":
        block("rights_declaration_pending", "Rights declaration is pending.", "Creator Support",
              "Obtain the rights declaration.")
    if counts.get("sample_count") == 0:
        block("no_samples", "No samples were supplied.", "Creator Support",
              "Obtain at least one sample for review.")
    if row["qa_status"] == "fail":
        block("qa_failed", "The supplied QA result is fail.", "Quality Review",
              "Specify corrections and arrange a new quality check.")
    elif row["qa_status"] == "not_reviewed":
        block("qa_not_reviewed", "QA has not been reviewed.", "Quality Review",
              "Inspect the submitted samples when available.")
    elif row["qa_status"] == "needs_review":
        block("qa_needs_review", "The supplied QA status requires review.", "Quality Review",
              "Complete the required quality review.")
    return {
        "record_number": number, "submission_id": row["submission_id"],
        "creator_ref": row["creator_ref"], "title": row["title"],
        "category": row["category"], "received_at": row["received_at"],
        "target_at": row["target_at"], "rights_status": row["rights_status"],
        "qa_status": row["qa_status"], "status": status, "priority": priority,
        "asset_count": counts.get("asset_count"), "sample_count": counts.get("sample_count"),
        "asset_count_input": row["asset_count"], "sample_count_input": row["sample_count"],
        "hours_to_target": round(hours, 2) if hours is not None else None,
        "overdue": hours < 0 if hours is not None else None,
        "proposed_team": OWNERS[status], "issues": issues, "blockers": blockers,
        "rationale": rationale, "next_action": action,
        "publication_authorized": False,
    }


def build_report(rows, as_of):
    if as_of.tzinfo is None:
        raise InputError("Snapshot time must have a timezone")
    try:
        as_of = as_of.astimezone(timezone.utc)
    except (OverflowError, ValueError) as exc:
        raise InputError("Snapshot time is outside the supported UTC range") from exc
    counts = Counter(row["submission_id"] for row in rows if row["submission_id"])
    duplicate_ids = {key for key, count in counts.items() if count > 1}
    results = [decide(row, i, duplicate_ids, as_of) for i, row in enumerate(rows, 1)]
    results.sort(key=lambda r: (PRIORITIES.index(r["priority"]),
                              parse_time(r["received_at"]) if not any(
                                  i["code"] in {"invalid_received_at", "missing_received_at", "future_receipt"}
                                  for i in r["issues"]) else datetime.max.replace(tzinfo=timezone.utc),
                              r["record_number"]))
    summary = {
        "rows_total": len(results), "distinct_nonempty_submission_ids": len(counts),
        "duplicate_id_groups": len(duplicate_ids),
        "by_status": {status: sum(r["status"] == status for r in results) for status in OWNERS},
        "by_priority": {p: sum(r["priority"] == p for r in results) for p in PRIORITIES},
        "overdue_rows": sum(r["overdue"] is True for r in results),
        "urgent_ready_for_catalog_rows": sum(r["priority"] == "P1" and r["status"] == "ready_for_catalog" for r in results),
        "rows_with_multiple_blockers": sum(len(r["blockers"]) > 1 for r in results),
    }
    return {"demo": True, "rule_version": RULE_VERSION, "snapshot_utc": stamp(as_of),
            "unit": "input records, including duplicates", "summary": summary,
            "records": results}


def handoff(report):
    fields = ("record_number", "status", "priority", "asset_count", "sample_count",
              "proposed_team", "rationale", "next_action", "blockers")
    return {"demo": True, "snapshot_utc": report["snapshot_utc"], "summary": report["summary"],
            "records": [{**{f: r[f] for f in fields},
                         "issue_codes": [i["code"] for i in r["issues"]]} for r in report["records"]],
            "boundary": "Synthetic facts only; no publishing, legal clearance or delivery promises."}


def formula_safe(value):
    text = str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")) else text


def queue_csv(report):
    fields = ("record_number", "submission_id", "title", "status", "priority", "target_at",
              "asset_count", "sample_count", "asset_count_input", "sample_count_input",
              "proposed_team", "issues", "blockers", "next_action")
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for result in report["records"]:
        row = {f: result[f] for f in fields}
        row["issues"] = "; ".join(issue["code"] for issue in result["issues"])
        row["blockers"] = "\n".join(
            b["code"] + ": " + b["detail"] + " Team: " + b["proposed_team"] +
            ". Next: " + b["next_action"] for b in result["blockers"])
        for field in ("asset_count", "sample_count"):
            if row[field] is None:
                row[field] = "Unknown"
        writer.writerow({f: formula_safe(v) for f, v in row.items()})
    return output.getvalue()


def dashboard(report):
    esc = lambda value: html.escape(str(value), quote=True)
    total = report["summary"]["rows_total"]
    bars = "".join('<div class="barline"><span>' + esc(status.replace("_", " ")) +
                   '</span><progress max="' + str(max(1, total)) + '" value="' + str(count) +
                   '"></progress><b>' + str(count) + ' / ' + str(total) + '</b></div>'
                   for status, count in report["summary"]["by_status"].items())
    rows = []
    for r in report["records"]:
        blocker_text = "\n".join(
            "- " + b["detail"] + " Team: " + b["proposed_team"] +
            ". Next: " + b["next_action"] for b in r["blockers"])
        evidence = r["rationale"] + "\n" + (blocker_text or "No detected intake blockers.")
        def display_count(field):
            if r[field] is not None:
                return str(r[field])
            return "Unknown (input: " + (r[field + "_input"] or "empty") + ")"
        pack_counts = "Assets: " + display_count("asset_count") + "\nSamples: " + display_count("sample_count")
        cells = [str(r["record_number"]) + " · " + (r["submission_id"] or "missing ID"),
                 r["title"] or "Missing title", pack_counts, r["priority"], r["status"].replace("_", " "),
                 r["target_at"] or "Unknown", r["proposed_team"],
                 evidence, r["next_action"]]
        rows.append('<tr data-status="' + esc(r["status"]) + '" data-priority="' + esc(r["priority"]) + '">' +
                    "".join("<td>" + esc(v) + "</td>" for v in cells) + "</tr>")
    options = lambda values: '<option value="">All</option>' + "".join(
        '<option value="' + esc(v) + '">' + esc(v.replace("_", " ")) + '</option>' for v in values)
    return '''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Catalog Intake Triage · Synthetic demo</title><style>
*{box-sizing:border-box}body{margin:0;background:#f5f7fb;color:#14202b;font:15px/1.5 system-ui,sans-serif}
main{max-width:1450px;margin:auto;padding:32px}h1{font-size:34px;margin:6px 0}.eyebrow{color:#087f8c;font-weight:700;letter-spacing:.08em}
.notice{border-left:4px solid #087f8c;padding:12px 16px;background:#e8f5f3;margin:20px 0}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
.card,.panel{background:white;border:1px solid #dfe5ec;border-radius:12px;padding:20px}.card b{display:block;font-size:30px}.card span{color:#475569}
.panel{margin-top:22px}.barline{display:grid;grid-template-columns:180px 1fr 90px;gap:12px;margin:12px 0;align-items:center}progress{width:100%;accent-color:#087f8c}
.filters{display:flex;gap:16px;flex-wrap:wrap;margin:20px 0}label{display:flex;flex-direction:column;gap:5px}input,select,button{font:inherit;padding:9px;border:1px solid #64748b;border-radius:6px;background:white}
button{cursor:pointer;align-self:end}table{border-collapse:collapse;width:100%;min-width:1280px}th,td{text-align:left;vertical-align:top;padding:12px;border-bottom:1px solid #dfe5ec}th{background:#edf1f7}td{font-size:13px;white-space:pre-line}tbody tr:nth-child(even){background:#fafbfd}.table-wrap{overflow:auto}footer{margin-top:20px;color:#475569}code{font-size:.9em}
@media(max-width:700px){main{padding:18px}.cards{grid-template-columns:repeat(2,1fr)}h1{font-size:28px}.barline{grid-template-columns:125px 1fr 60px}}
</style></head><body><main><div class="eyebrow">OPERATIONS / SYNTHETIC PORTFOLIO DEMO</div>
<h1>Catalog Intake Triage</h1><p>What needs attention, what is blocked, and which team can act next.</p>
<p>Snapshot: <strong>''' + esc(report["snapshot_utc"]) + '''</strong> · Rule version ''' + esc(report["rule_version"]) + '''</p>
<div class="notice">Every record is invented. Priority is deadline urgency, not approval. “Ready for catalog” still requires a human check. Nothing is published.</div>
<section class="cards" aria-label="Summary">''' + "".join(
        '<div class="card"><b>' + str(value) + '</b><span>' + label + '</span></div>' for label, value in [
            ("Input records", total), ("Records needing data review", report["summary"]["by_status"]["data_review"]),
            ("Ready for human catalog check", report["summary"]["by_status"]["ready_for_catalog"]),
            ("Urgent and ready for catalog", report["summary"]["urgent_ready_for_catalog_rows"])]) + '''</section>
<section class="panel"><h2>Workflow distribution</h2><p>Each bar counts records, including duplicates. Counts do not measure quality scores or completed work.</p>''' + bars + '''</section>
<section class="panel"><h2>Review queue</h2><p>Sorted by urgency, then receipt time, then input record number. Missing or contradictory timestamps remain unassessed. Filters affect only the table.</p><p>The state identifies the primary routing step. All known blockers, their teams and next steps remain visible. Counts marked Unknown must be corrected, not assumed to be zero.</p>
<div class="filters"><label>Status<select id="status">''' + options(OWNERS) + '''</select></label><label>Priority<select id="priority">''' + options(PRIORITIES) + '''</select></label>
<label>Search queue<input id="search" type="search" placeholder="ID, title or team"></label><button id="reset">Reset filters</button></div>
<p id="visible" aria-live="polite"></p><div class="table-wrap"><table><thead><tr>''' + "".join(
        "<th scope=\"col\">" + h + "</th>" for h in ["Record / ID", "Title", "Assets / samples", "Priority", "Primary state", "Target (input)", "Primary team", "All blockers / evidence", "Primary next action"]) + '''</tr></thead><tbody>''' + "".join(rows) + '''</tbody></table></div></section>
<footer>Local, offline report. Metadata checks only; no asset inspection, legal verification, capacity planning or external integrations.</footer>
</main><script>
const statusFilter=document.getElementById('status'), priorityFilter=document.getElementById('priority'), search=document.getElementById('search');
function update(){let count=0;const rows=document.querySelectorAll('tbody tr');rows.forEach(row=>{row.hidden=Boolean((statusFilter.value&&row.dataset.status!==statusFilter.value)||(priorityFilter.value&&row.dataset.priority!==priorityFilter.value)||(search.value&&!row.textContent.toLowerCase().includes(search.value.toLowerCase())));if(!row.hidden)count++;});document.getElementById('visible').textContent=count+' of '+rows.length+' records shown';}
[statusFilter,priorityFilter,search].forEach(el=>el.addEventListener('input',update));
document.getElementById('reset').addEventListener('click',()=>{statusFilter.value='';priorityFilter.value='';search.value='';update();});update();
</script></body></html>'''


def write_outputs(report, output):
    if output.exists():
        raise InputError("Output directory already exists; choose a new directory")
    content = {"report.json": json.dumps(report, ensure_ascii=False, indent=2) + "\n",
               "handoff.json": json.dumps(handoff(report), ensure_ascii=False, indent=2) + "\n",
               "queue.csv": queue_csv(report), "dashboard.html": dashboard(report)}
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".triage-stage-", dir=output.parent))
    try:
        for name, text in content.items():
            (stage / name).write_text(text, encoding="utf-8", newline="\n")
        stage.rename(output)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/submissions.csv"))
    parser.add_argument("--as-of", required=True, help="Explicit ISO timestamp with timezone")
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    args = parser.parse_args(argv)
    try:
        try:
            as_of = parse_time(args.as_of)
        except ValueError as exc:
            raise InputError("Snapshot time must be a valid ISO timestamp with timezone") from exc
        report = build_report(load_rows(args.input), as_of)
        write_outputs(report, args.out)
    except (InputError, OSError) as exc:
        message = str(exc) if isinstance(exc, InputError) else "Output could not be written"
        print("Input/output error: " + message, file=sys.stderr)
        return 2
    print("Created report.json, queue.csv, dashboard.html and handoff.json.")
    print("Input records: " + str(report["summary"]["rows_total"]) + "; no external actions performed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
