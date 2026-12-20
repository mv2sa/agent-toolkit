# Stage 0: Docs MCP Standing Token Overhead & Protocol Inspection

- **Date (UTC):** `2026-12-20T19:03:34Z`
- **Model:** `github-copilot/gpt-6.2-sol#high`
- **OpenCode CLI:** `opencode v2.5.1` (SHA-512 verified)
- **Observed Baseline Startup Variance (start vs. end repeat):** `4` tokens (`<= 32` gate)
- **Method:** Isolated temp sandboxes with explicit allowlisted env, OpenCode V2 `tool.use` `* -> deny` policy (no `--auto`), fail-closed `message="mcp connected"` verification, and Linux `bwrap` namespace isolation for pinned local npm MCP arms. A 0-instruction 2.5s settle stub (`noop`) mitigates OpenCode's async `provider.updated` startup shift; every arm verifies `provider.updated` events in runtime logs and repeated start/end baselines bound residual variance.

## Cold Step-1 Marginal Standing Input Token Overhead on `build`

| Mode | Connected (Tools) | Step-1 Input Tokens | Marginal Delta vs Baseline | MCP `instructions` (chars / words) | Blanket `MUST` Mandate? |
| --- | --- | ---: | ---: | ---: | --- |
| `baseline_codemode_settled` | baseline (0 docs MCPs) | 6552 | **+0** | — | — |
| `context7_codemode` | yes (2) | 6985 | **+433** | 1761 / 302 | YES |
| `context7_legacy` | yes (2) | 8052 | **+1500** | 1761 / 302 | YES |
| `llmref_codemode` | yes (5) | 6974 | **+422** | 1859 / 271 | no |
| `gitmcp_codemode` | yes (5) | 6551 | **-1** | 0 / 0 | no |
| `deepwiki_codemode` | yes (3) | 7447 | **+895** | 3752 / 533 | no |
| `neuledge_context_codemode` | yes (3) | 6558 | **+6** | 0 / 0 | no |
| `context_hub_codemode` | yes (5) | 6558 | **+6** | 0 / 0 | no |
| `baseline_codemode_settled_repeat` | baseline (0 docs MCPs) | 6556 | **+4** | — | — |
