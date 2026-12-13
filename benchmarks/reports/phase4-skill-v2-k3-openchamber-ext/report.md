# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-delegated | 0/3 (0.0%) [0-56%] | 0 | $0.092 | — | 8.7 | 0.00 | 94.4% (93.8%) | 0 | 36s |
| path-a-extensions-profile | 3/3 (100.0%) [44-100%] | 0 | $0.154 | $0.051 | 13.3 | 0.00 | 92.6% (94.1%) | 0 | 48s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k3-openchamber-extension-check | path-a-delegated | fail | 8 | 0 | — | — | $0.030 | 93.7% | 36s |
| k3-openchamber-extension-check | path-a-delegated | fail | 10 | 0 | — | — | $0.039 | 94.2% | 45s |
| k3-openchamber-extension-check | path-a-delegated | fail | 8 | 0 | — | — | $0.023 | 95.2% | 28s |
| k3-openchamber-extension-check | path-a-extensions-profile | pass | 15 | 0 | — | openchamber-extension:1 | $0.053 | 95.9% | 57s |
| k3-openchamber-extension-check | path-a-extensions-profile | pass | 9 | 0 | — | openchamber-extension:1 | $0.030 | 95.2% | 34s |
| k3-openchamber-extension-check | path-a-extensions-profile | pass | 16 | 0 | — | openchamber-extension:1 | $0.071 | 88.1% | 54s |
