# mv2sa/agent-toolkit

Curated, benchmark-validated OpenCode V2 native toolkit: global policy (`AGENTS.md`), 6 specialist subagents, budget-capped core skills, per-repo domain profiles, immutable symlink installer with drift checking and rollback, and a hardened Harbor 0.28.0 benchmark suite.

## Quick Start

```bash
# 1. Optional machine-local overlay (private providers, deny policies, local MCPs — 0600, outside Git)
mkdir -p ~/.config/agent-toolkit && chmod 700 ~/.config/agent-toolkit
cp configs/examples/laptop.local.example.jsonc ~/.config/agent-toolkit/machine.local.jsonc
chmod 600 ~/.config/agent-toolkit/machine.local.jsonc

# 2. Install immutable release snapshot & atomic 0600 opencode.json
./bin/toolkit install --dry-run
./bin/toolkit install

# 3. Verify release integrity, config permissions, and skill/agent discovery
./bin/toolkit doctor

# 4. Attach domain skill profiles strictly per repository (never globally)
./bin/toolkit attach --profile science /path/to/science-repo
./bin/toolkit attach --profile extensions /path/to/extension-repo
./bin/toolkit doctor --repo /path/to/extension-repo

# 5. Rollback or uninstall cleanly at any time
./bin/toolkit rollback
./bin/toolkit uninstall
```

## Architecture Highlights
- **Direct execution by default:** Native OpenCode V2 `plan -> build` handles implementation directly (zero `@fixer` middle-manager tax, validated across 133 baseline + 32 multi-turn Phase 4 trials).
- **Bounded autonomous specialists (`agents/*.md`):** `@architect` (2-fail escalation only), `@reviewer` & `@security-reviewer` (bounded 1-pass blocking-only gates), `@explorer` (heavy recon on frontier root only), plus explicit-request-only `@designer` and `@artist` (designed to isolate heavy visual/Blender MCP tooling away from `build`'s prompt cache).
- **Evidence-gated minimal skills (3 global core = `+299` tokens, 2 per-repo profiles):** Only skills that earn their keep survive (`skill-creator`, `agent-maintainer`, `execute-end-to-end` globally; `openchamber-extension`, `sciencejournal-safety` via per-repo `bin/toolkit attach`). Every rejected skill is permanently recorded in [`docs/SKILL_EVAL_LEDGER.md`](docs/SKILL_EVAL_LEDGER.md) and enforced in CI via `manifests/skill-decisions.json`.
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
