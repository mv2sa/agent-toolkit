# Capability vs. Orchestration Architecture

`mv2sa/agent-toolkit` is strictly a **capability layer**. It packages reusable, independently benchmarkable specialist behavior, skills, generic defaults, and empirical evidence gates — and deliberately excludes external orchestration concerns such as persistent identities, social relationships, project/platform rules, assignments and per-run routing, budgets, approvals, execution history, and outcome evaluation.

Keeping capability, orchestration, and harness translation cleanly separated prevents unmeasured prompt bloat, keeps this repository public-first and runtime-portable, and ensures capabilities never silently turn into authority.

## 1. Layer Ownership Matrix

| Layer | Owns | Explicitly Does **Not** Own |
| --- | --- | --- |
| **Agent Toolkit (`mv2sa/agent-toolkit`)** — *Capability Layer* | Reusable, independently benchmarkable specialist behavior (`agents/*.md`), reusable skills and deterministic validators (`skills/core/`, `skills/profiles/<domain>/`), generic provider- and model-agnostic defaults (`configs/base.jsonc`, `configs/examples/`, installer/doctor hygiene), and empirical evidence gates including isolated capability benchmark tasks and scorers (`benchmarks/`, `manifests/skill-decisions.json`, `docs/SKILL_EVAL_LEDGER.md`). | Persistent identities, social relationships, project/platform rules, assignments and per-run routing, spend/token budgets, approval state machines, persistent cross-run history, or live orchestration/product outcome evaluation. |
| **External Orchestrator** — *Orchestration Layer* | Persistent identities (named actors, long-lived worker records, personas), social relationships (teams, hierarchies, collaboration/trust graphs), project and platform rules (tenant/workspace policies, release/workflow rules), assignments and per-run routing (task allocation, dynamic model/provider selection, queues, fallbacks), budgets (spend/token/time caps and accounting), approvals (human sign-off, trade-off decisions, release gates), history (cross-session logs, memory, audit trails, transcripts), and live orchestration/product outcome evaluation (grading real task/product results against business or project goals, retries, reassignments — distinct from Toolkit's isolated capability benchmark evaluation). | Bypassing Toolkit's empirical benchmark gates or leaking private/orchestrator-specific state into shared public capability definitions. |
| **Harness / Runtime** — *Translation & Enforcement Layer* | Translating abstract capabilities and required tools into verified, permitted local implementations (subagents, skills, MCP servers, scripts, native tools); enforcing tool permissions, isolation, and policy boundaries; surfacing missing, disabled, unverified, or denied capabilities explicitly. | Granting authority from prompts or skills alone, silently substituting unverified tools, or requiring `agent-toolkit` to exist for alternative runtimes to fulfill an abstract capability contract. |
| **Target Repository (`<repo>/AGENTS.md` & repo docs)** — *Repo-Local Policy* | Single-repository conventions, local architecture invariants, module-specific test/release commands, and project-local review contracts. | Cross-repo reusable capability packaging or global standing token overhead on unrelated repositories. |

## 2. Harness Translation Contract & Non-Negotiable Invariants

Between an external orchestrator (or user task) and concrete execution sits the **harness** (for example, OpenCode V2, OpenChamber, or another agent runtime). The contract across this boundary obeys four non-negotiable invariants:

1. **Abstract-to-concrete translation:** Orchestrators and tasks declare needs in terms of **abstract capabilities and required tools** (e.g., "read-only code review", "read-only security audit", "deterministic SVG topology check", "headless 3D mesh verification") rather than hard-coding private implementation paths. The harness translates those abstract capabilities and required tools into **verified, permitted implementations** available in the active environment.
2. **Capability never grants authority:** Having a specialist agent, skill, script, or MCP tool defined in `agent-toolkit` (or installed in a workspace) confers **zero authority** on its own. Capabilities describe *how* to perform a class of work well; they never authorize mutating protected files, spending budget, accessing secrets or external networks, acting under a persistent identity, bypassing approvals, or merging/deploying changes. Effective authority comes strictly from the harness's enforced permissions/policies and the orchestrator's or owner's explicit approvals and budgets.
3. **Absence must be explicit (fail closed):** If a requested capability, specialist, skill, or required tool is missing, disabled, unverified, or denied by policy, the harness must surface that absence explicitly and fail closed. It must never silently fall back to an unverified substitute, fabricate output, conceal a denied tool check, or claim the capability ran. Any fallback or reassignment after an explicit absence belongs to the external orchestrator or user.
4. **Alternative runtimes can implement without Toolkit:** `agent-toolkit` is an optional, standalone reference implementation of the capability layer — not a mandatory runtime dependency. Alternative runtimes and harnesses can fulfill the same abstract capability and required-tool contracts with their own verified, permitted implementations without installing `mv2sa/agent-toolkit`, and `mv2sa/agent-toolkit` remains standalone without depending on any specific external orchestrator.

## 3. Concrete Examples (Generic & Public)

### Belongs in `mv2sa/agent-toolkit` (Capability Layer)
- A reusable, read-only security-review specialist prompt and V2 permission profile (`edit: deny`, strictly read-only inspection) validated in isolated benchmarks (`agents/security-reviewer.md`).
- A domain skill profile packaging a deterministic offline validator script (such as SVG topology auditing or headless mesh verification) attached per repository at `0` global standing token cost (`skills/profiles/<domain>/`).
- Provider- and model-agnostic V2 default configuration (`configs/base.jsonc`), commented user-editable routing examples (`configs/examples/`), and immutable release/drift verification (`bin/toolkit doctor`).
- Isolated control-vs-treatment Harbor benchmark tasks, non-nudged trigger evaluations, and the permanent CI-enforced rejection ledger (`manifests/skill-decisions.json`, `docs/SKILL_EVAL_LEDGER.md`).

### Belongs in an External Orchestrator (Orchestration Layer)
- Persistent worker identities, long-lived personas, account handles, and cross-session identity records.
- Social relationships, team rosters, reporting hierarchies, delegation graphs, and review-pairing rules among persistent actors.
- Project-, tenant-, or platform-specific rules (such as workspace SLA policies, platform API limits, deployment freezes, or compliance workflows).
- Task assignments, queues, concurrency scheduling, and per-run routing decisions (such as selecting a model, provider, or worker host based on live quota, task priority, or tenant tier).
- Spend, token, credit, or wall-clock budgets, quota tracking, and rate limits across runs or teams.
- Approval workflows, sign-off records, policy exception grants, and human-in-the-loop escalation state.
- Persistent history, cross-session memory, execution audit logs, and task lifecycle records.
- Outcome evaluation of live runs and product deliverables (grading finished work against product or business objectives, scoring routing/worker effectiveness, and deciding retries or reassignments — distinct from Toolkit's isolated capability benchmark evaluation).

### Belongs in the Harness / Runtime (Translation & Enforcement)
- Resolving an abstract request for a read-only security audit into the locally installed, verified `@security-reviewer` subagent — or explicitly reporting that no permitted security-audit implementation is available.
- Enforcing V2 tool/action permissions (`edit: deny`, shell command allowlists, MCP server scoping) regardless of prompt or skill text.
- Isolating domain MCP tools (such as 3D modeling tools) to only the explicitly permitted specialist so general execution pays `0` standing tokens.
- Failing closed with a clear diagnostic when a required validator script, skill file, or tool permission is missing, drifted, or denied.

### Belongs in a Target Repository's `AGENTS.md` (Repo-Local Policy)
- Repository-specific directory layout, architecture invariants, local verification commands, and domain checklists that govern only that single codebase.

### Anti-Patterns Rejected from `mv2sa/agent-toolkit`
- Encoding named persistent identities, social hierarchies, or multi-actor persona relationships in `agents/*.md` or `skills/`.
- Embedding per-run routing tables, spend/budget ledgers, approval state machines, or project/platform policies in Toolkit configs, agents, or skills.
- Authoring specialist prompts or skills that claim or imply permission to bypass harness permissions, owner approvals, or budget limits.
- Referencing private repositories, teams, accounts, projects, credentials, personal filesystem paths, or raw session transcripts anywhere in Toolkit docs, skills, configs, or tests.

## 4. Reusable Placement Test

Run every proposed specialist, skill, rule, config key, or benchmark artifact through these six checks in order before adding it to `mv2sa/agent-toolkit`:

1. **Reusable capability check:** Does it define a reusable specialist behavior, skill/validator, generic default, or evidence gate that works across unrelated repositories without knowing any persistent identity, social graph, or project/platform state?
   - *No* -> Place in the **External Orchestrator** (cross-project orchestration state/policy) or the **Target Repository's `AGENTS.md`** (single-repo convention).
2. **Independent benchmarkability check:** Can its pass-rate lift, cost per pass, latency, and false-positive restraint be tested in an isolated, public-safe, control-vs-treatment benchmark without a live orchestrator, production platform, or persistent run history?
   - *No* -> Keep evaluation and tuning in the **External Orchestrator**; do not add unbenchmarkable rules to Toolkit.
3. **Orchestration state & governance check:** Does it create, persist, or decide persistent identities, social relationships, project/platform rules, assignments, per-run routing, budgets, approvals, persistent history, or live orchestration/product outcome evaluation (as opposed to isolated capability benchmark evaluation and scorers owned by Toolkit's evidence gates)?
   - *Yes* -> **External Orchestrator**, never Toolkit. *(Isolated, public-safe control-vs-treatment benchmark tasks, verifiers, and scorers belong in Toolkit's `benchmarks/` evidence gates.)*
4. **Translation & authority check:** Does it translate abstract capabilities and required tools into concrete implementations, enforce runtime permissions, or surface missing capabilities?
   - *Yes* -> **Harness / Runtime**. Confirm that no Toolkit artifact treats capability as granting authority and that absence stays explicit.
5. **Toolkit scope & token-budget check:** If checks 1–4 place the change in **Toolkit**, pick the narrowest tier:
   - Per-repo `skills/profiles/<domain>/` (`0` global standing tokens) by default;
   - Global `skills/core/` (capped at `<= 5`) or `agents/` only with strong cross-repo justification and matched ablation proof;
   - User-local overlay (`configs/examples/` + `~/.config/agent-toolkit/machine.local.jsonc`) for optional model routing or local MCPs.
6. **Public-first sanitization check:** Is every file, fixture, example, and test completely free of private repositories, teams, accounts, projects, credentials, personal paths, and raw session transcripts?
   - *No* -> Sanitize completely first, or keep the artifact outside `mv2sa/agent-toolkit`.

## 5. Sanitized Feedback into the Existing Proposal & Benchmark Process

External orchestrators surface recurring execution failure modes through outcome evaluation across real runs. Those lessons may improve `mv2sa/agent-toolkit` **only through sanitized feedback** routed into the existing proposal and benchmark governance in [`CONTRIBUTING.md`](../CONTRIBUTING.md):

1. **Isolate a recurring capability defect (in the orchestrator):** Distinguish repeatable, cross-project capability gaps (e.g., models consistently missing a deterministic verification class or failing a specialist contract) from orchestration failures (assignment mismatch, per-run routing choice, budget cap, approval wait, or single-project policy).
2. **Pass the Reusable Placement Test (§4):** Verify the candidate belongs in Toolkit's capability layer rather than the orchestrator, harness, or a single repository's `AGENTS.md`.
3. **Sanitize and abstract at the boundary:** Strip all persistent identities, social relationships, private repository/team/account/project names, platform-specific rules, credentials, and raw transcripts. Distill the signal into:
   - a generic problem statement and concrete contract/verification gap,
   - synthetic, self-contained, public-safe fixtures and objective verifiers, and
   - clear, synonym-tolerant success criteria.
4. **Pre-check the permanent rejection ledger:** Inspect [`manifests/skill-decisions.json`](../manifests/skill-decisions.json) and [`docs/SKILL_EVAL_LEDGER.md`](SKILL_EVAL_LEDGER.md) so rejected skills or agents are not re-proposed without concrete new counter-evidence.
5. **Use the existing GitHub Issue proposal flow:** After explicit user/maintainer approval, submit a standard `[Skill Proposal]` (`.github/ISSUE_TEMPLATE/new-skill-proposal.yml`) or `[Agent Proposal]` (`.github/ISSUE_TEMPLATE/new-agent-proposal.yml`) issue with objective success criteria and concrete benchmark targets on models chosen for the task and cost.
6. **Clear the existing empirical evidence gates:** Prove control-beating outcomes in isolated matched benchmarks (`k>=2`, [strict validation](../CONTRIBUTING.md#strict-validation-on-any-runner)) plus non-nudged activation and `0` routine-edit false-positive restraint. Ship only on verified lift; otherwise reject after at most 1 polish round and record the result permanently in `manifests/skill-decisions.json` and `docs/SKILL_EVAL_LEDGER.md`.
7. **Consume via harness translation:** Once shipped in a Toolkit release, orchestrators and alternative runtimes adopt or substitute the capability through abstract capability translation — keeping Toolkit decoupled from every orchestrator.
