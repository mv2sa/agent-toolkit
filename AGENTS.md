# Repository Principles (`mv2sa/agent-toolkit`)

These rules govern changes to **this repository itself** (distinct from `global/AGENTS.md`, which is installed on user machines).

## 1. Public-First & Zero Personal / Third-Party Migration Baggage
- This is a clean, standalone public OpenCode V2 toolkit. Keep code, configs, tests and documentation free of third-party migration history, personal filesystem paths, private credentials, raw session transcripts and personal provider bans.
- Keep doctor and installer checks **generic** (e.g., sibling `opencode.jsonc` shadowing, legacy `config.json`, invalid V2 policies, symlink/checksum drift, skill isolation). Never hardcode third-party plugin migrations or personal workstation history.
- *(Exception: `skills/profiles/extensions/openchamber-extension/` legitimately references the public repository `mv2sa/omos-queues` by name.)*

## 2. Provider- & Model-Agnostic Shipped Defaults
- `configs/base.jsonc` and `agents/*.md` MUST omit hardcoded `model:` fields so every specialist subagent automatically inherits the user's active OpenCode session model out of the box (verified by CI).
- Recommended cross-family model routing belongs in `configs/examples/` (commented, user-editable) and each user's local `~/.config/agent-toolkit/machine.local.jsonc` overlay (`agents.<id>.model`).
- Benchmark-pinned specialist models belong exclusively in `benchmarks/configs/arms.json` (`default_agent_models` / `agent_model_overrides`) for reproducibility.

## 3. Pure Native OpenCode V2 Schema Only
- Validate every config, agent frontmatter, permission, and policy field against the official OpenCode V2 docs (`https://opencode.ai/docs/config`, `/agents`, `/policies`).
- Never introduce deprecated V1 keys (`agent`, `disable`, `snapshot`, `autoupdate`, `provider`, `plugin`, `mcp.servers.*.enabled`, `maxSteps`, `permission:`).

## 4. Evidence-Gated Changes
Classify the actual change using [the validation rules](CONTRIBUTING.md#required-acceptance--benchmark-gates). Mixed changes must meet every applicable requirement. Independent review is mandatory for all three classes.
- **Capability changes:** New skills, agents, routing or changes to task performance require comparative benchmarks. Global capabilities in `global/AGENTS.md`, `skills/core/` or default `agents/*.md` require strict, matched no-hint comparisons, plus non-nudged trigger and restraint checks where applicable. Choose the models by task fit and cost; no fixed model or number of models is required (see [Choose the models](CONTRIBUTING.md#choose-the-models)).
- **Instruction following:** For a prescribed decision within an existing capability, evaluate focused positive, negative and restraint scenarios. Distinguish observed behavior from synthetic scorer checks.
- **Operational policy and accounting:** Verify deterministic rules with offline boundary and failure cases. Changes to how a model interprets those rules also require instruction-following evidence.
- **Opt-in tier:** Only repo-attached `skills/profiles/` skills with zero global standing tokens qualify for deterministic offline lint, non-nudged trigger evaluation (0 routine-edit false positives) and a bounded matched smoke test with explicit limitations. Promotion to global use requires the global tier. For non-behavioral changes explain unchanged behavior, trigger precision and standing tokens in the PR.
- **Before any live run**, check writability and free MiB on persistent scratch storage. **Before any multi-model or full matrix run or expensive model use**, pass a cheap single-model canary (normally 4 Luna slots across 2 cases) through validation, leak detection and scoring with zero rejections, false negatives on valid outputs or leaks. Stop on failure. See [benchmark gates](CONTRIBUTING.md#keeping-benchmark-tests-simple-and-valid).
- Never re-introduce any rejected skill or agent recorded in `manifests/skill-decisions.json` (CI-blocked) without new control-beating benchmark data.

## 5. Pull Request Hygiene & Verification
- Every PR must fill out `.github/PULL_REQUEST_TEMPLATE.md`, pass the full offline test suite (`uv run --project benchmarks pytest tests -q`), and include exact verification commands + exit outcomes.
- Generate `## Provenance` verbatim with `bin/toolkit provenance collect --format markdown` (saving the existing PR body and passing `--prior-body <file>` on follow-up fix rounds to preserve revision history; adding `--dev` / `--review-pass` when authoring outside OpenCode, or `--manual-only` when no AI models were used) rather than hand-rewriting it into prose; keep round-by-round review narratives in a separate section.
- Run a bounded local independent review (`@security-reviewer` for `bin/`, `lib/`, installer/config/benchmark trust boundaries; `@reviewer` for multi-file refactors).
- Before merging, obtain independent hosted PR review on the exact final revision: **prefer a completed native GitHub Copilot PR review (`copilot-pull-request-reviewer`) when available**, and accept a qualified independent fallback reviewer (independent of the author, with the required review scope and expertise) when native review is unavailable or failed. Require evidence that the review covers that exact revision, that all actionable findings and open review threads are resolved, and that required CI passes; keep every scoped security, specialist, maintainer, and owner gate in force, and never treat fallback review as a bypass for required checks. A review request, author self-review, or green status alone is insufficient. Record the reviewer, reviewed revision (full commit SHA), and reason for using a fallback in the PR body's `## Hosted Review` section.

## 6. Companion Extension Contract Sync (`mv2sa/agent-toolkit-companion`)
- The OpenChamber companion UI lives in [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion) and consumes the versioned `bin/toolkit` JSON CLI contracts (`toolkit model list|set|clear` at `schema_version: 1` and `toolkit doctor --skip-cli`).
- Whenever a PR changes `bin/toolkit` subcommands or JSON output shapes, `machine.local.jsonc` model-routing fields, or `state.json` metadata, bump `MODEL_SCHEMA_VERSION` if breaking and check/update [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion) in lockstep (tracked in `.github/PULL_REQUEST_TEMPLATE.md`).

## 7. Capability vs. Orchestration Boundary
- `mv2sa/agent-toolkit` is strictly a **capability layer**: it owns reusable, independently benchmarkable specialist behavior (`agents/*.md`), skills (`skills/`), generic provider- and model-agnostic defaults (`configs/`), and empirical evidence gates (`benchmarks/`, `manifests/skill-decisions.json`, `docs/SKILL_EVAL_LEDGER.md`).
- **External orchestrators** own persistent identities, social relationships, project/platform rules, assignments and per-run routing, budgets, approvals, history, and live/product outcome evaluation (distinct from Toolkit's isolated capability benchmark evaluation). Never add orchestrator state, private identities/relationships, or project/platform policies to this repository.
- **Harnesses/runtimes** translate abstract capabilities and required tools into verified, permitted implementations: capability never grants authority, absence must be explicit (fail closed), and alternative runtimes can implement the same abstract capability contracts without installing `agent-toolkit`.
- Apply the reusable placement test and sanitized feedback pipeline in [`docs/CAPABILITY_VS_ORCHESTRATION.md`](docs/CAPABILITY_VS_ORCHESTRATION.md) before proposing, authoring, or accepting changes into `mv2sa/agent-toolkit`.
