# Benchmark development, upkeep and advisory recommendations (issue #62, item 6.3)

`./bin/toolkit benchmark-upkeep` derives a read-only, advisory upkeep report from committed evidence at one explicit local Git revision (default `HEAD`). It adds no dashboard, database, manual ledger or paid run, and makes no network or model calls:

```bash
./bin/toolkit benchmark-upkeep --format markdown
./bin/toolkit benchmark-upkeep --format json
./bin/toolkit benchmark-upkeep --repo /path/to/checkout --rev HEAD --format json
```

The command was delivered in two sequential scopes under item 6.3 while preserving the original review history: **Scope A** provided the committed-evidence inventory and safe decoding; **Scope B** adds inference accounting, regression interpretation, estimated savings and advisory recommendations. Both scopes are integrated in this command.

## Safe committed-evidence decoding

- Verifies the selected path is the Git checkout root, clears inherited `GIT_*` overrides, disables lazy fetching and replacement objects for every Git call, reads only regular committed blobs from one explicit Git revision, and computes first-parent history from NUL-delimited paths with UTF-8 decoding.
- Rejects committed symlinks, out-of-tree/invalid references, nested study paths outside top-level `site/studies/*.toml`, duplicate archive slugs/runs, family-id collisions, stale archive fragments, unsupported study fragments and conflicting suite disposition metadata.
- Validates archive, run, setup, study, manifest and summary shapes before use, including all trial collections (`trials`, retry/handoff trials, `track1_trials`, `track2_trials`), string outcomes and trial names, boolean flags, nested supported regression booleans/integrity fields, non-negative integer count and infrastructure fields (including `positive_n`/`negative_n` and arm/track counts), non-negative finite money/savings fields, scalar dates, true calendar-valid ISO summary timestamps (`timestamp`/`timestamp_utc`), integer note numbers and overflow-safe derived arithmetic. Malformed evidence fails closed with source-specific diagnostics, exit code 2, empty stdout and no traceback.
- Dirty working-tree edits, untracked files and working-tree symlinks cannot affect the committed inventory. Shallow or partial-clone history is marked incomplete/unknown rather than presented as a known change proxy.
- Requires Python 3.11+ for `tomllib`; the module is imported only when `benchmark-upkeep` runs so other CLI commands still start on older Python versions.

Sources: committed `benchmarks/reports/**/report.md` and `summary.json`; `manifests/skill-decisions.json`; `site/archive.toml`; top-level `site/studies/*.toml`; and first-parent Git history of the selected revision.

## What is tracked

| Field | Source and meaning |
| --- | --- |
| **Development and upkeep** | Active agent effort (minutes/hours) is recorded as `unknown` (`null`), never zero, because committed reports and manifests do not record it. `recorded_changes` is a Git change proxy over committed `report.md`/`summary.json` files and validated archived setup paths, with report-file dates kept separate from shared runner history and first-parent merge diffs included. This is a change proxy, not effort. |
| **Inference** | Recorded trials, model routes (including map-shaped `models`, `specialist_models`, `by_model`, `matched` and `probes` records) and total estimated USD from machine-readable summary fields where present. Complete totals take precedence over partial subtotals. Declared, attempted, valid and priced counts are exposed separately; counts follow the selected evidence, and count fallbacks use only sources with matching attempted coverage; fully priced matching rows can supply valid/priced counts when a selected grand total omits them. Arm `n`/`valid_n` plus recorded infrastructure counts are reconciled as valid plus infrastructure attempts. Array and object trial summaries share the supported billed/cost/estimated USD fields. A success-only `passed` flag does not invent a valid count. All-attempt arm totals and declared attempt denominators are resolved before selecting evidence, so an incomplete priced trial-row subset cannot outrank a complete Harbor arm total; incomplete arm totals do not override a complete row set. Outcome-only coverage and scored-average derivations stay partial. Gaia Track 2 adds only incremental `author_billed_usd` to Track 1 `total_billed_usd`; overlapping `total_combined_usd` is never added. Track 1 and Track 2 row/arm pricing flags degrade affected accounting and explicitly unpriced attempts are excluded from priced coverage. When author rows are missing/unusable or a Track 1 arm total is missing, only the known non-overlapping Track 1 subtotal and any usable author rows are retained, the remainder stays unknown/partial, and the excluded overlap is recorded in notes. Missing totals are `null` with `status: unknown`; a known `$0` is `0.0`; partial subtotals stay `partial` and are listed separately in JSON and Markdown. Source precision is preserved through aggregation and rounded only for display. |
| **Frequency** | Number of committed runs in each Field Notes family (benchmark suite grouping by question), first/last recorded date and basis. Dates come from summary timestamps or, when absent, the report file's first Git commit date (not a shared runner's creation date or another file in the report directory); they are recording dates, not guaranteed evaluation dates. Missing-trial lists and recorded zero-trial inventories remain distinct (`null` versus `0`). |
| **Last decision informed** | Latest dated qualification decision linked directly by report evidence or through `site/archive.toml#slug` and top-level `site/studies/*.toml` Field Notes references, with all same-day IDs/states retained across a family, plus any Field Notes decision text. Field Notes references resolve at family scope, deduplicate against direct links, and stale archive fragments or unsupported study fragments fail closed. Field Notes decisions without a recorded decision date stay `text_only` with `date: null`; missing links are `unknown`. |
| **Regressions caught** | Structured negative signals only: linked `rejected`, `retired` and `maintainer_exception` qualification states (including family-scope Field Notes links without invented report attribution), plus decoded summary flags such as `qualified: false`, `compact_qualifies: false`, `goals_met: false`, `improvement_threshold_met: false`, `integrity_ok: false`, `integrity_errors`, infrastructure counts (`grand_total_infra_errors`, nested arm/track/overall `infra_errors`/`infra`), `dataset_polluted: true`, `coverage_failed: true`, and failed list rows. Supported nested fields are validated and decoded by the same field contract. List outcomes count toward coverage only when understood; known failures include `fail`, `timeout`, `infra` and `infra_error`. The failure decoder returns coverage alongside its signals: known coverage requires at least one actually inspected supported failure field; cost-only arms, unsupported/model-only summaries and non-recognized records are `unknown`, and mixed lists/containers with only some understood records stay `partial` rather than reporting a false known zero. This is an evidence-signal list, not a count of unique defects. |
| **Estimated savings** | A numeric `estimated_savings_usd` (or `savings_usd`) summary field when one is recorded; otherwise `status: unknown` with `usd: null`, a per-family `latest_recorded_run_cost` from dated runs only, and a reason. Unknown future rerun cadence and active upkeep effort are never converted into zero or invented savings. |
| **Suite disposition metadata** | Explicit Field Notes `suite_disposition` value and source resolved at finalized family scope and propagated identically to every archived sibling report and recommendation. Unknown or absent disposition is not inferred as a freeze. |

Unknown values are always `null`/`unknown`; they are distinct from measured zeros (for example an explicit zero cost in a summary).

## Advisory recommendations: prioritize, simplify or retire

Recommendations are advisory and never authorize runs or policy changes:

- **`keep_evidence`** - linked to a `qualified` decision or a curated Field Notes decision; keep as an evidence reference or gate and prioritize when reassessment conditions apply.
- **`reassess_bounded`** - linked to an `experimental` or `maintainer_exception` decision; keep bounded and honor recorded reassessment conditions.
- **`assess_suite`** - linked only to rejected/retired capability decisions. A capability rejection alone cannot establish suite retirement; recommend explicit suite-level assessment before changing paid rerun planning.
- **`freeze_evidence`** - only when explicit suite-level evidence records `suite_disposition = "freeze"` on the Field Notes family/study record. Suite disposition is resolved once at family scope with its source retained independently of explanatory text, so a study freeze agrees with its family, every archived sibling report, and its recommendation. Retain reports, runners and fixtures for reproduction; reopening requires new evidence under the normal proposal and approval gates.
- **`needs_decision_link`** - no structured qualification or Field Notes decision link; review and link the decision before further benchmark spend.

Current committed evidence has no explicit suite-level freeze record: `lean-delegation` and `research-skills` remain advisory `assess_suite` because rejecting a capability does not retire its suite. `explicit-leadership`, `ui-clarity`, `documentation-tool-overhead` and `study/docs-access` are `reassess_bounded`; `issue-44-scope-guidance` is `needs_decision_link`; active qualified and review families remain `keep_evidence`. Owner holds and human approvals remain in force.

## Delivery split and outstanding review-finding mapping for item 6.3

- **Scope A (delivered first):** committed-evidence inventory, safe decoding/validation, history, frequency, qualification/Field Notes links, last decision metadata and finalized suite disposition metadata.
- **Scope B (this follow-up):** inference accounting, decoded regression coverage, estimated savings and advisory recommendations built on the Scope A snapshot/validation without a new generalized framework.

| Prior review finding | Scope | Resolution |
| --- | --- | --- |
| Malformed trial collections/outcomes/counts could crash decoding | Scope A plus Scope B correction | Validated all trial collections, string outcomes/names, top-level and nested supported booleans/integrity/count fields, finite money fields, calendar dates and overflow-safe derived products/aggregates; clean CLI failure fixtures cover non-object track rows, array outcomes, malformed nested flags/counts and derived-cost overflow. |
| Priced trial-row subset outranked complete Harbor arm total / inconsistent counts | Scope B | Complete declared or priced all-attempt arm totals take precedence; incomplete arm totals do not override complete row evidence. Selected evidence supplies consistent attempted/valid/priced counts; arm `n`/`valid_n` reconciles with recorded infra counts; success-only `passed` does not imply validity; array summaries use the same cost fields as object trial rows. |
| Gaia fallback double-counted reviewer spend and ignored Track 1 pricing flags | Scope B | Track 2 `total_combined_usd` is never aggregated. Aggregate only Track 1 `total_billed_usd` plus incremental Track 2 `author_billed_usd`; Track 1 and Track 2 arm/row pricing flags degrade totals and exclude flagged attempts from priced coverage. When author rows or a Track 1 arm total are unavailable, retain only known non-overlapping subtotals, mark the remainder partial/unknown, and record the excluded overlap in notes. |
| Regression coverage reported known zero without decoding a failure field | Scope B | One recursive field decoder produces both nested supported signals and their coverage. Known coverage requires an understood field/value; cost-only arms, mixed nested records, mixed list rows and unknown outcomes stay `unknown`/`partial`; decoded nested qualification/integrity failures and understood `timeout` outcomes retain their signals. |
| Study freeze did not propagate to every archived family sibling | Scope A metadata + Scope B recommendation | Finalized family suite disposition/source propagates to every archived sibling report; family and sibling recommendations derive `freeze_evidence` from that metadata, covered by two-run JSON/disposition regression fixtures. |

## Limits

- This tracks recorded benchmark upkeep evidence and advisory recommendations, not live product delivery or provider invoices.
- Active agent effort remains unknown until a future artifact records it; Git commit counts are only a reproducible proxy (and are explicitly incomplete for shallow/partial clones).
- Estimated savings stay unknown unless an evidence artifact records an explicit numeric field; per-run inference cost is not a recurring saving.
- A `keep_evidence` recommendation does not authorize new live runs; the existing benchmark gates and separate authorization still apply.
