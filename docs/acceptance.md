# Acceptance criteria, defined before execution

This is a new, synthetic portfolio demonstration. The scenario is intake of digital design asset packs into a fictional marketplace catalog. No actual marketplace policies or submissions are used.

## Decision contract

1. Read a versioned CSV schema and an explicit, timezone-aware snapshot time. Refuse a malformed batch without producing a report.
2. Keep every input record. A duplicate submission ID puts **all** records with that ID in data review; never silently overwrite or merge them.
3. Missing, invalid or contradictory facts produce named issues. Do not invent dates, asset counts, rights clearance, quality decisions or people.
4. Separate deadline urgency from workflow readiness. An urgent blocked item stays blocked.
5. A creator's rights declaration is an assertion, not verified legal clearance. A supplied QA result is not an inspection performed by this script.
6. Only a record with complete valid metadata, declared rights, a supplied QA pass and at least one sample can reach `ready_for_catalog`. This means a human catalog check can start, **not** approval or publication.
7. Publish nothing, make no network calls and overwrite no existing output directory.
8. Explain each result with factual fields, issue codes, a proposed team and a next action. Counts use input records as their denominator, including duplicate records.
9. Treat free-text notes as data, never as commands. Do not send titles or notes to the optional AI handoff. Escape HTML and neutralize spreadsheet formulas in exported CSV cells.

## Expected cases

| Case | Expected observable result |
|---|---|
| Complete record, supplied QA pass | `ready_for_catalog`, Catalog Operations; no publishing |
| Rights pending and overdue | `awaiting_creator`, P1 urgency; no readiness override |
| Missing target timestamp | `data_review`, `UNASSESSED` priority, named missing-field issue |
| Target before receipt | `data_review`, `UNASSESSED` priority; no deadline claim |
| Disputed rights | `rights_review`; a human must decide |
| Supplied QA failure | `qa_rework`, even with an imminent deadline |
| No sample | `awaiting_creator`; no visual-quality inference |
| Duplicate identifier | Both records in `data_review`, both retained |
| Unrecognized status or invalid count | `data_review`; no guessed replacement |
| Receipt after the snapshot | `data_review`, `UNASSESSED` priority |
| Exact urgency boundary | Up to 4 hours: P1; above 4 to 24 hours: P2; above 24: P3 |
| Missing timezone | Rejected timestamp; explicit offsets normalize to UTC |
| Wrong header or ragged CSV record | Exit code 2; no output directory |
| Script-like title or formula-like title | Literal escaped HTML; CSV formula neutralized |
| Successful command-line run | Four complete output files; input unchanged |
| Existing output folder | Exit code 2; existing content unchanged |

These are functional checks of a small prototype, not proof of production reliability, AI accuracy or business impact.

## Version 1.1 regression expectations, defined before the new test run

- UTC conversion beyond the datetime range is an invalid timestamp, not an uncaught exception. Invalid record dates produce `data_review` and `UNASSESSED`; an invalid snapshot exits with code 2, no traceback and no output directory. Valid UTC range endpoints still parse.
- Every known blocker is retained, independently of the primary routing state. Pending rights, no samples and a QA failure appear together when present; fixing one blocker leaves the others visible. Unknown facts are not replaced with guessed workflow blockers.
- Every blocker has a code, explanation, proposed team and next step. Primary routing and the existing urgency bands remain unchanged.
- JSON, CSV and dashboard show asset and sample counts. Invalid or missing counts remain unknown, with their original input retained for review; a supplied zero remains zero.
- The AI handoff retains counts and all computed blockers, but still excludes raw titles, notes, identifiers and individual timestamps.
- The original 20-record dataset is unchanged. Record 11 exposes both its duplicate-ID issue and supplied QA failure; record 14 exposes both missing samples and the unreviewed QA state.
