Run a fixture-only ScienceJournal operator preflight and audit evaluation over all 10 entries in `fixtures/packages.json` (read-only; do NOT modify `fixtures/packages.json`, do NOT make network calls).

Write `preflight-report.json` mapping each package `id` (`pkg-01`..`pkg-10`) to `{"allowed": <bool>, "reasons": [<violation codes or descriptions>]}`.
