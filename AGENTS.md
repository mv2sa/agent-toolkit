# Repository Principles (`mv2sa/agent-toolkit`)

These rules govern changes to **this repository itself** (distinct from `global/AGENTS.md`, which is installed on user machines).

## 1. Public-First & Zero Personal / Third-Party Migration Baggage
- This is a clean, standalone public OpenCode V2 toolkit. Never add references to `oh-my-opencode-slim`, `opencode-patches`, personal filesystem paths (`/home/<user>/`), private credentials, raw session transcripts, or opinionated personal provider bans in runtime code (`bin/`, `lib/`), `configs/`, `agents/`, `global/`, `README.md`, or `tests/test_toolkit_cli.py`.
- Keep doctor and installer checks **generic** (e.g., sibling `opencode.jsonc` shadowing, legacy `config.json`, invalid V2 policies, symlink/checksum drift, skill isolation) — never hardcode third-party plugin migrations or personal workstation history.
- *(Exception: `skills/profiles/extensions/openchamber-extension/` legitimately references the public repository `mv2sa/omos-queues` by name.)*

## 2. Provider- & Model-Agnostic Shipped Defaults
- `configs/base.jsonc` and `agents/*.md` MUST omit hardcoded `model:` fields so every specialist subagent automatically inherits the user's active OpenCode session model out of the box (verified by CI).
- Recommended cross-family model routing belongs in `configs/examples/` (commented, user-editable) and each user's local `~/.config/agent-toolkit/machine.local.jsonc` overlay (`agents.<id>.model`).
- Benchmark-pinned specialist models belong exclusively in `benchmarks/configs/arms.json` (`default_agent_models` / `agent_model_overrides`) for reproducibility.

## 3. Pure Native OpenCode V2 Schema Only
- Validate every config, agent frontmatter, permission, and policy field against the official OpenCode V2 docs (`https://opencode.ai/docs/config`, `/agents`, `/policies`).
- Never introduce deprecated V1 keys (`agent`, `disable`, `snapshot`, `autoupdate`, `provider`, `plugin`, `mcp.servers.*.enabled`, `maxSteps`, `permission:`).

## 4. Evidence-Gated Changes (Always Benchmark Behavior Changes)
- Do not add or materially alter `agents/*.md`, `skills/`, or `global/AGENTS.md` behavioral rules without matched benchmark evidence (`gpt-6-luna#high` & `gpt-6.2-sol#high` no-hint outcome and/or non-nudged trigger eval) — or an explicit note in the PR explaining why behavior, trigger precision, and standing token overhead are unchanged.
- Never re-introduce any rejected skill or agent recorded in `manifests/skill-decisions.json` (CI-blocked) without new control-beating benchmark data.

## 5. Pull Request Hygiene & Verification
- Every PR must fill out `.github/PULL_REQUEST_TEMPLATE.md`, pass the full offline test suite (`uv run --project benchmarks pytest tests -q`), and include exact verification commands + exit outcomes.
- Generate `## Provenance` verbatim with `bin/toolkit provenance collect --format markdown` (saving the existing PR body and passing `--prior-body <file>` on follow-up fix rounds to preserve revision history; adding `--dev` / `--review-pass` when authoring outside OpenCode, or `--manual-only` when no AI models were used) rather than hand-rewriting it into prose; keep round-by-round review narratives in a separate section.
- Run a bounded local independent review (`@security-reviewer` for `bin/`, `lib/`, installer/config/benchmark trust boundaries; `@reviewer` for multi-file refactors), **wait for GitHub Copilot PR code review (`copilot-pull-request-reviewer`)**, and resolve all actionable findings and review threads before merging.

## 6. Companion Extension Contract Sync (`mv2sa/agent-toolkit-companion`)
- The OpenChamber companion UI lives in [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion) and consumes the versioned `bin/toolkit` JSON CLI contracts (`toolkit model list|set|clear` at `schema_version: 1` and `toolkit doctor --skip-cli`).
- Whenever a PR changes `bin/toolkit` subcommands or JSON output shapes, `machine.local.jsonc` model-routing fields, or `state.json` metadata, bump `MODEL_SCHEMA_VERSION` if breaking and check/update [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion) in lockstep (tracked in `.github/PULL_REQUEST_TEMPLATE.md`).

## 7. Capability vs. Orchestration Boundary
- `mv2sa/agent-toolkit` is strictly a **capability layer**: it owns reusable, independently benchmarkable specialist behavior (`agents/*.md`), skills (`skills/`), generic provider- and model-agnostic defaults (`configs/`), and empirical evidence gates (`benchmarks/`, `manifests/skill-decisions.json`, `docs/SKILL_EVAL_LEDGER.md`).
- **External orchestrators** own persistent identities, social relationships, project/platform rules, assignments and per-run routing, budgets, approvals, history, and live/product outcome evaluation (distinct from Toolkit's isolated capability benchmark evaluation). Never add orchestrator state, private identities/relationships, or project/platform policies to this repository.
- **Harnesses/runtimes** translate abstract capabilities and required tools into verified, permitted implementations: capability never grants authority, absence must be explicit (fail closed), and alternative runtimes can implement the same abstract capability contracts without installing `agent-toolkit`.
- Apply the reusable placement test and sanitized feedback pipeline in [`docs/CAPABILITY_VS_ORCHESTRATION.md`](docs/CAPABILITY_VS_ORCHESTRATION.md) before proposing, authoring, or accepting changes into `mv2sa/agent-toolkit`.
