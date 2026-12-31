# Benchmark development, upkeep and retirement tracking

`./bin/toolkit benchmark-upkeep` derives a read-only upkeep view from evidence already committed to this repository. It adds no dashboard, database, manual ledger or paid run, and makes no network or model calls:

```bash
./bin/toolkit benchmark-upkeep --format markdown
./bin/toolkit benchmark-upkeep --format json
./bin/toolkit benchmark-upkeep --repo /path/to/checkout --format json
```

The command reads:

- `benchmarks/reports/**/report.md` and `summary.json` for recorded reports, trials, models and inference totals;
- `manifests/skill-decisions.json` for qualification states and decision dates linked through evidence paths;
- `site/archive.toml` and `site/studies/*.toml` for Field Notes families, run groups and recorded decisions;
- local git history for a recorded change proxy only.

A malformed or missing required manifest/report fails closed with a non-zero exit. Reports without `summary.json` remain in the inventory with explicit unknowns rather than being dropped.

## What is tracked

| Field | Source and meaning |
| --- | --- |
| **Development and upkeep** | Active agent effort (minutes/hours) is recorded as `unknown` (`null`), never zero, because committed reports and manifests do not record it. `recorded_changes` gives a git proxy: commits touching the report directory and archived benchmark setup path, plus commits after the first report commit, with report-file dates kept separate from shared runner history. This is a change proxy, not effort or a claim that every change was upkeep. |
| **Inference** | Recorded trials, model routes and total estimated USD from machine-readable summary fields where present (explicit grand totals, trial rows, arm totals, tracked study arms or report rows). Token-priced estimates and report-billed values are historical study costs, not provider invoices or future forecasts. Complete totals take precedence over partial subtotals; missing totals are `null` with `status: unknown`; a known `$0` is `0.0`. Partial subtotals stay `partial` (separate from complete totals and explicit zeros), are not counted as complete spend, and are listed with their coverage in JSON and Markdown. Source precision is preserved through aggregation and rounded only for display. |
| **Frequency** | Number of committed runs in the Field Notes family (benchmark suite grouping by question), first/last recorded date and the basis. Dates come from summary timestamps or, when absent, the report file's first git commit date (not a shared runner's creation date); they are recording dates, not guaranteed evaluation dates. Missing-trial lists and recorded zero-trial inventories remain distinct (`null` versus `0`). |
| **Last decision informed** | Latest dated qualification decision linked by evidence path (all same-day IDs and states retained across a family), plus any Field Notes decision text. Field Notes decisions without a recorded decision date stay `text_only` with `date: null`; missing links are `unknown`. |
| **Regressions caught** | Structured negative signals only: linked `rejected`, `retired` and `maintainer_exception` qualification states, plus explicit summary flags such as `qualified: false`, `improvement_threshold_met: false`, integrity failures and `infra_errors > 0`. This is an evidence-signal list, not a count of unique defects or regressions in production. Reports with no structured evidence have `count: null` (`unknown`); inspected reports with no negative signals have `count: 0`. |
| **Estimated savings** | A numeric `estimated_savings_usd` (or `savings_usd`) summary field when one is recorded; otherwise `status: unknown` with `usd: null` and a per-family `latest_recorded_run_cost` / per-avoided-rerun context where available. Unknown future rerun cadence and active upkeep effort are not converted into zero or invented savings. |

Unknown values are always `null`/`unknown`; they are distinct from measured zeros (for example an explicit zero cost in a summary).

## Dispositions: prioritize, simplify or retire

Each report and Field Notes family receives an evidence-based disposition:

- **`keep_evidence`** — linked to a `qualified` decision or a curated Field Notes decision; keep as an active evidence reference or gate and prioritize when reassessment conditions apply.
- **`reassess_bounded`** — linked to an `experimental` or `maintainer_exception` decision; keep bounded, honor recorded reassessment conditions and do not treat it as qualified.
- **`freeze_evidence`** — linked only to `rejected` or `retired` decisions; retire the suite from active paid rerun planning while retaining reports, runners and fixtures for reproduction. Reopening requires new evidence under the normal proposal and approval gates.
- **`needs_decision_link`** — no structured qualification or Field Notes decision link; review and link the decision before further benchmark spend.

The current committed evidence leaves `lean-delegation` and `research-skills` as `freeze_evidence`, keeps bounded reassessment for `explicit-leadership`, `ui-clarity`, `documentation-tool-overhead` and `study/docs-access`, and flags `issue-44-scope-guidance` as `needs_decision_link`. Active qualified and review families remain `keep_evidence`. Freezing is a tracking and spending-priority decision only: it does not delete historical evidence or claim a production regression count.

## Limits

- This tracks recorded benchmark upkeep and evidence, not live product delivery or provider invoices.
- Active agent effort remains unknown until a future artifact records it; git commit counts are only a reproducible proxy.
- Estimated savings stay unknown unless an evidence artifact records an explicit numeric field; per-run inference cost is not a recurring saving.
- A `keep_evidence` disposition does not authorize new live runs; the existing benchmark gates and separate authorization still apply.
