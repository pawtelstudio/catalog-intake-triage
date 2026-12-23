# Catalog Intake Triage

**A CSV of submissions goes in. A sorted review queue comes out, with the blocker, the team and the next step for every record.**

[Try the interactive demo](https://pawtelstudio.github.io/pawtelstudio/catalog.html) · [Decision rules](docs/acceptance.md) · [Process and fields](docs/process.md)

A fictional marketplace receives packs of digital designs. Some are urgent, some are incomplete, some have disputed rights. The script keeps two questions apart: how soon does this need attention, and is it ready? A close deadline never makes an incomplete pack ready.

```mermaid
flowchart LR
    A[CSV changes] --> B[Tests run]
    B --> C[Script checks every record]
    C --> D[Queue, dashboard and summary]
    D --> E[A person decides]
```

## What runs automatically

On every push to `main`, [the workflow](.github/workflows/triage.yml) runs the tests, rebuilds the queue from `data/submissions.csv` and adds a list of urgent records to the run page. The full dashboard and queue are attached to the run as `review-queue`.

It stops there on purpose. Nothing is published, assigned or sent.

## What the sample shows

| Result for 20 fictional records | Records |
|---|---:|
| Data needs correcting | 11 |
| Rights review | 1 |
| Waiting for the creator | 2 |
| QA rework | 1 |
| QA review | 2 |
| Ready for a human catalog check | 3 |

Four records are urgent, and only one of those is ready. Record 3 is overdue but still waits for a rights declaration. Record 7 has no deadline, so the script leaves its urgency open instead of guessing. Records 10 and 11 share an ID, so both stop for review.

## Run it yourself

You need Python 3.10 or newer. There is nothing else to install.

```sh
python triage.py --input data/submissions.csv --as-of 2026-12-04T12:00:00Z --out runs/demo
python -m unittest discover -s tests
```

Open `runs/demo/dashboard.html` in a browser. On Windows, `py -3` can replace `python`. The script never overwrites a result, so choose a new folder name for each run.

| File | What it is for |
|---|---|
| `dashboard.html` | The queue with filters and search, works offline |
| `queue.csv` | The same queue for a spreadsheet |
| `report.json` | Every decision with its reasons |
| `handoff.json` | Facts for an optional AI-written update, without titles or notes |

## Where AI fits

The decisions come from fixed rules, not from a model, so the same input always gives the same result. AI can help afterwards: [this prompt and example](docs/ai-handoff.md) turn `handoff.json` into a short team update that a person checks.

## Limits

- All records, teams and rules are invented, including the 4 and 24 hour urgency bands.
- The script reads a rights or QA status. It does not verify rights or look at the designs.
- This is a small prototype. No time savings or production results are claimed.

## Credits

[Pawtel Studio](https://github.com/pawtelstudio) set the goal, privacy limits and checks. An AI assistant proposed the fictional scenario and rules and wrote the code, tests and documentation.

No open-source license has been selected.
