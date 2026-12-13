# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-core-skills | 3/3 (100.0%) [44-100%] | 0 | $0.106 | $0.035 | 9.3 | 0.00 | 94.8% (94.3%) | 0 | 39s |
| path-a-delegated | 0/3 (0.0%) [0-56%] | 0 | $0.067 | — | 8.7 | 0.00 | 95.7% (95.2%) | 0 | 28s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k6-research-handoff-coldstart | path-a-core-skills | pass | 9 | 0 | — | research-handoff:1 | $0.032 | 94.7% | 35s |
| k6-research-handoff-coldstart | path-a-core-skills | pass | 10 | 0 | — | research-handoff:1 | $0.041 | 93.7% | 44s |
| k6-research-handoff-coldstart | path-a-core-skills | pass | 9 | 0 | — | research-handoff:1 | $0.033 | 96.0% | 38s |
| k6-research-handoff-coldstart | path-a-delegated | fail | 8 | 0 | — | — | $0.023 | 95.0% | 29s |
| k6-research-handoff-coldstart | path-a-delegated | fail | 8 | 0 | — | — | $0.021 | 95.6% | 25s |
| k6-research-handoff-coldstart | path-a-delegated | fail | 10 | 0 | — | — | $0.024 | 96.2% | 30s |
