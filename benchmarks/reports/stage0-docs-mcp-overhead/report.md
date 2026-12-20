# Stage 0: Docs MCP Standing Token Overhead & Protocol Inspection

- **Date (UTC):** `2026-12-20T18:16:47Z`
- **Model:** `github-copilot/gpt-6.2-sol#high`
- **OpenCode CLI:** `opencode v2.5.1`
- **Method:** Fully isolated `/tmp/opencode` sandboxes (inherited `OPENCHAMBER_*` / `OPENCODE_*` env stripped, `global/AGENTS.md` + V2 `opencode.json`), cold Step-1 `build` input tokens (`input + cache.read + cache.write`) on a 1-step no-op prompt (`Reply with OK only.`). Every arm includes a 0-instruction 2.5s settle stub (`noop`) so OpenCode's async `provider.updated` refresh settles identically before Step 1, isolating true marginal standing token cost with zero startup-race confounding. Server connectivity is verified fail-closed from `message="mcp connected"` runtime logs.

## Cold Step-1 Marginal Standing Input Token Overhead on `build`

| Mode | Connected (Tools) | Step-1 Input Tokens | Marginal Delta vs Baseline | MCP `instructions` (chars / words) | Blanket `MUST` Mandate? |
| --- | --- | ---: | ---: | ---: | --- |
| `baseline_codemode_settled` | baseline (0 docs MCPs) | 6504 | **+0** | — | — |
| `context7_codemode` | yes (context7:2) | 6934 | **+430** | 1761 / 302 | YES |
| `context7_legacy` | yes (context7:2) | 8005 | **+1501** | 1761 / 302 | YES |
| `llmref_codemode` | yes (llmref:5) | 6928 | **+424** | 1859 / 271 | no |
| `gitmcp_codemode` | yes (gitmcp:5) | 6509 | **+5** | 0 / 0 | no |
| `deepwiki_codemode` | yes (deepwiki:3) | 7400 | **+896** | 3752 / 533 | no |
| `neuledge_context_codemode` | yes (neuledge:3) | 6508 | **+4** | 0 / 0 | no |
| `context_hub_codemode` | yes (chub:5) | 6502 | **-2** | 0 / 0 | no |
