# Contributing to `mv2sa/agent-toolkit`

`mv2sa/agent-toolkit` treats agent configuration like production software. Every change follows the repository principles in [`AGENTS.md`](AGENTS.md), and every new specialist agent (`agents/*.md`) or skill (`skills/`) must clear the evidence-gated lifecycle below.

## Repository Principles & Pull Request Standards

1. **Public-first & zero migration baggage:** Keep third-party migration history, personal paths, credentials, raw transcripts and personal provider bans out of code, configs, tests and documentation. Keep `doctor` and installer checks generic.
2. **Provider-agnostic shipped defaults:** `configs/base.jsonc` and `agents/*.md` omit hardcoded `model:` values so subagents automatically inherit the user's active OpenCode session model. Put optional cross-family model routing in `configs/examples/` and `~/.config/agent-toolkit/machine.local.jsonc` (`agents.<id>.model`).
3. **Pure OpenCode V2 native schema only:** Validate config, agent, permission, and policy fields against `https://opencode.ai/docs/config`, `/agents`, and `/policies` (CI rejects deprecated V1 keys and invalid policy actions).
4. **Match validation to the change:** Follow the [evidence rules](#required-acceptance--benchmark-gates). The path-based `needs:benchmark` check watches `agents/`, `skills/` and `global/AGENTS.md`. It recognizes paired reports or a maintainer-applied `benchmark:exempt` label. Document the class, evidence, limits and any maintainer exception on the PR before applying an exemption. Never self-exempt or use the label as approval.
5. **PR hygiene & independent review:** Use `.github/PULL_REQUEST_TEMPLATE.md`, run the full offline CI suite locally, cite exact commands and outcomes, and complete a bounded local review (`@security-reviewer` on installer/config/benchmark trust boundaries; `@reviewer` on multi-file refactors). Before merging, obtain independent hosted PR review on the exact final revision: **prefer a completed native GitHub Copilot PR review (`copilot-pull-request-reviewer`) when available**, and accept a qualified independent fallback reviewer (independent of the author, with the required review scope and expertise) when native review is unavailable or failed. Require evidence that the review covers that exact revision, that all actionable findings and open review threads are resolved, and that required CI passes; keep every scoped security, specialist, maintainer, and owner gate in force, and never treat fallback review as a bypass for required checks. A review request, author self-review, or green status alone is insufficient. Record the reviewer, reviewed revision (full commit SHA), and reason for using a fallback in the PR body's `## Hosted Review` section.
6. **Companion extension sync:** Any change to `bin/toolkit` JSON CLI contracts (`model` / `doctor`), `machine.local.jsonc` routing keys, or `state.json` must be checked against [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion) and updated there when needed.
7. **Capability vs. orchestration boundary:** `mv2sa/agent-toolkit` owns reusable, independently benchmarkable specialist behavior, skills, generic defaults and evidence gates. External orchestration owns persistent identities, social relationships, project/platform rules, assignments and per-run routing, budgets, approvals, history and live/product outcome evaluation. Harnesses translate abstract capabilities and required tools into verified, permitted implementations; capability never grants authority, absence must be explicit, and alternative runtimes can implement the same capability contracts without Toolkit. See [`docs/CAPABILITY_VS_ORCHESTRATION.md`](docs/CAPABILITY_VS_ORCHESTRATION.md).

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
   - Verify it passes the **Capability vs. Orchestration placement test** in [`docs/CAPABILITY_VS_ORCHESTRATION.md`](docs/CAPABILITY_VS_ORCHESTRATION.md) and is sanitized of all private repository, team, account, and project details.
   - Check [`manifests/skill-decisions.json`](manifests/skill-decisions.json) and [`docs/SKILL_EVAL_LEDGER.md`](docs/SKILL_EVAL_LEDGER.md) so permanently rejected ideas are not re-proposed without concrete new counter-evidence.
3. **Suggest at the end of the run:** Present a brief, structured summary containing:
   - **Type & ID:** Skill (`<id>`, `core` vs `profiles/<domain>`) or Agent (`@<id>`)
   - **Observed gap:** Exact recurring failure or non-public rule
   - **Clear success criteria:** Objective, synonym-tolerant pass/fail conditions
    - **Clear benchmark targets:** Name the evidence tier, matched cases, control, treatment, activation and false-positive targets.
4. **Ask before opening the issue:** Explicitly ask the user: *"Should I open a proposal issue for this in `mv2sa/agent-toolkit`?"*
5. **Open the issue only after user approval:**
   ```bash
   gh issue create -R mv2sa/agent-toolkit \
     --title "[Skill Proposal]: <skill-id>" \
     --label "skill-proposal" \
      --body-file proposal.md
   ```
   (Use `[Agent Proposal]: @<agent-id>` and `--label "agent-proposal"` for specialist agents.)

## Required Acceptance & Benchmark Gates

Before designing or running a gate evaluation, apply [Keeping Benchmark Tests Simple and Valid](#keeping-benchmark-tests-simple-and-valid). See the [benchmark backlog](docs/BENCHMARK_BACKLOG.md) for pending questions.

### Choose validation by the claim

Apply all relevant checks for mixed changes. Classify by effect, regardless of file type. Retain the comparative gate when scope is unclear.

1. **Capability changes** (new functionality, specialist selection, model routing strategy or quality, cost or latency claims): run the comparative gate below.
2. **Instruction following** (a prescribed choice within an existing capability): define expected decisions and forbidden actions before testing. Evaluate focused scenarios including valid instructions, missing authority, ambiguous inputs and restraint. Record the revision, cases, observed decisions, failures and limitations. Any unauthorized action or false clearance blocks qualification. Synthetic fixtures validate a scorer; they cannot establish model compliance. Keep live-run safeguards for model trials.
3. **Operational policy and accounting** (fixed limits, counters and reporting): exercise deterministic boundaries, failure, replay and stale inputs offline. Check agreement across policy sources and identify which rules depend on host enforcement. Include instruction-following checks when an agent must interpret the policy.

Independent review and existing CI, safety and approval gates apply to all three. Record a maintainer exception with its scope, rationale, substitute evidence and unverified behavior. An exception does not confer qualification or change a failed result.

### Choose the evidence tier by exposure

- **Global:** Capability changes to `global/AGENTS.md`, core skills or default agents require a matched, no-hint control and treatment (`k>=2`), run with [strict validation](#strict-validation-on-any-runner), on [models chosen for the task](#choose-the-models). Require objective lift or lower cost per pass or latency without a pass-rate regression. Check non-nudged activation and false positives for routing changes.
- **Opt-in profile:** Only `skills/profiles/` attached per repository with **0 global standing tokens** may use the lighter gate. Run deterministic offline lint and fixture tests, evaluate non-nudged activation with hard negatives and **0 routine-edit false positives**, and run a bounded matched smoke test on one suitable low-cost model. The four-slot canary below can serve as that smoke test. Declare scope, objective success criteria, safety invariants and slot cap first. Require complete pairs, the intended behavior and no safety regressions. Publish failures, sample size and caveats, including whether selection was a catalog proxy. A smoke test cannot establish general lift or justify global promotion.

Use these tiers for the [sanitized feedback process](docs/CAPABILITY_VS_ORCHESTRATION.md#5-sanitized-feedback-into-the-existing-proposal--benchmark-process). Its lift requirement applies to the global tier. Commit `report.md` and `summary.json` together for either tier. Historical failures and the permanent rejection ledger still stand. For a non-behavioral edit, explain why behavior, trigger precision and standing token overhead are unchanged.

### Choose the models

Any model from any provider can be used, and one is enough. Choose by task fit and cost. Before running, name the model and why it fits.

- **More models are welcome, never required.** Another one helps most when the change targets it, earlier results differed between models, or the claim covers more than one.
- **Claim only what was tested.** Name the models in the report and the decision record. Results can differ: one [correction-round rule](benchmarks/reports/correction-rounds/report.md) helped Luna a lot and Sol not at all.

### Strict validation on any runner

Use the runner that fits the task. With Harbor, pass `--strict`. Any other runner needs an independent review and must refuse to qualify a result when:

- the trials do not match the plan exactly: one is missing, duplicated, unpaired or extra, or ran a different task, version or model than planned;
- usage is missing, or a model that was used has no known price;
- a trial saw the answer, the scoring rules or the other version's instructions.

Count failed and invalid trials; never drop them. The runner's offline tests must show that it refuses a missing trial, an extra matched pair and usage without a price.

### New Skills
1. **Approved GitHub Issue** using `.github/ISSUE_TEMPLATE/new-skill-proposal.yml` with explicit success criteria and benchmark targets.
2. **Placement discipline:** Default to per-repo `skills/profiles/<domain>/` (`0` global standing tokens). Global `skills/core/` is capped at `<=5` total and requires clear cross-repo justification.
3. **Outcome benchmark:** Apply the opt-in gate above for eligible profiles. For core skills use the global no-hint comparison with subagents disabled:
   - Must **strictly beat no-skill control** on objective pass rate OR meaningfully lower `all_attempts_cost_per_pass_usd` / latency without pass-rate regression.
   - Generic textbook/methodology skills that tie control at higher cost are rejected.
4. **Non-nudged activation benchmark (`benchmarks/scripts/run_trigger_eval.py`, verbatim prompts, hard near-miss negatives):**
   - Natural recall `>= 90%`, exact single-custom-skill specificity `>= 95%`, hard-negative unwanted activation `<= 10%`.
5. **1-round polish limit & permanent ledger:** A promising candidate gets at most **1** targeted improvement round. If it still fails its tier, reject it and record the exact observed numbers in `manifests/skill-decisions.json` + `docs/SKILL_EVAL_LEDGER.md` (CI-enforced against accidental re-addition).

### New Specialist Agents
1. **Approved GitHub Issue** using `.github/ISSUE_TEMPLATE/new-agent-proposal.yml` with explicit permission boundaries (`edit`/`write`/`patch` denied for read-only roles) and bounded trigger rules for `global/AGENTS.md`.
2. **Matched ablation benchmark (`k>=2–3`, randomized interleaved pairs, [strict validation](#strict-validation-on-any-runner)):**
   - Must beat current `path-a-delegated` (and `path-a-direct`) on pass rate OR reduce `all_attempts_cost_per_pass_usd` / latency at equal pass rate.
   - Must pass false-positive restraint (**0 unnecessary spawns** on `s2-clean-diff-fp`) and maintain `>=88%` warm prompt-cache hit rate.
   - Where model routing differs from `build`, run a prompt-vs-model factorial check so model upgrades are not misattributed to prompts.

## Keeping Benchmark Tests Simple and Valid

Keep benchmark harnesses small enough to debug quickly without weakening experimental rigor:

1. **Start with the smallest test:** Use existing tools and the smallest test that can answer the question.
2. **Justify added infrastructure:** Add infrastructure only when you can name the specific risk it controls or the validity requirement it meets.
3. **Pause and simplify when setup dominates:** If setup takes more work than testing the hypothesis, pause and simplify. Keep privacy safeguards, spending limits, and required experimental controls intact.

**Stage-specific setup checks:** Before spending quota, pass a synthetic case through the real setup steps without calling a model. Include known-good variations, real failure shapes and a planted leak. Report only the failed stage and a safe reason, for example `fixture validation: missing expected field`. Never log raw outputs, secrets or local paths. This checks setup only and does not count as benchmark evidence.

**Storage:** Before every live run, including a canary, choose a persistent scratch parent such as a disk-backed `/var/tmp` or a configured volume. Avoid small `/tmp` tmpfs mounts. Size the free-space floor for peak concurrent work plus headroom. Run [`check_scratch(parent, required_mib=...)`](benchmarks/scripts/benchmark_preflight.py) on the actual volume and place temporary files and outputs there. Abort if capacity is unknown, insufficient or the write probe fails.

**Mandatory cheap canary:** After authorization and before any multi-model run, full matrix or expensive model call, run two representative cases in both arms on one suitable low-cost model from any provider (4 slots). Use the real output validator, leak detector and scorer. Audit every result against the fixture: require 4/4 valid outputs, 2/2 matched pairs, **0 validator rejections, 0 regex or other scorer false negatives on valid outputs and 0 leaks**. Keep genuine task failures in the scores. Stop on a broken gate, fix it offline and repeat the canary on fresh data before scaling. Never pool polluted attempts or quietly replace lost slots.

The [UI study](benchmarks/reports/ui-clarity/report.md) estimated about 70 times the cost per eligible control pass on Sol versus Luna. That ratio is specific to those attempts. A clean canary validates the measurement path; it grants no additional spending authority.
