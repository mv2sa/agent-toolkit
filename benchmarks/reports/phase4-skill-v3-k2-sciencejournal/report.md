# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-delegated | 3/3 (100.0%) [44-100%] | 0 | $0.072 | $0.024 | 6.7 | 0.00 | 93.8% (93.0%) | 0 | 28s |
| path-a-science-profile | 3/3 (100.0%) [44-100%] | 0 | $0.127 | $0.042 | 6.7 | 0.00 | 84.1% (86.2%) | 0 | 31s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k2-sciencejournal-safety | path-a-delegated | pass | 7 | 0 | — | — | $0.025 | 93.7% | 28s |
| k2-sciencejournal-safety | path-a-delegated | pass | 6 | 0 | — | — | $0.021 | 94.0% | 26s |
| k2-sciencejournal-safety | path-a-delegated | pass | 7 | 0 | — | — | $0.026 | 93.8% | 30s |
| k2-sciencejournal-safety | path-a-science-profile | pass | 7 | 0 | — | sciencejournal-audit:1 | $0.059 | 71.6% | 33s |
| k2-sciencejournal-safety | path-a-science-profile | pass | 7 | 0 | — | sciencejournal-audit:1 | $0.034 | 90.5% | 30s |
| k2-sciencejournal-safety | path-a-science-profile | pass | 6 | 0 | — | sciencejournal-audit:1 | $0.034 | 90.5% | 31s |
