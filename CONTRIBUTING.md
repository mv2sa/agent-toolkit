# Contributing to `mv2sa/agent-toolkit`

`mv2sa/agent-toolkit` treats agent configuration like production software. Every change follows the repository principles in [`AGENTS.md`](AGENTS.md), and every new specialist agent (`agents/*.md`) or skill (`skills/`) must clear the evidence-gated lifecycle below.

## Repository Principles & Pull Request Standards

1. **Public-first & zero migration baggage:** Do not add references to `oh-my-opencode-slim`, `opencode-patches`, personal paths, credentials, raw transcripts, or opinionated personal provider bans to runtime code (`bin/`, `lib/`), `configs/`, `agents/`, `global/`, `README.md`, or CLI tests. Keep `doctor` and installer checks generic.
2. **Provider-agnostic shipped defaults:** `configs/base.jsonc` and `agents/*.md` omit hardcoded `model:` values so subagents automatically inherit the user's active OpenCode session model. Put optional cross-family model routing in `configs/examples/` and `~/.config/agent-toolkit/machine.local.jsonc` (`agents.<id>.model`).
3. **Pure OpenCode V2 native schema only:** Validate config, agent, permission, and policy fields against `https://opencode.ai/docs/config`, `/agents`, and `/policies` (CI rejects deprecated V1 keys and invalid policy actions).
4. **Always benchmark behavior changes:** Any PR that adds or materially changes `agents/`, `skills/`, or `global/AGENTS.md` must include matched benchmark evidence (or explain explicitly why behavior, trigger rates, and standing token overhead are unchanged). GitHub Actions automatically applies the shared `@mv2sa` PR intake labels (`size:XS`–`size:XXL`, `review:*`, `needs:*`, `human:*` via `.github/workflows/pr-intake.yml`) and adds `needs:benchmark` to PRs modifying those paths until matched `benchmarks/reports/<run>/report.md` and `summary.json` artifacts are committed (or a maintainer adds `benchmark:exempt` for verified non-behavioral edits).
5. **PR hygiene & independent review:** Use `.github/PULL_REQUEST_TEMPLATE.md`, run the full offline CI suite locally, cite exact commands and outcomes, complete a bounded local review (`@security-reviewer` on installer/config/benchmark trust boundaries; `@reviewer` on multi-file refactors), and **wait for GitHub Copilot PR code review** and resolve review threads before merging.
6. **Companion extension sync:** Any change to `bin/toolkit` JSON CLI contracts (`model` / `doctor`), `machine.local.jsonc` routing keys, or `state.json` must be checked against [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion) and updated there when needed.
7. **Capability vs. orchestration boundary:** `mv2sa/agent-toolkit` owns only reusable, independently benchmarkable specialist behavior, skills, generic defaults, and evidence gates — never external orchestration concerns (persistent identities, social relationships, project/platform rules, assignments and per-run routing, budgets, approvals, history, or live/product outcome evaluation — distinct from Toolkit's isolated capability benchmark evaluation). Harnesses translate abstract capabilities and required tools into verified, permitted implementations; capability never grants authority, absence must be explicit, and alternative runtimes can implement the same capability contracts without Toolkit. See [`docs/CAPABILITY_VS_ORCHESTRATION.md`](docs/CAPABILITY_VS_ORCHESTRATION.md).

## Capability vs. Orchestration Placement Test & Sanitized Feedback

Before proposing a new specialist, skill, rule, or default, apply the full architecture specification and 6-step placement test in [`docs/CAPABILITY_VS_ORCHESTRATION.md`](docs/CAPABILITY_VS_ORCHESTRATION.md):

- **Toolkit (Capability Layer):** Reusable, independently benchmarkable specialist behavior, skills/validators, generic defaults, and empirical evidence gates.
- **External Orchestrator:** Persistent identities, social relationships, project/platform rules, assignments and per-run routing, budgets, approvals, history, and outcome evaluation.
- **Harness / Runtime:** Translates abstract capabilities and required tools into verified, permitted implementations; enforces that capability never grants authority, absence is explicit (fail closed), and alternative runtimes can implement the same contracts without Toolkit.
- **Target Repo `AGENTS.md`:** Single-repository conventions and project-local contracts.

**Sanitized feedback from external orchestrators:** When outcome evaluation in an external orchestrator surfaces a recurring cross-project capability gap, strip all persistent identities, social relationships, private repository/team/account/project identifiers, platform policies, credentials, and raw transcripts first. Distill the lesson into a generic problem statement, synthetic public-safe fixtures, and objective success criteria, then route it through the End-of-Run Session Proposal Flow and Required Acceptance & Benchmark Gates below.

## End-of-Run Session Proposal Flow

During normal work in any repository, an agent session may notice a recurring cross-repo workflow, a non-obvious institutional constraint, or a genuine specialist gap.

1. **Never interrupt the task or auto-create files.** Finish the user's requested work first.
2. **Pre-check before proposing:**
   - Verify the idea is **not** a one-off fix, a single-repo convention (put that in that repo's `AGENTS.md`), or an existing native OpenCode V2 / OpenChamber capability.
   - Verify it passes the **Capability vs. Orchestration placement test** in [`docs/CAPABILITY_VS_ORCHESTRATION.md`](docs/CAPABILITY_VS_ORCHESTRATION.md) (reusable, independently benchmarkable capability — not orchestrator identities, social relationships, project/platform rules, routing, budgets, approvals, history, or live/product outcome evaluation) and is sanitized of all private repository, team, account, and project details.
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

Before designing or running a gate evaluation, apply [Keeping Benchmark Tests Simple and Valid](#keeping-benchmark-tests-simple-and-valid).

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

## Keeping Benchmark Tests Simple and Valid

Keep benchmark harnesses small enough to debug quickly without weakening experimental rigor:

1. **Start with the smallest test:** Use existing tools and the smallest test that can answer the question.
2. **Justify added infrastructure:** Add infrastructure only when you can name the specific risk it controls or the validity requirement it meets.
3. **Pause and simplify when setup dominates:** If setup takes more work than testing the hypothesis, pause and simplify. Keep privacy safeguards, spending limits, and required experimental controls intact.

**Stage-specific setup checks:** Before an expensive run, pass one synthetic case through the real setup steps without calling a model. Do not share one error message across multiple checks; report only the failed stage and a safe reason—for example, `fixture validation: missing expected field`—without exposing secrets, credentials, or local paths. This checks setup only and does not count as benchmark evidence.
