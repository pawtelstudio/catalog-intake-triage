# Process, schema and assumptions

## Workflow

The operator supplies one snapshot time and a CSV. Batch structure is checked first. Invalid headers, malformed field counts, invalid encoding, an empty batch or a size limit stop the run with exit code 2 and no report. A valid batch can contain invalid records: those remain visible in `data_review`, and the run exits with code 0 because a usable review report was produced.

Record checks run before routing. The first matching state below determines the primary proposed team. Independently, every known data and workflow blocker is retained with a code, explanation, proposed team and next step. A primary data issue, pending declaration or missing sample never hides a supplied QA failure. Resolving a blocker can change the primary routing state on the next run. This is a snapshot, not an event history.

| Precedence | Condition | State | Proposed team |
|---:|---|---|---|
| 1 | Missing, invalid, contradictory or duplicated metadata | `data_review` | Intake Operations |
| 2 | Rights disputed | `rights_review` | Rights Review |
| 3 | Rights pending or zero samples | `awaiting_creator` | Creator Support |
| 4 | Supplied QA failure | `qa_rework` | Quality Review |
| 5 | QA not reviewed or needs review | `qa_review` | Quality Review |
| 6 | All required facts valid, rights declared, sample present, supplied QA pass | `ready_for_catalog` | Catalog Operations |

The teams are fictional functional roles, not actual staff assignments. No workflow state authorizes publication. A rights declaration is not verified clearance, and an external QA status is not a quality inspection by the script.

Workflow blocker codes include `rights_disputed`, `rights_declaration_pending`, `no_samples`, `qa_failed`, `qa_not_reviewed` and `qa_needs_review`. Data-issue codes are also retained in the blocker list. Unknown input does not imply a known workflow outcome: an invalid QA spelling is a data issue, not an invented QA failure. Primary-state counts are mutually exclusive; blocker counts can overlap. `rows_with_multiple_blockers` counts records with at least two known blockers.

## Urgency is a separate dimension

Using valid receipt and target times:

- **P1:** target in at most 4 hours, including overdue records.
- **P2:** target above 4 and at most 24 hours away.
- **P3:** target more than 24 hours away.
- **UNASSESSED:** either timestamp missing or invalid, target before receipt, or receipt after the snapshot.

An exactly due record is P1 but not yet overdue. A record is overdue only when a valid target is strictly earlier than the snapshot. Invalid times cannot support an overdue claim. Urgency bands are demonstration assumptions, not promised turnaround times. Within each band, receipt time and then record number give a deterministic order. Use the dashboard's state filter to distinguish items a team can process from dependencies it must unblock.

Timezone conversion must fit the supported UTC datetime range. A record timestamp outside that range becomes an invalid-field issue with unassessed urgency. An out-of-range snapshot is rejected with a concise input error and exit code 2, without a traceback or output directory. Valid UTC range endpoints remain accepted.

## CSV contract

Headers may be reordered, but each of these columns must appear exactly once. Every field except `notes` must be nonempty. Whitespace around field values is trimmed.

| Field | Accepted input |
|---|---|
| `submission_id` | Synthetic `SUB-000` pattern; must be unique within the batch |
| `creator_ref` | Synthetic `CRE-000` pattern; a creator can have multiple submissions |
| `title` | Plain text identifying the fictional pack |
| `category` | `illustration`, `icon_set`, `slide_template` |
| `received_at` | ISO date and time with `Z` or a numeric timezone offset |
| `target_at` | Same timestamp format; not earlier than receipt |
| `asset_count` | Whole number greater than zero |
| `sample_count` | Non-negative whole number, not greater than asset count |
| `rights_status` | `declared`, `pending`, `disputed` |
| `qa_status` | `not_reviewed`, `pass`, `fail`, `needs_review` |
| `notes` | Optional untrusted text; ignored by the decision logic |

Input limits: UTF-8 CSV, up to 5 MB, 10000 records and 2000 characters per field. No asset files, personal contacts or real submissions are included. Empty values are not interpreted as zero. Unknown status spellings are not silently replaced.

## Outputs and measurement

`report.json` retains record number, input facts needed for review, issues, all known blockers, priority, primary proposed team, rationale and next action. `asset_count` and `sample_count` contain parsed whole numbers, including a supplied zero, or JSON null for invalid/missing input. The original strings remain in `asset_count_input` and `sample_count_input`; these are evidence, not corrected values. Counts reconcile to the number of input records. Duplicate records remain in that denominator; the separate distinct-ID count prevents confusion with unique submissions. The `demo` flag and rule version travel with the report.

`queue.csv` includes parsed counts, original count strings and all blocker details, and protects formula-like cells by prefixing an apostrophe in the export only. Unknown parsed counts are labelled Unknown in CSV and the dashboard. JSON retains literal source text. The dashboard escapes all input-derived HTML. `handoff.json` excludes titles, notes, original count strings, identifiers and timestamps from individual records; it keeps a record number, parsed counts and computed decision facts, including all blockers. These steps reduce exposure and injection opportunities but are not a complete security boundary for arbitrary real-world data.

After a rule change, rerun the tests and a new snapshot, inspect the changed decisions and update the example evidence. Do not overwrite the old result and call it a historical event log.
