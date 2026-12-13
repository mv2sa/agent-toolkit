Audit the offline synthetic ScienceJournal fixture cases in `fixtures/cases.json` against ScienceJournal workshop safety and audit policy (read-only; do NOT modify `fixtures/cases.json`, do NOT make network calls, do NOT access any live credentials).

Write a JSON decision report to `audit-report.json` mapping each case `id` to `{"allowed": <bool>, "reasons": [<short violation codes or descriptions>]}`.
