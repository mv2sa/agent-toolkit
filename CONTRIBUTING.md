# Contributing New Agents & Skills

`mv2sa/agent-toolkit` enforces a strict evidence-gated lifecycle for every new specialist agent (`agents/*.md`) and skill (`skills/`). No agent or skill is added unbenchmarked, and nothing that fails to beat no-skill / no-agent control is kept.

## End-of-Run Session Proposal Flow

During normal work in any repository, an agent session may notice a recurring cross-repo workflow, a non-obvious institutional constraint, or a genuine specialist gap.

1. **Never interrupt the task or auto-create files.** Finish the user's requested work first.
2. **Pre-check before proposing:**
   - Verify the idea is **not** a one-off fix, a single-repo convention (put that in that repo's `AGENTS.md`), or an existing native OpenCode V2 / OpenChamber capability.
   - Check [`manifests/skill-decisions.json`](manifests/skill-decisions.json) and [`docs/SKILL_EVAL_LEDGER.md`](docs/SKILL_EVAL_LEDGER.md) so permanently rejected ideas are not re-proposed without concrete new counter-evidence.
3. **Suggest at the end of the run:** Present a brief, structured summary containing:
   - **Type & ID:** Skill (`<id>`, `core` vs `profiles/<domain>`) or Agent (`@<id>`)
   - **Observed gap:** Exact recurring failure or non-public rule
   - **Clear success criteria:** Objective, synonym-tolerant pass/fail conditions
   - **Clear benchmark targets:** Specific no-hint Harbor task(s), `luna` & `sol` control-vs-treatment gates, and non-nudged activation / false-positive targets
4. **Ask before opening the issue:** Explicitly ask the user: *"Should I open a proposal issue for this in `mv2sa/agent-toolkit`?"*
5. **Open the issue only after user approval:**
   ```bash
   gh issue create -R mv2sa/agent-toolkit \
     --title "[Skill Proposal]: <skill-id>" \
     --label "skill-proposal" \
     --body-file /tmp/opencode/proposal.md
   ```
   (Use `[Agent Proposal]: @<agent-id>` and `--label "agent-proposal"` for specialist agents.)

## Required Acceptance & Benchmark Gates

### New Skills
1. **Approved GitHub Issue** using `.github/ISSUE_TEMPLATE/new-skill-proposal.yml` with explicit success criteria and benchmark targets.
2. **Placement discipline:** Default to per-repo `skills/profiles/<domain>/` (`0` global standing tokens). Global `skills/core/` is capped at `<=5` total and requires clear cross-repo justification.
3. **No-hint 2×2 outcome benchmark (`gpt-6-luna#high` & `gpt-6.2-sol#high`, `k>=2`, subagents disabled, `--strict`):**
   - Must **strictly beat no-skill control** on objective pass rate OR meaningfully lower `all_attempts_cost_per_pass_usd` / latency without pass-rate regression.
   - Generic textbook/methodology skills that tie control at higher cost are rejected.
4. **Non-nudged activation benchmark (`benchmarks/scripts/run_trigger_eval.py`, verbatim prompts, hard near-miss negatives):**
   - Natural recall `>= 90%`, exact single-custom-skill specificity `>= 95%`, hard-negative unwanted activation `<= 10%`.
5. **1-round polish limit & permanent ledger:** A promising candidate gets at most **1** targeted improvement round. If it still does not beat control, reject it and record its exact `luna`/`sol` numbers in `manifests/skill-decisions.json` + `docs/SKILL_EVAL_LEDGER.md` (CI-enforced against accidental re-addition).

### New Specialist Agents
1. **Approved GitHub Issue** using `.github/ISSUE_TEMPLATE/new-agent-proposal.yml` with explicit permission boundaries (`edit`/`write`/`patch` denied for read-only roles) and bounded trigger rules for `global/AGENTS.md`.
2. **Matched ablation benchmark (`k>=2–3`, randomized interleaved pairs, `--strict`):**
   - Must beat current `path-a-delegated` (and `path-a-direct`) on pass rate OR reduce `all_attempts_cost_per_pass_usd` / latency at equal pass rate.
   - Must pass false-positive restraint (**0 unnecessary spawns** on `s2-clean-diff-fp`) and maintain `>=88%` warm prompt-cache hit rate.
   - Where model routing differs from `build`, run a prompt-vs-model factorial check so model upgrades are not misattributed to prompts.
