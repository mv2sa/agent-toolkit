# mv2sa/agent-toolkit

Most AI coding setups accumulate unmeasured prompts, overlapping skills, and extra agent layers that raise cost without improving outcomes. This toolkit treats agent configuration like production software: every specialist, skill, and model choice must beat the baseline in isolated benchmarks before shipping, and rejected ideas stay blocked in CI.

Curated OpenCode V2 native toolkit: global policy (`AGENTS.md`), 5 V2-native specialist subagents (provider-agnostic by default; inherit your active session model or configure per-agent routing in `machine.local.jsonc`), 4 core skills (one manual-only), 5 opt-in domain profiles (`extensions`, `science`, `blender`, `vector`, `ui`), immutable symlink installer with drift checking and rollback, and a hardened Harbor 0.28.0 benchmark suite (1,155 live evaluations).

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

# 2. Preview (validates overlay syntax, drift & V2 policies) and install immutable release + atomic 0600 opencode.json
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
#    Owned repos (Profile A — canonical ## Provenance + <!-- pr-provenance:v1 -->):
./bin/toolkit provenance collect --format markdown
./bin/toolkit provenance collect --format markdown --external-session codex:<session-uuid>
./bin/toolkit provenance collect --format markdown \
  --dev openai/gpt-6.3-astra#high \
  --review-pass code_reviewer:independent_subagent:full_diff:LGTM=openai/gpt-6.3-astra#high
./bin/toolkit provenance validate --body-file /tmp/opencode/pr.md
#    Upstream repos (Profile B — compact ## Models used without hidden JSON + private local ledger;
#    add --dev / --review-pass when running outside an OpenCode session):
./bin/toolkit provenance collect --format upstream --dev openai/gpt-6.3-astra#high --record-local --pr-ref upstream/repo#42 --scope upstream_local
#    Or record to the private ledger without printing Markdown:
./bin/toolkit provenance record --pr-ref upstream/repo#42 --scope upstream_local

# 7. Rollback (restores prior config + links) or uninstall (optionally detaching repo profiles)
./bin/toolkit rollback
./bin/toolkit uninstall --detach-all
```

Installation-wide profiles are off by default. Enabling one exposes its skill
descriptions in all projects on this installation, so OpenCode can load the
skills for matching tasks without a per-prompt mention. OpenCode still uses its
normal task relevance, precedence, and permissions. The choice survives upgrades;
disabling it leaves any explicit checkout attachments in place. Use
`toolkit profile list` to check both scopes.

## Lead a roadmap

In OpenChamber, select **`$lead-end-to-end`** from the skill picker. A bare mention uses the current roadmap or asks for the objective. To start with a plan:

```text
$lead-end-to-end
MODE: PLAN
Plan the migration, SDK update and documentation in two parallel workstreams.
Keep production deployment on hold.
```

Use `MODE: EXECUTE` for an approved roadmap. The [lead skill](skills/core/lead-end-to-end/SKILL.md) coordinates milestones and verifies handoffs. It grants no permissions and leaves Lead and Goal settings unchanged. For a single approved delivery, use `$execute-end-to-end`.

The skill is installed globally with automatic discovery disabled. In clients without a skill picker, attach the skill by ID or paste the [portable prompt](prompts/master-lead-prompt.md). Sending plain `$` text to the CLI can miss the attachment. See the [benchmark results and release decision](benchmarks/reports/lead-evaluation.md#manual-skill).

## Companion Extension (OpenChamber UI)

For a desktop and mobile web UI to configure default and specialist agent models and inspect `toolkit doctor` status without editing files by hand, install the companion OpenChamber extension from [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion):

1. Expose `toolkit` on `PATH` (`ln -sf "$PWD/bin/toolkit" ~/.local/bin/toolkit`).
2. In OpenChamber **Settings -> Extensions**, add `https://github.com/mv2sa/agent-toolkit-companion` and approve its `toolkit` + read-only `opencode` permissions.

## Architecture Highlights
- **Strict capability-vs-orchestration boundary ([`docs/CAPABILITY_VS_ORCHESTRATION.md`](docs/CAPABILITY_VS_ORCHESTRATION.md)):** `mv2sa/agent-toolkit` is strictly a reusable, independently benchmarkable capability layer (specialists, skills, generic defaults, and evidence gates). External orchestrators own persistent identities, social relationships, project/platform rules, assignments and per-run routing, budgets, approvals, history, and outcome evaluation; harnesses translate abstract capabilities and required tools into verified, permitted implementations where capability never grants authority, absence is explicit, and alternative runtimes can implement the same contracts without Toolkit.
- **Direct execution by default:** Native OpenCode V2 `plan -> build` handles implementation directly with zero wrapper-writer overhead (validated across 133 baseline + 32 multi-turn Phase 4 trials).
- **Provider-agnostic V2-native specialists (`agents/*.md`, pure V2 `permissions:`, unbounded deep reviewers, bounded recon/escalation/visual `steps:` caps):** All 5 agents (`@architect`, `@reviewer`, `@security-reviewer`, `@explorer`, `@artist`) omit hardcoded `model:` values so they automatically inherit your active OpenCode session model out of the box, and `@reviewer` / `@security-reviewer` omit fixed `steps:` caps so large milestone audits are never truncated mid-review. Override any agent's model (or optional local `steps` ceiling) in `~/.config/agent-toolkit/machine.local.jsonc` under `agents.<id>` (see `configs/examples/workstation.local.example.jsonc` for our benchmarked cross-family routing, where cross-family `@reviewer` cut review time `-33%` and cost `-25%`, and `@artist` hosts isolated `blender_*` MCP at **0 standing tokens on `build`**).
- **Core skills:** OpenCode advertises `skill-creator`, `agent-maintainer` and `execute-end-to-end` (`+296` measured standing tokens). `lead-end-to-end` is available by explicit attachment. Install `openchamber-extension`, `sciencejournal-safety`, `blender-modeling` and `clean-vector-svg` per repository with `bin/toolkit attach`. See the [decision ledger](docs/SKILL_EVAL_LEDGER.md) and [CI manifest](manifests/skill-decisions.json).
- **Opt-in UI clarity:** `ui-clarity` ships by maintainer exception, with qualification still failed. The [copy-only follow-up](benchmarks/reports/ui-clarity/copy-pass-study/report.md) found that both editing workflows cut most repetition, but locking facts did not clear the improvement threshold. Use a reviewed copy pass for an existing screen; check required facts, disclosures and actions on phone and desktop.
- **Immutable releases & safe rollback:** Releases stage read-only (`chmod a-w`) under `~/.local/share/agent-toolkit/releases/<id>/`; switching Git branches never mutates your live OpenCode setup.
- **Hardened benchmarks (`benchmarks/`):** Unprivileged container execution (`uid=65000`), container-local runtime isolation (`/tmp/opencode-runtime/`), root-locked allowlisted aggregate collector, hard refusal of personal OAuth creds on third-party plugins (`context-mode`, `@tarquinen/opencode-dcp`) and remote datasets, fail-closed `all_attempts_cost_per_pass` scoring, and randomized interleaved paired runs.

## Offline CI & Benchmarks

The [benchmark runbook](benchmarks/RUNBOOK.md) covers preparing a study, checking provider setup, and verifying results.

See [`benchmarks/reports/PHASE4_SUMMARY.md`](benchmarks/reports/PHASE4_SUMMARY.md) for the original 1,155 evaluations, including `35/35` non-nudged single-skill activations and `0/35` hard-negative false positives across seven discoverable skills. The [manual leadership confirmation](benchmarks/reports/lead-manual-confirmation/report.md) separately tested explicit attachments and routine restraint. Before adding or running a benchmark, follow [Keeping Benchmark Tests Simple and Valid](CONTRIBUTING.md#keeping-benchmark-tests-simple-and-valid).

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
