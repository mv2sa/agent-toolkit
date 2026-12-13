# Changelog

All notable changes to `mv2sa/agent-toolkit` are documented here.

## [0.1.0] - 2026-12-13
### Added
- Versioned OpenCode V2 native baseline (`global/AGENTS.md`, 6 specialist agents under `agents/`, `prompts/master-execution-prompt.md`, sanitized `configs/base.jsonc` and machine overlay examples).
- `bin/toolkit` CLI with immutable release staging (`chmod a-w`), atomic `0600` config rendering, symlink-preserving private backups, journaled per-repo profile `attach`/`detach`, read-only `telemetry` exporter, `doctor`, `uninstall`, and `rollback`.
- Hardened, self-contained Harbor 0.28.0 benchmark suite under `benchmarks/` with container-local runtime/credential isolation, unwritable aggregate-only collector, fail-closed `all_attempts_cost_per_pass` metrics, randomized interleaved paired execution, and deterministic mock-LLM CI smoke test.
- Core skills (`<=5`): `skill-creator` (with `validate_skill.py`), `skill-discovery`, `agent-maintainer` (with `summarize_telemetry.py`), `research-handoff`, `token-economy`.
- Per-repo domain profiles: `science` (`sciencejournal-audit`, `sciencejournal-operator` with runtime-enforced read-only/fixture guards, plus pinned K-Dense scientific skills) and `extensions` (`openchamber-extension` with repo/script guard).
- Pinned upstream manifest (`manifests/upstream.lock.json`) and `THIRD_PARTY_NOTICES.md`.
- Offline deterministic CI suite (`tests/` + `.github/workflows/ci.yml`).
