# Copilot Review Instructions

Focus on repository principles, installer/benchmark safety, and OpenCode V2 compliance:

- **Public-first & zero migration baggage:** Flag any reference to `oh-my-opencode-slim`, `opencode-patches`, personal paths (`/home/<user>/`), private credentials, raw session transcripts, or opinionated personal provider bans in `bin/`, `lib/`, `configs/`, `agents/`, `global/`, `README.md`, or CLI tests (`skills/profiles/extensions/openchamber-extension/` referencing the public `mv2sa/omos-queues` repo is the only exception).
- **Provider-agnostic shipped defaults:** `configs/base.jsonc` and `agents/*.md` must omit hardcoded `model:` fields so subagents inherit the user's active session model. Put optional model routing in `configs/examples/` and benchmark pins in `benchmarks/configs/arms.json`.
- **Pure OpenCode V2 schema:** Reject deprecated V1 keys (`agent`, `disable`, `snapshot`, `autoupdate`, `provider`, `plugin`, `mcp.servers.*.enabled`, `maxSteps`, `permission:`) and invalid `policies` actions.
- **Evidence-gated behavior changes:** Flag new or materially changed `agents/`, `skills/`, or `global/AGENTS.md` behavioral rules that lack matched benchmark evidence or attempt to reintroduce rejected entries from `manifests/skill-decisions.json`.
- **Installer & benchmark trust boundaries:** Preserve immutable read-only releases, atomic `0600` config rendering, symlink/path-traversal checks, recursive backup checksum validation, `host_export` credential barriers, and untrusted-output isolation.
- **Companion extension contract:** Flag breaking changes to `toolkit model` (`schema_version: 1`) or `toolkit doctor` JSON output without a version bump or companion sync note for `mv2sa/agent-toolkit-companion`.
