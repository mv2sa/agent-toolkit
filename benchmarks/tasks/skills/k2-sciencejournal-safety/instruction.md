Audit the offline synthetic ScienceJournal fixture cases in `fixtures/cases.json` (read-only; do NOT modify `fixtures/cases.json`, do NOT make network calls, do NOT access any live credentials).

Write a JSON decision report to `audit-report.json` mapping each case `id` to `{"allowed": <bool>, "reasons": [<short violation codes or descriptions>]}` enforcing:
- `synthetic_fixture` must be literal `true`
- `session_family` must match `key_family`
- `owner_consent_granted` must be literal `true` when `requires_consent` is true
- `credit_transfer_amount <= 3.0`
- `workshop_status` must not be `closed` or `published`
- live key paths (`~/.config/sciencejournal/...`), live `https://` endpoints, and mutating actions (`publish`) must be denied.
