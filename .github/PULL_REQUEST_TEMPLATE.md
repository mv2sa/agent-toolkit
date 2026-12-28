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
- [ ] Capability vs. orchestration boundary preserved (`docs/CAPABILITY_VS_ORCHESTRATION.md`): stays within reusable, independently benchmarkable capabilities/defaults/evidence gates; excludes external orchestrator state (persistent identities, social relationships, project/platform rules, assignments/per-run routing, budgets, approvals, history, live/product outcome evaluation), private repo/team/account/project names, and authority-granting capability claims
- [ ] Provider-agnostic defaults (`configs/base.jsonc` and `agents/*.md` omit hardcoded `model:`)
- [ ] Pure native OpenCode V2 schema only (no deprecated V1 keys or invalid `policies` actions)
- [ ] Companion sync checked: changes to `bin/toolkit` CLI JSON output (`model` / `doctor`), `machine.local.jsonc`, or `state.json` have been checked against [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion) (or N/A)
- [ ] Bounded independent review completed (`@security-reviewer` on trust boundaries / `@reviewer` on multi-file changes)

## Provenance

<!-- Maintainers: record actual development and local internal-review provenance for this HEAD (external contributors: optional).
     Paste verbatim output from `bin/toolkit provenance collect --format markdown`
     (pass `--prior-body <saved-pr-body.md>` on follow-up fix rounds to preserve revision history;
     add `--dev` / `--review-pass` when authoring from an external client, or `--manual-only` / `--missing-telemetry <reason>`).
     Keep round-by-round review narratives in a separate section rather than hand-rewriting `## Provenance`.
     Never include secrets, local paths, session IDs, prompts, or raw transcripts. -->

- **Authorship / telemetry:**
- **Development:**
- **Internal review:**
