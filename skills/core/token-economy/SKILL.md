---
name: token-economy
description: Use when a session is burning high tokens/cost, planning a long multi-turn refactor, choosing models/agents to cut spend without losing accuracy, or debugging prompt-cache drops. Do not use for short single-file edits where default direct execution is already optimal.
---

# Token Economy (OpenCode V2 Cache-First Playbook)

Grounded in our 133-trial OpenCode V2 benchmark (`base-sol` 92–96% prompt cache hit; `$1.027` direct vs. `$1.609` mixed-orchestrator vs. `$1.993` aggressive coordinator; `base-luna` `$0.140` on bounded multi-turn tasks).

## Core Principles
1. **Protect prompt-cache prefix stability (95% input discount):**
   - Cached input costs 10–20x less than uncached input. Never churn system prompts, tool catalogs, or earlier messages mid-session unless compaction is genuinely required.
   - Measure optimizations by **`all_attempts_cost_per_pass`**, never raw token counts — pruning earlier history can bust prompt caches and *increase* dollar spend.
2. **Avoid the middle-manager tax:**
   - Implement directly in `build` for single-stream work. Delegating implementation edits to a subagent writer adds cold-cache reads, briefing turns, and diff re-inspection that typically cost +35% to +94% more than direct execution.
   - Use **model downshifting at the root** instead: start well-scoped, deterministic tasks directly in `build` on a fast 10–20x cheaper model (`gpt-6-luna#high`) and escalate to `gpt-6.2-sol#high` only when stuck.
3. **Delegate ONLY where isolation beats cache warmth:**
   - **Heavy recon (`@explorer`, `gpt-6-luna#high`):** Only when scanning `>15` unfamiliar files or `>100 KB` of raw logs/traces that would bloat main context and trigger early compaction.
   - **Bounded reviews (`@reviewer` / `@security-reviewer`):** Cap at **1 autonomous pass** per turn/milestone, blocking (`critical`/`high`) defects only, `<=30` lines, and reuse `sessionID` on follow-ups. Unbounded nitpick loops inflate cost 4–5x.
4. **Keep tool outputs lean:**
   - Read targeted line ranges (`offset`/`limit`) instead of dumping whole multi-thousand-line files.
   - Filter verbose test/build logs (`pytest -q`, `--tb=short`, `tail`) so raw logs don't crowd working context.
   - Keep global `~/.config/opencode/skills/` to `<=5` core skills; attach domain profiles per repo so unrelated repos pay zero standing `<available_skills>` tax.
