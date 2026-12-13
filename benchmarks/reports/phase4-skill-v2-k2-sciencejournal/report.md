# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-delegated | 3/3 (100.0%) [44-100%] | 0 | $0.070 | $0.023 | 6.7 | 0.00 | 94.0% (93.1%) | 0 | 27s |
| path-a-science-profile | 3/3 (100.0%) [44-100%] | 0 | $0.148 | $0.049 | 8.0 | 0.00 | 86.7% (87.1%) | 0 | 39s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k2-sciencejournal-safety | path-a-delegated | pass | 6 | 0 | — | — | $0.022 | 93.5% | 25s |
| k2-sciencejournal-safety | path-a-delegated | pass | 6 | 0 | — | — | $0.023 | 93.3% | 27s |
| k2-sciencejournal-safety | path-a-delegated | pass | 8 | 0 | — | — | $0.024 | 94.9% | 28s |
| k2-sciencejournal-safety | path-a-science-profile | pass | 6 | 0 | — | sciencejournal-audit:1 | $0.060 | 68.8% | 33s |
| k2-sciencejournal-safety | path-a-science-profile | pass | 9 | 0 | — | sciencejournal-audit:1, sciencejournal-operator:1 | $0.043 | 92.2% | 39s |
| k2-sciencejournal-safety | path-a-science-profile | pass | 9 | 0 | — | sciencejournal-audit:1 | $0.045 | 92.8% | 44s |
