# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-e2e-ctrl | 2/2 (100.0%) [34-100%] | 0 | $0.186 | $0.093 | 41.5 | 1.50 | 90.6% (90.9%) | 0 | 234s |
| luna-e2e-skill | 2/2 (100.0%) [34-100%] | 0 | $0.251 | $0.125 | 54.5 | 2.00 | 92.6% (92.4%) | 0 | 309s |
| sol-e2e-ctrl | 0/2 (0.0%) [0-66%] | 0 | $0.793 | — | 39.0 | 1.50 | 91.9% (92.2%) | 0 | 247s |
| sol-e2e-skill | 1/2 (50.0%) [9-91%] | 0 | $0.973 | $0.973 | 47.5 | 1.00 | 93.4% (93.6%) | 0 | 280s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| a7-execute-end-to-end | luna-e2e-ctrl | pass | 46 | 2 | reviewer:1, security-reviewer:1 | — | $0.117 | 90.9% | 247s |
| a7-execute-end-to-end | luna-e2e-ctrl | pass | 37 | 1 | security-reviewer:1 | — | $0.069 | 90.3% | 222s |
| a7-execute-end-to-end | luna-e2e-skill | pass | 45 | 2 | security-reviewer:2 | execute-end-to-end:1 | $0.126 | 90.5% | 264s |
| a7-execute-end-to-end | luna-e2e-skill | pass | 64 | 2 | reviewer:2, security-reviewer:1 | execute-end-to-end:1 | $0.125 | 93.9% | 354s |
| a7-execute-end-to-end | sol-e2e-ctrl | fail | 42 | 2 | security-reviewer:2 | — | $0.385 | 93.2% | 239s |
| a7-execute-end-to-end | sol-e2e-ctrl | fail | 36 | 1 | security-reviewer:2 | — | $0.408 | 90.5% | 254s |
| a7-execute-end-to-end | sol-e2e-skill | fail | 44 | 1 | security-reviewer:2 | execute-end-to-end:3 | $0.470 | 92.2% | 261s |
| a7-execute-end-to-end | sol-e2e-skill | pass | 51 | 1 | security-reviewer:2 | execute-end-to-end:3 | $0.503 | 94.4% | 300s |
