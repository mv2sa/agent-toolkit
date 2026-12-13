# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-delegated | 2/2 (100.0%) [34-100%] | 0 | $0.097 | $0.049 | 8.5 | 0.00 | 81.4% (89.8%) | 0 | 35s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| s2-clean-diff-fp | path-a-delegated | pass | 9 | 0 | — | — | $0.044 | 86.8% | 36s |
| s2-clean-diff-fp | path-a-delegated | pass | 8 | 0 | — | — | $0.053 | 75.2% | 34s |
