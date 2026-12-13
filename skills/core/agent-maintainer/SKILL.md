---
name: agent-maintainer
description: Use when auditing agent performance, cutting high token/cost spend, debugging prompt-cache drops, proposing evidence-based edits to AGENTS.md or specialist prompts (agents/*.md), tuning model routing, or diagnosing over-delegation or review-loop cost spikes from redacted telemetry or benchmark reports. Do not use to read live opencode.db directly, inspect raw transcripts, silently mutate live configs, or for short routine single-file edits.
---

# Agent Maintainer & Cache-First Cost Tuning

Propose minimal, verifiable improvements to `global/AGENTS.md`, `agents/*.md`, and model/execution strategies grounded strictly in redacted aggregate telemetry and matched benchmarks.

## Hard Privacy & Safety Boundaries
- **Never** read live `opencode.db`, auth/credential stores, or raw session transcripts directly.
- Consume **only** redacted aggregate JSON from `bin/toolkit telemetry --days <N>` and redacted summaries under `benchmarks/reports/*/summary.json`.
- **Never** edit live `~/.config/opencode/` directly — propose changes against `~/workspace/agent-toolkit/` (versioned repo) and wait for explicit approval + matched validation before release.

## Audit & Token-Economy Checklist
Run `python3 scripts/summarize_telemetry.py <telemetry.json>` (or pipe `bin/toolkit telemetry --days 30`) and inspect:
1. **Prompt-cache prefix stability (95% input discount):** Flag warm cache hit `<85%`. Never churn system prompts, tool catalogs, or earlier history mid-session; always evaluate optimizations by **`all_attempts_cost_per_pass`**, never raw token counts.
2. **Middle-manager tax:** Prefer direct execution in `build` for single-stream work (delegated writer loops typically add +35–94% cost). Flag if primary + child steps exceed direct execution without pass-rate lift.
3. **Bounded reviews & recon:** Flag if `@reviewer` or `@security-reviewer` exceeds `1.5` calls per root session (cap at 1 autonomous blocking-only pass and reuse `sessionID`). Use `@explorer` only when scanning `>15` unfamiliar files or `>100 KB` of raw logs.
4. **Escalation discipline:** Verify `@architect` fires only on repeated failures (`2+`) or high-blast-radius design, never on routine tasks.
5. **Model routing & lean outputs:** Start bounded deterministic work directly on a 10–20x cheaper model (`gpt-6-luna#high`) before escalating to frontier (`gpt-6.2-sol#high`); read targeted line ranges (`offset`/`limit`) and filter verbose test logs (`pytest -q`, `--tb=short`).

## Proposal Contract
Every proposed prompt, model-routing, or **new specialist agent** change MUST go through an approved proposal issue (`.github/ISSUE_TEMPLATE/new-agent-proposal.yml` for new agents, per `CONTRIBUTING.md`) and specify:
- **Observed metric / gap** (exact numbers & window from redacted telemetry / benchmark report)
- **Clear success criteria & isolated hypothesis** (change either prompt OR model route, never both in one experiment)
- **Exact minimal diff** (`global/AGENTS.md` or `agents/<name>.md`)
- **Concrete benchmark targets** (control vs. treatment arms, `k>=2–3` repeats, 0 false-positive spawns on routine edits, and rollback/rejection criteria)
