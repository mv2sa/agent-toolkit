---
name: skill-discovery
description: Use when a session reveals a repeated multi-step workflow, recurring user correction, hard-won debugging fix, or costly cross-project procedure that may merit a reusable skill. Do not use to auto-create skills without user approval or to duplicate existing skills or native OpenCode V2 features.
---

# Proactive Skill Discovery

Surface high-leverage candidates for reusable skills without cluttering `<available_skills>` or duplicating existing tooling.

## Candidate Signals
Propose a skill ONLY when at least one strong signal appears:
1. **Repetition:** The same multi-step workflow or correction happened 2+ times across sessions or repos.
2. **Hard-won gotcha:** A subtle non-obvious procedure took substantial effort to uncover and will recur.
3. **High-cost / high-risk routine:** A frequent workflow burns avoidable tokens or carries repeatable safety/compliance checks.

## Pre-Proposal Deduplication Gate (Mandatory)
Before proposing a new skill, check:
1. **Existing skills:** Would tightening an existing skill in `skills/core/` or `skills/profiles/` solve it?
2. **Native V2 / OpenChamber features:** Is it already handled by `AGENTS.md`, native `plan`/`build`, `subagent`, `worktree`, or `openchamber_memory`?
3. **Scope check:** Does it belong in a **project-local `.opencode/skills/`**, a **domain profile** (`science` / `extensions`), or **global `core`** (remember global core stays `<=5` skills to avoid standing token tax)?

## Proposal Format (<=6 Lines)
Present briefly at a natural checkpoint — never interrupt active execution or auto-create files:
- **Candidate:** `<skill-name>` (`core` | `profile:<name>` | `project-local`)
- **Trigger & Gap:** What recurring friction it eliminates (and why existing skills/rules don't cover it)
- **Benefit:** Expected correctness, safety, or token/time win
- **Validation:** Concrete fixture or matched eval to verify before adopting
- Ask: *"Want me to draft this with `skill-creator`?"*
