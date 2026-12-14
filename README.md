# mv2sa/agent-toolkit

Most AI coding setups accumulate unmeasured prompts, overlapping skills, and extra agent layers that raise cost without improving outcomes. This toolkit treats agent configuration like production software: every specialist, skill, and model choice must beat the baseline in isolated benchmarks before shipping, and rejected ideas stay blocked in CI.

Curated, benchmark-validated OpenCode V2 native toolkit: global policy (`AGENTS.md`), 5 V2-native specialist subagents, 3 budget-capped core skills, 4 per-repo domain profiles (`extensions`, `science`, `blender`, `vector`), immutable symlink installer with drift checking and rollback, and a hardened Harbor 0.28.0 benchmark suite (609 live evaluations).

## Quick Start

```bash
# 1. Optional machine-local overlay (private providers, V2 deny policies, instructions, local MCPs; 0600, outside Git)
# If migrating from an existing ~/.config/opencode/opencode.jsonc, carry its non-OMOS settings
# (providers, mcp.servers such as context7/sentry, instructions, permissions, and valid V2 policies)
# into machine.local.jsonc and back up + remove opencode.jsonc so it does not shadow opencode.json.
mkdir -p ~/.config/agent-toolkit && chmod 700 ~/.config/agent-toolkit
cp configs/examples/workstation.local.example.jsonc ~/.config/agent-toolkit/machine.local.jsonc
chmod 600 ~/.config/agent-toolkit/machine.local.jsonc

# Optional: expose `toolkit` on PATH
ln -sf "$PWD/bin/toolkit" ~/.local/bin/toolkit

# 2. Preview (validates overlay syntax & drift) and install immutable release + atomic 0600 opencode.json
./bin/toolkit install --dry-run
./bin/toolkit install

# 3. Verify release integrity, config permissions, V2 policies, and skill/agent discovery
./bin/toolkit doctor

# 4. Attach domain skill profiles strictly per repository (works in main checkouts & Git worktrees)
./bin/toolkit attach --profile science /path/to/science-repo
./bin/toolkit attach --profile extensions /path/to/extension-repo
./bin/toolkit doctor --repo /path/to/extension-repo

# 5. Rollback (restores prior config + links) or uninstall (optionally detaching repo profiles)
./bin/toolkit rollback
./bin/toolkit uninstall --detach-all
```

## Architecture Highlights
- **Direct execution by default:** Native OpenCode V2 `plan -> build` handles implementation directly (zero `@fixer` middle-manager tax, validated across 133 baseline + 32 multi-turn Phase 4 trials).
- **Bounded V2-native specialists (`agents/*.md`, pure V2 `permissions:` + `steps:` caps):** `@architect` (`gpt-6.3-astra#high`, 2-fail escalation only), cross-family `@reviewer` (`claude-sonnet-5.5#high`, 1-pass gate), `@security-reviewer` (`claude-opus-5.5#medium`, 1-pass trust-boundary gate), `@explorer` (`gpt-6-luna#high`, frontier-root heavy recon only), and explicit-only quality-first `@artist` (`gemini-4-neon#high`, hosting isolated `blender_*` MCP at **0 standing tokens on `build`**).
- **Evidence-gated minimal skills (3 global core = `+299` tokens, 4 per-repo profiles = `0` global tokens):** `skill-creator`, `agent-maintainer`, `execute-end-to-end` globally; `openchamber-extension`, `sciencejournal-safety`, `blender-modeling`, and `clean-vector-svg` strictly via per-repo `bin/toolkit attach`. Every rejected skill and agent (`@designer` + 8 skills) is permanently recorded in [`docs/SKILL_EVAL_LEDGER.md`](docs/SKILL_EVAL_LEDGER.md) and CI-blocked via `manifests/skill-decisions.json`.
- **Immutable releases & safe rollback:** Releases stage read-only (`chmod a-w`) under `~/.local/share/agent-toolkit/releases/<id>/`; switching Git branches never mutates your live OpenCode setup.
- **Hardened benchmarks (`benchmarks/`):** Unprivileged container execution (`uid=65000`), container-local runtime isolation (`/tmp/opencode-runtime/`), root-locked allowlisted aggregate collector, hard refusal of personal OAuth creds on third-party plugins (`context-mode`, `@tarquinen/opencode-dcp`) and remote datasets, fail-closed `all_attempts_cost_per_pass` scoring, and randomized interleaved paired runs.

## Offline CI & Benchmarks

See [`benchmarks/reports/PHASE4_SUMMARY.md`](benchmarks/reports/PHASE4_SUMMARY.md) and [`docs/SKILL_EVAL_LEDGER.md`](docs/SKILL_EVAL_LEDGER.md) for the full Phase 4 empirical results (`8/8` multi-turn `path-a-delegated`, `9/9` specialists with `0/6` routine-edit false positives, `20/20` non-nudged single-skill activation / `0/20` hard-negative FPR, and `0/2 -> 2/2` on both `gpt-6-luna#high` and `gpt-6.2-sol#high` with `12×–26×` Luna-vs-Sol cost arbitrage across all proven skills).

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

See [`CONTRIBUTING.md`](CONTRIBUTING.md), `CHANGELOG.md`, `docs/SKILL_EVAL_LEDGER.md`, `manifests/upstream.lock.json`, and `THIRD_PARTY_NOTICES.md` for proposal governance, release history, rejected-skill ledger, and upstream attributions.
