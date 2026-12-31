# Benchmark development, upkeep and retirement tracking

`./bin/toolkit benchmark-upkeep` derives a read-only, advisory upkeep inventory from committed evidence in one explicit local Git revision (default `HEAD`). It adds no dashboard, database, manual ledger or paid run, and makes no network or model calls:

```bash
./bin/toolkit benchmark-upkeep --format markdown
./bin/toolkit benchmark-upkeep --format json
./bin/toolkit benchmark-upkeep --repo /path/to/checkout --rev HEAD --format json
```

The command verifies the selected path is the Git checkout root, clears inherited `GIT_*` overrides, disables lazy fetching and replacement objects for all Git calls, reads NUL-delimited history paths, and reads only regular committed blobs through Git objects. Dirty edits, untracked files, working-tree symlinks, committed symlinks and out-of-tree references cannot affect or inject evidence. Malformed archive, run, setup, study, manifest, summary, number or date records (including out-of-range integers and aggregate overflow) fail closed with source-specific diagnostics and empty stdout. Study discovery is limited to `site/studies/*.toml`, duplicate archive runs/slugs and family collisions fail closed, and every report belongs to exactly one family. Requires Python 3.11+ for `tomllib`; the module is loaded only when `benchmark-upkeep` runs so other CLI commands still start on older Python versions.

Sources: committed `benchmarks/reports/**/report.md` and `summary.json`; `manifests/skill-decisions.json`; `site/archive.toml`; `site/studies/*.toml`; and first-parent Git history of the selected revision.

## What is tracked

| Field | Source and meaning |
| --- | --- |
| **Development and upkeep** | Active agent effort (minutes/hours) is recorded as `unknown` (`null`), never zero, because committed reports and manifests do not record it. `recorded_changes` gives a Git change proxy: commits touching the committed `report.md`/`summary.json` files and validated archived setup paths, with report-file dates kept separate from shared runner history. First-parent merge diffs are defined and included; shallow or partial-clone history is marked incomplete/unknown rather than known. This is a change proxy, not effort. |
| **Inference** | Recorded trials, model routes (including map-shaped `models`, `specialist_models`, `by_model`, `matched` and `probes` records) and total estimated USD from machine-readable summary fields where present. Complete totals take precedence over partial subtotals. Declared, attempted, valid and priced counts are exposed separately; candidate attempt scope uses all-attempt counts (`total_attempts`, `valid_n + infra_errors`, declared totals) and is reconciled against declared counts and decoded pricing flags (unpriced models, missing telemetry, unpriced trigger attempts). Gaia Track 2 adds only incremental author spend to Track 1 review spend so reused reviews are not double counted. Outcome-only coverage and scored-average derivations stay partial. Missing totals are `null` with `status: unknown`; a known `$0` is `0.0`; partial subtotals stay `partial` and are listed separately in JSON and Markdown. Source precision is preserved through aggregation and rounded only for display. |
| **Frequency** | Number of committed runs in the Field Notes family (benchmark suite grouping by question), first/last recorded date and the basis. Dates come from summary timestamps or, when absent, the report file's first Git commit date (not a shared runner's creation date or another file in the report directory); they are recording dates, not guaranteed evaluation dates. Missing-trial lists and recorded zero-trial inventories remain distinct (`null` versus `0`). |
| **Last decision informed** | Latest dated qualification decision linked directly by report evidence or through `site/archive.toml#slug` and top-level `site/studies/*.toml` Field Notes references, with all same-day IDs/states retained across a family, plus any Field Notes decision text. Field Notes references resolve at family scope, deduplicate against direct links, and stale archive fragments or unsupported study fragments fail closed. Field Notes decisions without a recorded decision date stay `text_only` with `date: null`; missing links are `unknown`. |
| **Regressions caught** | Structured negative signals only: linked `rejected`, `retired` and `maintainer_exception` qualification states (including family-scope Field Notes links without invented report attribution), plus decoded summary flags such as `qualified: false`, `compact_qualifies: false`, `goals_met: false`, `improvement_threshold_met: false`, `integrity_ok: false`, `integrity_errors`, infrastructure counts (`grand_total_infra_errors`, nested arm/track/overall `infra_errors`/`infra`), `dataset_polluted: true`, `coverage_failed: true`, and failed list rows. This is an evidence-signal list, not a count of unique defects. Coverage counts only decoded fields; unsupported/model-only summaries are `unknown`, inspected reports with no negative signals are known `0`, and partial coverage is preserved in JSON and Markdown. |
| **Estimated savings** | A numeric `estimated_savings_usd` (or `savings_usd`) summary field when one is recorded; otherwise `status: unknown` with `usd: null`, a per-family `latest_recorded_run_cost` from dated runs only, and a reason. Unknown future rerun cadence and active upkeep effort are not converted into zero or invented savings. |

Unknown values are always `null`/`unknown`; they are distinct from measured zeros (for example an explicit zero cost in a summary).

## Advisory recommendations: prioritize, simplify or retire

Recommendations are advisory and never authorize runs or policy changes:

- **`keep_evidence`** - linked to a `qualified` decision or a curated Field Notes decision; keep as an evidence reference or gate and prioritize when reassessment conditions apply.
- **`reassess_bounded`** - linked to an `experimental` or `maintainer_exception` decision; keep bounded and honor recorded reassessment conditions.
- **`assess_suite`** - linked only to rejected/retired capability decisions. A capability rejection alone cannot establish suite retirement; recommend explicit suite-level assessment before changing paid rerun planning.
- **`freeze_evidence`** - only when explicit suite-level evidence records `suite_disposition = "freeze"` on the Field Notes family/study record. Suite disposition is resolved once at family scope with its source retained independently of explanatory text, so a study freeze agrees with its family and archived report. Retain reports, runners and fixtures for reproduction; reopening requires new evidence under the normal proposal and approval gates.
- **`needs_decision_link`** - no structured qualification or Field Notes decision link; review and link the decision before further benchmark spend.

Current committed evidence has no explicit suite-level freeze record: `lean-delegation` and `research-skills` remain advisory `assess_suite` because rejecting a capability does not retire its suite. `explicit-leadership`, `ui-clarity`, `documentation-tool-overhead` and `study/docs-access` are `reassess_bounded`; `issue-44-scope-guidance` is `needs_decision_link`; active qualified and review families remain `keep_evidence`. Owner holds and human approvals remain in force.

## Limits

- This tracks recorded benchmark upkeep evidence and advisory recommendations, not live product delivery or provider invoices.
- Active agent effort remains unknown until a future artifact records it; Git commit counts are only a reproducible proxy (and are explicitly incomplete for shallow/partial clones).
- Estimated savings stay unknown unless an evidence artifact records an explicit numeric field; per-run inference cost is not a recurring saving.
- A `keep_evidence` recommendation does not authorize new live runs; the existing benchmark gates and separate authorization still apply.
