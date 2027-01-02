---
name: skill-creator
description: Use when creating a new OpenCode V2 skill from scratch, refactoring an existing skill, tightening trigger descriptions, or building deterministic helpers and trigger/outcome evals for a skill. Do not use for one-off task notes or project-local conventions that belong in AGENTS.md.
---

# Skill Creator (OpenCode V2 Native)

Distilled from Anthropic's `skill-creator` (Apache-2.0) and Superpowers `writing-skills` (MIT), adapted for OpenCode V2 (`~/.config/opencode/skills/` and `<repo>/.opencode/skills/`).

## When to Create vs. Skip
- **Create a skill** when a workflow is non-obvious, repeats across sessions/repos, benefits from structured gates or deterministic helper scripts, and has clear positive/negative trigger boundaries.
- **Do not create a skill** for one-off fixes, trivial commands, project-only conventions (put those in project `AGENTS.md`), or capabilities already built natively into OpenCode V2 / OpenChamber.

## Authoring Loop (ISSUE -> RED -> GREEN -> REFACTOR)
1. **Check ledger & require a proposal issue:** Inspect `manifests/skill-decisions.json` (never re-introduce a rejected skill without new counter-evidence), existing core/profile skills, and native OpenCode V2/OpenChamber tools. Before adding a skill to `mv2sa/agent-toolkit`, ensure there is an approved GitHub proposal issue (`.github/ISSUE_TEMPLATE/new-skill-proposal.yml`) with explicit success criteria and benchmark targets on models that fit the task and budget (see `CONTRIBUTING.md`).
2. **Establish baseline (RED):** Observe or document the concrete failure mode without the skill (rationalization, skipped check, unsafe action, or wasted tokens).
3. **Define scope & contract:**
   - **Placement:** `skills/core/<name>/` (global, strict budget `<=5` total) OR `skills/profiles/<profile>/<name>/` (per-repo attach only so unrelated repos pay zero standing `<available_skills>` token tax).
   - **Frontmatter (`SKILL.md`):**
     - `name`: lowercase kebab-case matching folder name.
     - `description`: **Triggering conditions and exclusions ONLY** (start with `"Use when..."`, include `"Do not use for..."`). Never summarize the internal workflow in `description` — otherwise agents follow the summary instead of reading the skill.
   - **Body (`SKILL.md`):** Keep concise (`<=180` lines ideal, hard cap `300` lines). Use imperative steps, explicit inputs/outputs, hard safety boundaries, and at most one crisp example. Move heavy reference tables into `references/` and deterministic checks into `scripts/`.
4. **Ship a deterministic helper (`scripts/`):** Always create at least one syntax-checked, stdlib-only Python or shell validator/helper script under `scripts/` (e.g., linting inputs, checking schema/rules, or running safety gates) whenever the skill checks files, configs, code, or policies — never rely solely on prose.
5. **Validate structurally & locally:** Run `python3 scripts/validate_skill.py <path/to/skill-dir>` (zero errors, zero broken relative refs, zero secret/PII patterns) and smoke-test your `scripts/` helper offline on sample inputs (confirming `scripts/` exists and executes cleanly).
6. **Ship starter trigger eval fixture (`evals/triggers.json`):** Always save a starter `evals/triggers.json` inside the skill directory containing balanced `"positive"` (`should_trigger: true`) and hard near-miss `"negative"` (`should_trigger: false`) test prompts (at least 5 each for a starter fixture, `N>=20` each for full release benchmarking).
   - **Do NOT spawn nested live `opencode` LLM loops during skill authoring** unless the user explicitly requests running a live trigger/outcome benchmark (use the repo's benchmark harness for live evals).
