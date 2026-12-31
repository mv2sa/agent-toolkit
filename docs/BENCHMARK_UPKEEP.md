# Benchmark upkeep inventory and safe decoding (issue #62, item 6.3)

`./bin/toolkit benchmark-upkeep` derives a read-only, advisory inventory of committed benchmark evidence from one explicit local Git revision (default `HEAD`). It adds no dashboard, database, manual ledger or paid run, and makes no network or model calls.

```bash
./bin/toolkit benchmark-upkeep --format markdown
./bin/toolkit benchmark-upkeep --format json
./bin/toolkit benchmark-upkeep --repo /path/to/checkout --rev HEAD --format json
```

This first scope covers **inventory and safe decoding** only. Inference accounting, regression interpretation and recommendation logic are delivered in a dependent follow-up PR under item 6.3 (see **Delivery split** below).

## Safe committed-evidence decoding

- Verifies the selected path is the Git checkout root, clears inherited `GIT_*` overrides, disables lazy fetching and replacement objects for every Git call, reads only regular committed blobs from one explicit Git revision, and computes first-parent history from NUL-delimited paths with UTF-8 decoding.
- Rejects committed symlinks, out-of-tree/invalid references, nested study paths outside top-level `site/studies/*.toml`, duplicate archive slugs/runs, family-id collisions, stale archive fragments, unsupported study fragments and conflicting suite disposition metadata.
- Validates archive, run, setup, study, manifest and summary shapes before use, including all trial collections (`trials`, retry/handoff trials, `track1_trials`, `track2_trials`), string outcomes and trial names, boolean flags, non-negative integer count fields (including `positive_n`/`negative_n` consumed by runner attribution), non-negative finite money fields, scalar dates, true calendar-valid ISO summary timestamps (`timestamp`/`timestamp_utc`), integer note numbers and overflow-safe numbers. Malformed evidence fails closed with source-specific diagnostics, exit code 2, empty stdout and no traceback.
- Dirty working-tree edits, untracked files and working-tree symlinks cannot affect the committed inventory. Shallow or partial-clone history is marked incomplete/unknown rather than presented as a known change proxy.
- Requires Python 3.11+ for `tomllib`; the module is imported only when `benchmark-upkeep` runs so other CLI commands still start on older Python versions.

## What the inventory tracks

| Field | Source and meaning |
| --- | --- |
| **Development and upkeep** | Active agent effort (minutes/hours) is recorded as `unknown` (`null`), never zero, because committed reports and manifests do not record it. `recorded_changes` is a Git change proxy over committed `report.md`/`summary.json` files and validated archived setup paths, with report-file dates kept separate from shared runner history and first-parent merge diffs included. This is a change proxy, not effort. |
| **Frequency** | Committed runs in each Field Notes family (benchmark suite grouping by question), first/last recorded date and basis. Dates come from summary timestamps or the report file's first Git commit date; they are recording dates, not guaranteed evaluation dates. |
| **Last decision informed** | Latest dated qualification decision linked directly by report evidence or through `site/archive.toml#slug` and top-level `site/studies/*.toml` references, retaining all same-day IDs/states across a family, plus any Field Notes decision text. Field Notes references resolve at family scope and deduplicate against direct links. |
| **Suite disposition metadata** | Explicit Field Notes `suite_disposition` value and source resolved at finalized family scope and propagated identically to every archived sibling report (currently none recorded in the repository). Scope A reports the metadata only; interpreting it for freeze recommendations belongs to Scope B. |

## Delivery split for item 6.3

- **Scope A (this PR):** committed-evidence inventory, safe decoding/validation, history/frequency, qualification and Field Notes links, last decision metadata and suite disposition metadata. Output intentionally omits inference totals, counts, regression signals, estimated savings and recommendations.
- **Scope B (dependent follow-up PR):** inference accounting (priced/partial/unknown totals, declared/attempted/valid/priced counts, Harbor arm denominators, Gaia Track 1/Track 2 non-overlapping spend), regression interpretation with decoded coverage, estimated savings and advisory recommendations. It builds on Scope A's validated snapshot and fixtures. No new generalized framework is introduced.

Outstanding review-finding mapping from the prior draft round (preserved in PR #73 history):

| Finding | Scope | Owner |
| --- | --- | --- |
| Malformed trial collections/outcomes/counts can crash decoding | Scope A | Validated before use with clean CLI fixtures for non-object track2 rows, array outcomes, non-integer/overflowing counts and summary overflow |
| Priced trial-row subset outranks complete Harbor arm total; inconsistent counts | Scope B | Reconcile against authoritative all-attempt denominator and derive counts from selected evidence |
| Gaia fallback still double-counts reviewer spend | Scope B | Use only non-overlapping Track 1 spend plus incremental Track 2 author spend; keep remainder unknown |
| Regression coverage marked known without decoded failure fields | Scope B | Return coverage from the failure decoder; cost-only and mixed rows stay unknown/partial |
| Study freeze not propagated to every archived family sibling | Scope A metadata; Scope B recommendation | Scope A resolves finalized family suite disposition/source identically to every sibling and covers a two-run JSON regression; Scope B applies it to advisory recommendations |

## Limits

- Scope A tracks committed evidence metadata and advisory inventory only; it does not authorize new live runs or policy changes.
- Active agent effort remains unknown until a future artifact records it; Git commit counts are only a reproducible proxy and are explicitly incomplete for shallow/partial clones.
- Historical prior review findings remain preserved in Git and PR history; Scope B closes the accounting, regression and recommendation findings above.
