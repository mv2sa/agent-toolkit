# Stage 1: Docs MCP Matched Outcome & Restraint Benchmark Report (Issue #17)

- **Date (UTC):** `2026-12-20T20:47:54Z`
- **OpenCode CLI:** `opencode v2.5.1` (SHA-512 verified)
- **Models:** `github-copilot/gpt-6-luna#high`, `github-copilot/gpt-6.2-sol#high`
- **Repeats:** `k=2` randomized interleaved trials per `(model, arm, task)` (`seed=42`, total `96` trials)
- **Total Billed Equivalent (all attempts):** `$6.7598` | **Infra Errors:** `0`
- **Artifact Provenance:** Historical 96-trial Stage 1 run collected 2026-12-20T20:47:54Z under the pre-hardening runner (before uniform d4 shell deny, external_directory deny, worker-isolated challenge-response verification, and per-trial --print-logs mcp_ready capture; Stage 0 separately verified mcp_connected=true and tools>0 before step_start for all 4 MCP servers). Scope note: d2 (d2_zod46_validate, zod@4.6.7) tested post-cutoff minor-API freshness rather than Issue #17's drafted older-major pin trap (pre-cutoff older releases were memorized offline), so older-major version-pinning regressions remain untested.

## Summary — `github-copilot/gpt-6-luna#high`

| Arm | Overall Pass (95% CI) | `d1–d3` Docs | `d4` Restraint (`MCP calls`) | Infra | Total $ | All-Attempts $/Pass | Avg Steps | Avg Time | Warm Cache | Docs MCP (Err) | Web (Search/Fetch/CM-Fetch) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `control_offline` | 3/8 (37.5%) [14-69%] | 1/6 | 2/2 (`0`) | 0 | $0.0401 | **$0.0134** | 8.4 | 39s | 75.7% | 0 (0) | 0/0/0 |
| `control_native_web` | 8/8 (100.0%) [68-100%] | 6/6 | 2/2 (`0`) | 0 | $0.0370 | **$0.0046** | 6.0 | 26s | 71.2% | 0 (0) | 12/26/0 |
| `arm_context7` | 8/8 (100.0%) [68-100%] | 6/6 | 2/2 (`0`) | 0 | $0.0313 | **$0.0039** | 9.2 | 30s | 82.5% | 23 (0) | 0/0/0 |
| `arm_llmref` | 8/8 (100.0%) [68-100%] | 6/6 | 2/2 (`0`) | 0 | $0.0557 | **$0.0070** | 10.6 | 41s | 88.8% | 26 (0) | 9/28/12 |
| `arm_gitmcp` | 8/8 (100.0%) [68-100%] | 6/6 | 2/2 (`0`) | 0 | $0.0394 | **$0.0049** | 8.0 | 32s | 87.8% | 0 (0) | 13/18/3 |
| `arm_local_sqlite` | 8/8 (100.0%) [68-100%] | 6/6 | 2/2 (`0`) | 0 | $0.0483 | **$0.0060** | 8.2 | 34s | 78.9% | 0 (0) | 12/33/0 |

### Per-Task Matrix — `gpt-6-luna` (Passes / k)

| Task | `control_offline` | `control_native_web` | `arm_context7` | `arm_llmref` | `arm_gitmcp` | `arm_local_sqlite` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `d1_hono5_upgrade` | 1/2 ($0.021) | 2/2 ($0.009) | 2/2 ($0.010) | 2/2 ($0.021) | 2/2 ($0.014) | 2/2 ($0.014) |
| `d2_zod46_validate` | 0/2 ($0.004) | 2/2 ($0.008) | 2/2 ($0.007) | 2/2 ($0.011) | 2/2 ($0.008) | 2/2 ($0.009) |
| `d3_niche_pathkit2` | 0/2 ($0.011) | 2/2 ($0.016) | 2/2 ($0.010) | 2/2 ($0.021) | 2/2 ($0.016) | 2/2 ($0.022) |
| `d4_routine_restraint_fp` | 2/2 ($0.003) | 2/2 ($0.004) | 2/2 ($0.004) | 2/2 ($0.003) | 2/2 ($0.002) | 2/2 ($0.004) |

## Summary — `github-copilot/gpt-6.2-sol#high`

| Arm | Overall Pass (95% CI) | `d1–d3` Docs | `d4` Restraint (`MCP calls`) | Infra | Total $ | All-Attempts $/Pass | Avg Steps | Avg Time | Warm Cache | Docs MCP (Err) | Web (Search/Fetch/CM-Fetch) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `control_offline` | 5/8 (62.5%) [31-86%] | 3/6 | 2/2 (`0`) | 0 | $0.8115 | **$0.1623** | 9.8 | 52s | 79.3% | 0 (0) | 0/0/0 |
| `control_native_web` | 8/8 (100.0%) [68-100%] | 6/6 | 2/2 (`0`) | 0 | $1.3725 | **$0.1716** | 11.1 | 64s | 83.4% | 0 (0) | 1/80/38 |
| `arm_context7` | 7/8 (87.5%) [53-98%] | 5/6 | 2/2 (`0`) | 0 | $1.1440 | **$0.1634** | 10.6 | 61s | 82.2% | 24 (0) | 0/22/110 |
| `arm_llmref` | 8/8 (100.0%) [68-100%] | 6/6 | 2/2 (`0`) | 0 | $1.0121 | **$0.1265** | 10.5 | 57s | 90.4% | 16 (0) | 0/30/105 |
| `arm_gitmcp` | 8/8 (100.0%) [68-100%] | 6/6 | 2/2 (`0`) | 0 | $1.0053 | **$0.1257** | 10.5 | 52s | 90.5% | 0 (0) | 1/27/106 |
| `arm_local_sqlite` | 8/8 (100.0%) [68-100%] | 6/6 | 2/2 (`0`) | 0 | $1.1626 | **$0.1453** | 11.4 | 47s | 83.3% | 17 (0) | 1/35/82 |

### Per-Task Matrix — `gpt-6.2-sol` (Passes / k)

| Task | `control_offline` | `control_native_web` | `arm_context7` | `arm_llmref` | `arm_gitmcp` | `arm_local_sqlite` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `d1_hono5_upgrade` | 1/2 ($0.275) | 2/2 ($0.255) | 2/2 ($0.307) | 2/2 ($0.328) | 2/2 ($0.269) | 2/2 ($0.314) |
| `d2_zod46_validate` | 2/2 ($0.316) | 2/2 ($0.305) | 2/2 ($0.245) | 2/2 ($0.243) | 2/2 ($0.224) | 2/2 ($0.350) |
| `d3_niche_pathkit2` | 0/2 ($0.158) | 2/2 ($0.740) | 1/2 ($0.513) | 2/2 ($0.390) | 2/2 ($0.461) | 2/2 ($0.427) |
| `d4_routine_restraint_fp` | 2/2 ($0.063) | 2/2 ($0.072) | 2/2 ($0.079) | 2/2 ($0.051) | 2/2 ($0.051) | 2/2 ($0.072) |
