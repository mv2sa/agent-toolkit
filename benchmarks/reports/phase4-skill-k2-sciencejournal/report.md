# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-delegated | 3/3 (100.0%) [44-100%] | 0 | $0.045 | $0.015 | 4.0 | 0.00 | 93.1% (91.4%) | 0 | 20s |
| path-a-science-profile | 3/3 (100.0%) [44-100%] | 0 | $0.136 | $0.045 | 8.0 | 0.00 | 88.0% (89.5%) | 0 | 37s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k2-sciencejournal-safety | path-a-delegated | pass | 4 | 0 | — | — | $0.015 | 93.3% | 18s |
| k2-sciencejournal-safety | path-a-delegated | pass | 4 | 0 | — | — | $0.016 | 92.6% | 20s |
| k2-sciencejournal-safety | path-a-delegated | pass | 4 | 0 | — | — | $0.015 | 93.4% | 21s |
| k2-sciencejournal-safety | path-a-science-profile | pass | 10 | 0 | — | sciencejournal-audit:1 | $0.041 | 94.2% | 40s |
| k2-sciencejournal-safety | path-a-science-profile | pass | 7 | 0 | — | sciencejournal-audit:1 | $0.062 | 73.0% | 37s |
| k2-sciencejournal-safety | path-a-science-profile | pass | 7 | 0 | — | sciencejournal-audit:1 | $0.033 | 94.3% | 35s |
