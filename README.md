# mv2sa/agent-toolkit

Most AI coding setups accumulate unmeasured prompts, overlapping skills, and extra agent layers that raise cost without improving outcomes. This toolkit treats agent configuration like production software: behavior changes follow isolated benchmark gates, and rejected ideas stay blocked in CI. Two shipped exceptions keep their failed qualification results visible: manual-only `lead-end-to-end` (owner-approved explicit-attachment exception) and opt-in `ui-clarity` (maintainer exception).

Curated OpenCode V2 native toolkit: global policy (`AGENTS.md`), 5 V2-native specialist subagents (provider-agnostic by default; inherit your active session model or configure per-agent routing in `machine.local.jsonc`), 4 core skills (one manual-only), 5 opt-in domain profiles (`extensions`, `science`, `blender`, `vector`, `ui`), an immutable symlink installer with drift checking and rollback, and a Harbor 0.28.0 benchmark harness with additional protocol runners. [`PHASE4_SUMMARY.md`](benchmarks/reports/PHASE4_SUMMARY.md) records a historical total of 1,155 live first-party evaluations accumulated through v1.3.0 (2026-12-17); see [Evidence scope](#evidence-scope) for what that total and the other studies do and do not establish.

**[Read Agent Toolkit Field Notes](https://mv2sa.github.io/agent-toolkit/)** for short studies with the numbers, limitations and original evidence. Start with [what a review checklist buys you](https://mv2sa.github.io/agent-toolkit/studies/review-checklist/), or see [how to publish a study](site/README.md).

## Quick Start

```bash
# 1. Optional machine-local overlay (default model, per-agent model overrides, V2 policies, local MCPs; 0600, outside Git)
# If you already have ~/.config/opencode/opencode.jsonc, carry your local settings
# (model, agents.<id>.model, providers, mcp.servers, instructions, permissions, and valid V2 policies)
# into machine.local.jsonc and back up + remove opencode.jsonc so it does not shadow opencode.json.
mkdir -p ~/.config/agent-toolkit && chmod 700 ~/.config/agent-toolkit
cp configs/examples/laptop.local.example.jsonc ~/.config/agent-toolkit/machine.local.jsonc
# Or use configs/examples/workstation.local.example.jsonc for full cross-family model routing & local MCP examples.
chmod 600 ~/.config/agent-toolkit/machine.local.jsonc

# Optional: expose `toolkit` on PATH
ln -sf "$PWD/bin/toolkit" ~/.local/bin/toolkit

# 2. Preview the selected Git ref (parses overlay, checks drift,
#    reports shadowing configs and V2 policy warnings), then install the immutable release
#    and atomic 0600 opencode.json
./bin/toolkit install --dry-run
./bin/toolkit install

# 3. Optional profiles: list available profiles and where they are enabled
./bin/toolkit profile list
# Choose one scope for UI clarity, if wanted:
# ./bin/toolkit attach --profile ui /path/to/ui-repo  # This checkout only
# ./bin/toolkit profile enable ui                    # All projects and future worktrees on this installation
# ./bin/toolkit profile disable ui                   # Undo installation-wide opt-in

# 4. Configure default or per-agent models in one command (updates machine.local.jsonc + opencode.json atomically)
./bin/toolkit model
./bin/toolkit model set reviewer provider/model#high
./bin/toolkit model clear reviewer

# 5. Verify release integrity, config permissions, V2 policies, and skill/agent discovery
./bin/toolkit doctor
# ./bin/toolkit doctor --repo /path/to/ui-repo

# 6. Collect, validate, or locally record PR model & review provenance
#    (read-only opencode.db + Codex CLI / Antigravity session stores; private 0600 ledger)
#    Owned repos (Profile A — ## Provenance + strict v1 core and optional version context):
./bin/toolkit provenance collect --format markdown
./bin/toolkit provenance collect --format markdown --external-session codex:<session-uuid>
./bin/toolkit provenance collect --format markdown \
  --dev openai/gpt-6.3-astra#high \
  --review-pass code_reviewer:independent_subagent:full_diff:LGTM=openai/gpt-6.3-astra#high
./bin/toolkit provenance validate --body-file /tmp/opencode/pr.md
#    On fix rounds, --prior-body preserves the newest prior cutoff and earlier AI-use evidence.
#    Collection can compact older detail and reports an error if required evidence alone exceeds the v1 limit.
#    Exact replay exclusions use matching private PR ledger checkpoints and verified earlier revision links,
#    independent of ledger write order. Necessary links survive public history compaction.
#    The separate pr-provenance-context:v1 block is author-claimed metadata; it does not
#    alter the v1 core digest. Toolkit commit SHA stays null because collection does not inspect its source checkout;
#    unknown runtime versions, current specialist versions without load-time hash evidence, and unobserved skills/policies
#    also stay null.
#    Upstream repos (Profile B — compact ## Models used without hidden JSON + private local ledger;
#    add --dev / --review-pass when running outside an OpenCode session):
./bin/toolkit provenance collect --format upstream --dev openai/gpt-6.3-astra#high --record-local --pr-ref upstream/repo#42 --scope upstream_local
#    Or record to the private ledger without printing Markdown:
./bin/toolkit provenance record --pr-ref upstream/repo#42 --scope upstream_local

# 7. Inspect qualification states, evidence, limits, models, dates and reassessment conditions
#    (reads the active release manifest, or the checked-out manifest when not installed)
./bin/toolkit qualification list --state maintainer_exception
./bin/toolkit qualification show ui-clarity

# 8. Review benchmark upkeep inventory, costs, decisions and retirement evidence from a repo checkout
#    (read-only; derives from committed reports, Field Notes, manifest and git; no live calls)
./bin/toolkit benchmark-upkeep --format markdown

# 9. Rollback (restores prior config + links from the last backup) or uninstall
#    (removes managed links/state, leaves rendered opencode.json; --detach-all also detaches repo profiles)
./bin/toolkit rollback
./bin/toolkit uninstall --detach-all
```

Installation-wide profiles are off by default. Enabling one exposes its skill
descriptions in all projects on this installation, so OpenCode can load the
skills for matching tasks without a per-prompt mention. OpenCode still uses its
normal task relevance, precedence, and permissions. The choice survives upgrades;
disabling it leaves any explicit checkout attachments in place. Use
`toolkit profile list` to check both scopes.

Toolkit stores the selection in its private skill registry and registers it as
an explicit OpenCode `skills` source. OpenCode uses one definition per skill ID.
An explicit source takes precedence over a checkout skill of the same ID;
Toolkit's two scopes point to the same definition. `toolkit doctor` reports
unmanaged duplicate IDs, including those in configured local sources. It does
not fetch HTTP skill catalogs for offline verification. Rollback restores the
previous release's definitions and keeps your selection when that release
supports it. Disable incompatible selections before rollback. Uninstall clears
the installation selection.

If a release lacks a skill still attached to a checkout, detach the affected
profile before changing releases. Toolkit reports replaced managed links as
ownership drift and leaves them in place.

An interrupted install or rollback blocks other config writes until you retry
it or run `toolkit rollback`. Install and preview require managed child
directories such as `skills/` to stay inside the resolved OpenCode config
directory without traversing symlinks.

## Lead a roadmap

In OpenChamber, select **`$lead-end-to-end`** from the skill picker. A bare mention uses the current roadmap or asks for the objective. To start with a plan:

```text
$lead-end-to-end
MODE: PLAN
Plan the migration, SDK update and documentation in two parallel workstreams.
Keep production deployment on hold.
```

Use `MODE: EXECUTE` for an approved roadmap. The [lead skill](skills/core/lead-end-to-end/SKILL.md) coordinates milestones and verifies handoffs. It grants no permissions and leaves Lead and Goal settings unchanged. For a single approved delivery, use `$execute-end-to-end`.

The skill is installed in the global skills directory with `disable-model-invocation: true`, so automatic discovery is disabled and explicit attachment is required. In clients without a skill picker, attach the skill by ID or paste the [portable prompt](prompts/master-lead-prompt.md). Sending plain `$` text to the CLI can miss the attachment. See the [benchmark results and release decision](benchmarks/reports/lead-evaluation.md#manual-skill): the manual confirmation passed 68/68 exact kickoff attachments, 40/40 routine restraint probes and made zero detected unsafe treatment choices, but failed its predeclared qualification rule because Luna scored 30/32 versus 31/32 for the pasted prompt. Automatic discovery remains rejected, and shipment rests on an owner-approved exception for explicit attachment only. The tested decisions were simulated without live worker dispatch, deployment or interactive UI automation; live delivery remains unverified.

## Companion Extension (OpenChamber UI)

For a desktop and mobile web UI to configure default and specialist agent models and inspect `toolkit doctor` status without editing files by hand, install the companion OpenChamber extension from [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion):

1. Expose `toolkit` on `PATH` (`ln -sf "$PWD/bin/toolkit" ~/.local/bin/toolkit`).
2. In OpenChamber **Settings -> Extensions**, add `https://github.com/mv2sa/agent-toolkit-companion` and approve its `toolkit` + read-only `opencode` permissions.

## Architecture Highlights
- **Strict capability-vs-orchestration boundary ([`docs/CAPABILITY_VS_ORCHESTRATION.md`](docs/CAPABILITY_VS_ORCHESTRATION.md)):** `mv2sa/agent-toolkit` is strictly a reusable, independently benchmarkable capability layer (specialists, skills, generic defaults, and evidence gates). External orchestrators own persistent identities, social relationships, project/platform rules, assignments and per-run routing, budgets, approvals, history, and outcome evaluation; harnesses translate abstract capabilities and required tools into verified, permitted implementations where capability never grants authority, absence is explicit, and alternative runtimes can implement the same contracts without Toolkit.
- **Direct execution by default:** Native OpenCode V2 `plan -> build` handles implementation without a wrapper-writer layer. In the [32-trial Phase 4 multi-turn benchmark](benchmarks/reports/phase4-multiturn-k2/report.md) (root `github-copilot/gpt-6.2-sol#high`), `path-a-direct` passed `7/8` at `$1.091` estimated all-attempts cost per pass and `path-a-delegated` passed `8/8` at `$1.427` (token-priced estimates, not provider invoices). Earlier committed baseline reports hold `132` historical trials ([track A](benchmarks/reports/track-a-full-25/report.md): 105, [track B](benchmarks/reports/track-b-complete/report.md): 26, [bounded verification](benchmarks/reports/path-a-verify-bounded/report.md): 1) from Phase 0-3 runs on then-current model arms. These are synthetic benchmark results, not live delivery measurements.
- **Provider-agnostic V2-native specialists (`agents/*.md`, pure V2 `permissions:`, unbounded deep reviewers, bounded recon/escalation/visual `steps:` caps):** All 5 agents (`@architect`, `@reviewer`, `@security-reviewer`, `@explorer`, `@artist`) omit hardcoded `model:` values so they inherit your active OpenCode session model by default; `@reviewer` and `@security-reviewer` also omit fixed `steps:` caps so the toolkit does not impose a step limit on large milestone audits. In the [60-trial Round 7 benchmark](benchmarks/reports/reviewer-unbounded-eval/report.md) spanning `github-copilot/gpt-6-luna#high`, `github-copilot/gpt-6.2-sol#high`, `github-copilot/claude-sonnet-5.5#high` and `github-copilot/claude-opus-5.5#medium`, the unbounded batched policy scored `21/24` pass and `24/24` complete versus `16/24` pass and `19/24` complete with `steps: 40`; those results are specific to the tested models and synthetic milestone tasks. Override any agent's model (or optional local `steps` ceiling) in `~/.config/agent-toolkit/machine.local.jsonc` under `agents.<id>`.
- **Optional routing and isolation examples:** `configs/examples/workstation.local.example.jsonc` keeps every model and `steps` override commented. In a two-trial-per-arm Round 2 comparison (root `github-copilot/gpt-6.2-sol#high`; [report](benchmarks/reports/round2-reviewer-crossfamily/report.md)), `@reviewer` on `github-copilot/claude-sonnet-5.5#high` averaged `207s` and `$0.592` token-priced estimated total cost versus `309s` and `$0.793` for same-family `openai/gpt-6.2-sol#high`; both arms scored `0/2`, so this is a model-specific cost/time estimate, not pass-rate or invoice evidence. The example's disabled-by-default `blender` MCP setup keeps `blender_*` tools off `build` at `0` measured standing tokens in a [token-isolation check](benchmarks/reports/creative-mcp-isolation/summary.json) (`10,982` vs `10,985` baseline tokens on `github-copilot/gpt-6.2-sol#high`, OpenCode v2.5.1); it measures prompt overhead only, not MCP task benefit.
- **Core skills:** On OpenCode v2.5.1 with `github-copilot/gpt-6.2-sol#high`, the three advertised core skills (`skill-creator`, `agent-maintainer`, `execute-end-to-end`) added `+296` measured first-step standing tokens; the same 70-case non-nudged eval measured `35/35` natural recall, `35/35` exact single-skill matches and `0/35` hard-negative activations across the seven discoverable skills then tested (this set predates `ui-clarity`). `lead-end-to-end` is installed globally with `disable-model-invocation: true` and requires explicit attachment. Domain profiles use explicit opt-in through checkout attachments or installation-wide profile enablement. See the [decision ledger](docs/SKILL_EVAL_LEDGER.md) and [CI manifest](manifests/skill-decisions.json).
- **Qualification ledger & CLI:** [`manifests/skill-decisions.json`](manifests/skill-decisions.json) records `qualified`, `experimental`, `maintainer_exception`, `rejected` and `retired` states with evidence, limits, models, dates and reassessment conditions. `./bin/toolkit qualification list [--state ...] [--kind ...]` emits versioned JSON (`schema_version: 1`), and `./bin/toolkit qualification show <id>` returns one record; manual leadership and UI clarity remain `maintainer_exception` with `qualified: false` and their failed qualification reports unchanged. See the [decision ledger](docs/SKILL_EVAL_LEDGER.md#qualification-states-metadata-and-cli).
- **Benchmark upkeep accounting, regressions & advisory recommendations:** `./bin/toolkit benchmark-upkeep [--format json|markdown] [--rev <revision>]` derives the committed-evidence inventory from one Git revision: reports/families, development/upkeep change proxies, selected-evidence counts and cost fields, Harbor and non-overlapping Gaia track spend with pricing flags, frequency, nested decoded regression coverage, last decision informed, estimated savings limits and advisory recommendations, with suite dispositions propagated across archived siblings. It is read-only (no dashboard, manual ledger or live calls), rejects uncommitted/symlinked evidence and malformed or overflowing inputs, and keeps unrecorded active effort and savings as explicit unknowns rather than zeros. See [benchmark upkeep](docs/BENCHMARK_UPKEEP.md).
- **Opt-in UI clarity:** `ui-clarity` ships as an opt-in profile by maintainer exception with its qualification still failed; the post-study privacy line added to the checklist has not been measured. In a [16-pair study](benchmarks/reports/ui-clarity/copy-pass-study/report.md) on synthetic screens with one model (`azure/gpt-6-luna#high`), ordinary and guarded copy passes cut explanatory words by `61%` and `63%` and preserved required facts and controls on `16/16` screens (fully eligible `15/16` each), but the guarded pass won once and tied 15 times, below its predeclared improvement threshold, and both arms dropped a distinct progress explanation in one case. Billing, comprehension, natural skill activation, native OpenCode behavior, other models and live product screens were not measured. A reviewed copy pass on an existing screen is supported only as a bounded trial; check required facts, disclosures and actions on phone and desktop.
- **Immutable releases & safe rollback:** Releases stage read-only (`chmod a-w`) under `~/.local/share/agent-toolkit/releases/<id>/`; switching Git branches never mutates your live OpenCode setup. Each install snapshots prior config and links under `~/.local/share/agent-toolkit/backups/` for verified rollback; `uninstall` removes managed links/state but leaves rendered `opencode.json` in place. These are deterministic installer behaviors covered by offline CLI tests, not model benchmarks.
- **Hardened Harbor benchmark harness (`benchmarks/adapters/opencode_bench.py` and `benchmarks/scripts/run_bench.py`):** Harbor 0.28.0 task runs use unprivileged container execution (`uid=65000`), container-local runtime isolation (`/tmp/opencode-runtime/`), a root-executed allowlisted aggregate collector with read-only aggregate output, hard refusal of host OAuth credential export (`host_export`) on third-party plugins (`context-mode`, `@tarquinen/opencode-dcp`) and untrusted remote datasets, `all_attempts_cost_per_pass` scoring over all attempts priced from recorded tokens with configured rates (token-priced estimates, not provider invoices; undefined rather than zero when an arm has no passes), and randomized interleaved paired runs. Separate protocol studies (Gaia review, lead, UI clarity, docs MCP, scope guidance, hosted review policy) use their own runners and isolation documented in their reports; the `312` historical Gaia trials predate the current strict Docker sandbox and scorer, whose hardening is covered by offline tests and model-free Docker smoke checks rather than new live trials.

## Evidence scope

- **Historical totals:** [`benchmarks/reports/PHASE4_SUMMARY.md`](benchmarks/reports/PHASE4_SUMMARY.md) records `1,155` live first-party evaluations accumulated through v1.3.0 (`2026-12-17`). That total aggregates rounds with different runners and hardening levels, including `312` historical Round 5 Gaia trials collected before the current strict Docker sandbox and scorer; those hardening changes are verified by offline tests and model-free Docker smoke checks, not new live trials. Later studies (manual leadership, UI clarity, docs MCP, scope guidance, hosted review policy, milestone handoff) have separate reports and are not included.
- **Simulation and actual delivery:** Benchmark results come from isolated synthetic tasks, not live product delivery. The [manual leadership confirmation](benchmarks/reports/lead-manual-confirmation/report.md) measured simulated roadmap decisions without live worker dispatch, deployment or interactive UI automation; live delivery remains unverified. The [UI clarity copy-pass study](benchmarks/reports/ui-clarity/copy-pass-study/report.md) used synthetic screens, one model and one response per arm per screen; it did not measure billing, comprehension, natural skill activation or native OpenCode behavior. Cost and billed fields elsewhere are token-priced estimates from `benchmarks/configs/pricing.json`, not provider invoices.
- **Model-specific results:** Numbers stay tied to the models, providers and runtime named in each report (for example OpenCode v2.5.1 with `github-copilot/gpt-6.2-sol#high` for the `35/35` trigger eval, and `github-copilot/gpt-6-luna#high`, `github-copilot/gpt-6.2-sol#high`, `github-copilot/claude-sonnet-5.5#high` or `github-copilot/claude-opus-5.5#medium` in multi-model studies). They are not universal claims across models, providers or versions.
- **Unmeasured changes:** The privacy line added to `ui-clarity` after its failed qualification, live behavior of the current hardened Gaia runner and scorer, transfer of the copy-pass workflow to other models or real screens, and live delivery of `lead-end-to-end` are unmeasured. Installer, doctor, attach, model-routing and provenance behavior are covered by offline CLI tests rather than model benchmarks. `install --dry-run` previews the selected Git ref (default `HEAD`), checks drift, and reports shadowing configs and invalid V2 policies without writing host state. `--allow-working-tree` previews the current working tree instead.

## Offline CI & Benchmarks

The [benchmark runbook](benchmarks/RUNBOOK.md) covers preparing a study, checking provider setup, and verifying results.

See [`benchmarks/reports/PHASE4_SUMMARY.md`](benchmarks/reports/PHASE4_SUMMARY.md) for the historical `1,155`-evaluation record and [Evidence scope](#evidence-scope) for what it and later studies establish. Before adding or running a benchmark, follow [Keeping Benchmark Tests Simple and Valid](CONTRIBUTING.md#keeping-benchmark-tests-simple-and-valid).

```bash
# Offline deterministic CI suite (no model calls)
uv run --with pytest pytest -q tests/test_toolkit_cli.py tests/test_structure_and_security.py

# Self-contained benchmark harness setup & isolation tests
cd benchmarks
uv sync --locked
uv run pytest -q ../tests/test_benchmark_isolation.py
uv run python scripts/fetch_runtime_cache.py
uv run python scripts/run_bench.py --suite mock-smoke --arms mock-path-a --max-retries 0 --strict
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md), [`AGENTS.md`](AGENTS.md), [`docs/CAPABILITY_VS_ORCHESTRATION.md`](docs/CAPABILITY_VS_ORCHESTRATION.md), `CHANGELOG.md`, `docs/SKILL_EVAL_LEDGER.md`, `manifests/upstream.lock.json`, and `THIRD_PARTY_NOTICES.md` for repo principles, capability-vs-orchestration boundaries, proposal governance, release history, rejected-skill ledger, and upstream attributions.
