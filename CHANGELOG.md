# Changelog

All notable changes to `mv2sa/agent-toolkit` are documented here.

## [0.5.0] - 2026-12-13
### Added
- **Phase 4 Empirical Validation (117 live first-party evaluations, 0 infra errors, 0 leaked artifacts):**
  - Multi-turn benchmark (`b1`–`b4`, `k=2`, 32 four-turn trials): `path-a-delegated` achieved **8/8 (100.0%)** and fastest avg runtime (`660s` vs `665s` `stock-sol` and `685s` `path-a-direct`), while `path-a-core-skills` showed zero unwanted skill calls and preserved `93.5%` cache hit (`92.8%` warm).
  - Specialist & prompt-vs-model factorial suite (`s1`–`s3`, `k=3`, 27 trials): **9/9 (100.0%)** on both `path-a-delegated` and `path-a-architect-copilot` vs `8/9 (88.9%)` on `path-a-direct`; **0/6** false-positive subagent spawns on routine single-file edits (`s2-clean-diff-fp`); **6/6** `@architect` escalations (`s1`) and **6/6** `@artist`+`@designer` invocations (`s3`).
  - Balanced skill trigger eval (`N=20 pos / N=20 neg`, `opencode v2.5.1`): **20/20 (100.0%) TPR** and **0/20 (0.0%) FPR**.
  - Matched skill outcome evals (`k1`–`k3`, `k=3`, 18 trials): **9/9 (100.0%)** live skill activation, validating opt-in `skills/upstream/` and per-repo `bin/toolkit attach` isolation.
  - Third-party plugin arms (`context-mode`, `@tarquinen/opencode-dcp@3.2.2`) verified under `--auth-mode mock --strict`; live runs held pending scoped API key (`BENCH_SCOPED_API_KEY`).
  - Consolidated summary in `benchmarks/reports/PHASE4_SUMMARY.md`.
- `--concurrency` support in `benchmarks/scripts/run_bench.py`, pinned `opencode v2.5.1` execution in `benchmarks/scripts/run_trigger_eval.py`, and stripped host paths from serialized `analyze.py` JSON reports.

## [0.1.0] - 2026-12-13
### Added
- Versioned OpenCode V2 native baseline (`global/AGENTS.md`, 6 specialist agents under `agents/`, `prompts/master-execution-prompt.md`, sanitized `configs/base.jsonc` and machine overlay examples).
- `bin/toolkit` CLI with immutable release staging (`chmod a-w`), atomic `0600` config rendering, symlink-preserving private backups, journaled per-repo profile `attach`/`detach`, read-only `telemetry` exporter, `doctor`, `uninstall`, and `rollback`.
- Hardened, self-contained Harbor 0.28.0 benchmark suite under `benchmarks/` with container-local runtime/credential isolation, unwritable aggregate-only collector, fail-closed `all_attempts_cost_per_pass` metrics, randomized interleaved paired execution, and deterministic mock-LLM CI smoke test.
- Core skills (`<=5`): `skill-creator` (with `validate_skill.py`), `skill-discovery`, `agent-maintainer` (with `summarize_telemetry.py`), `research-handoff`, `token-economy`.
- Per-repo domain profiles: `science` (`sciencejournal-audit`, `sciencejournal-operator` with runtime-enforced read-only/fixture guards, plus pinned K-Dense scientific skills) and `extensions` (`openchamber-extension` with repo/script guard).
- Pinned upstream manifest (`manifests/upstream.lock.json`) and `THIRD_PARTY_NOTICES.md`.
- Offline deterministic CI suite (`tests/` + `.github/workflows/ci.yml`).
