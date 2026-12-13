# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-delegated | 3/3 (100.0%) [44-100%] | 0 | $0.054 | $0.018 | 8.0 | 0.00 | 96.7% (96.4%) | 0 | 24s |
| path-a-extensions-profile | 3/3 (100.0%) [44-100%] | 0 | $0.097 | $0.033 | 10.3 | 0.00 | 91.5% (93.7%) | 0 | 30s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k3-openchamber-extension-check | path-a-delegated | pass | 8 | 0 | — | — | $0.018 | 97.0% | 24s |
| k3-openchamber-extension-check | path-a-delegated | pass | 8 | 0 | — | — | $0.018 | 96.6% | 25s |
| k3-openchamber-extension-check | path-a-delegated | pass | 8 | 0 | — | — | $0.018 | 96.5% | 24s |
| k3-openchamber-extension-check | path-a-extensions-profile | pass | 11 | 0 | — | openchamber-extension:1 | $0.049 | 82.0% | 31s |
| k3-openchamber-extension-check | path-a-extensions-profile | pass | 9 | 0 | — | openchamber-extension:1 | $0.024 | 95.9% | 29s |
| k3-openchamber-extension-check | path-a-extensions-profile | pass | 11 | 0 | — | openchamber-extension:1 | $0.025 | 97.3% | 31s |
