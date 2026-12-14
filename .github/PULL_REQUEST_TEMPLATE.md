## Summary
- What changed and why:

## Verification
- [ ] Offline CLI, structure, security & V2 schema tests pass (`uv run --with pytest pytest -q tests/test_toolkit_cli.py tests/test_structure_and_security.py`)
- [ ] Benchmark isolation tests pass (`cd benchmarks && uv run pytest -q ../tests/test_benchmark_isolation.py`)
- Exact commands run & outcomes:

## Benchmark Evidence (Required for `agents/`, `skills/`, or `global/AGENTS.md` behavior changes)
- [ ] Not applicable (installer, CLI, tests, or docs only; no agent/skill/policy behavior change)
- [ ] Matched benchmark report linked (`benchmarks/reports/...`) showing control vs. treatment pass rate, `all_attempts_cost_per_pass`, and non-nudged trigger/FP restraint:

## Public-Readiness & Principles Checklist
- [ ] Zero secrets, personal paths, raw transcripts, or private IDs
- [ ] Zero third-party migration or personal workstation baggage (`oh-my-opencode-slim`, `opencode-patches`, personal provider bans) in runtime code, configs, or README
- [ ] Provider-agnostic defaults (`configs/base.jsonc` and `agents/*.md` omit hardcoded `model:`)
- [ ] Pure native OpenCode V2 schema only (no deprecated V1 keys or invalid `policies` actions)
- [ ] Companion sync checked: changes to `bin/toolkit` CLI JSON output (`model` / `doctor`), `machine.local.jsonc`, or `state.json` have been checked against [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion) (or N/A)
- [ ] Bounded independent review completed (`@security-reviewer` on trust boundaries / `@reviewer` on multi-file changes)
