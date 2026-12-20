# Stage 0: Docs MCP Standing Token Overhead & Protocol Inspection

- **Date (UTC):** `2026-12-20T19:21:24Z`
- **Model:** `github-copilot/gpt-6.2-sol#high`
- **OpenCode CLI:** `opencode v2.5.1` (SHA-512 verified)
- **Observed Baseline Startup Variance (start vs. end repeat):** `0` tokens (`<= 32` gate)
- **Method:** Isolated temp sandboxes with explicit allowlisted env, OpenCode V2 `tool.use` `* -> deny` policy (no `--auto`, explicit `tool_calls_executed == 0` gate), fail-closed `mcp connected` + `provider.updated` timestamp verification strictly preceding `step_start`, tool-count parity checks against protocol inspection, and Linux `bwrap` isolation (`--unshare-user --unshare-pid --unshare-net`, dedicated `node` binary mount only) for `--ignore-scripts`-installed pinned local npm arms. The `MUST` / `always call` column reports a mechanical keyword match on `instructions`; confirm actual call-mandate wording separately from the instruction text.

## Cold Step-1 Marginal Standing Input Token Overhead on `build`

| Mode | Connected (Tools) | Step-1 Input Tokens | Marginal Delta vs Baseline | MCP `instructions` (chars / words) | `MUST` / `always call` Keyword? |
| --- | --- | ---: | ---: | ---: | --- |
| `baseline_codemode_settled` | baseline (0 docs MCPs) | 6556 | **+0** | — | — |
| `context7_codemode` | yes (2) | 6993 | **+437** | 1761 / 302 | yes |
| `context7_legacy` | yes (2) | 8056 | **+1500** | 1761 / 302 | yes |
| `llmref_codemode` | yes (5) | 6974 | **+418** | 1859 / 271 | no |
| `gitmcp_codemode` | yes (5) | 6555 | **-1** | 0 / 0 | no |
| `deepwiki_codemode` | yes (3) | 7447 | **+891** | 3752 / 533 | no |
| `neuledge_context_codemode` | yes (3) | 6562 | **+6** | 0 / 0 | no |
| `context_hub_codemode` | yes (5) | 6557 | **+1** | 0 / 0 | no |
| `baseline_codemode_settled_repeat` | baseline (0 docs MCPs) | 6556 | **+0** | — | — |
