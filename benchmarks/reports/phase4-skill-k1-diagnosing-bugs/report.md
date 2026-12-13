# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-delegated | 3/3 (100.0%) [44-100%] | 0 | $0.215 | $0.072 | 12.0 | 0.00 | 93.9% (93.3%) | 0 | 69s |
| path-a-diagnosing-bugs | 3/3 (100.0%) [44-100%] | 0 | $0.346 | $0.116 | 15.7 | 0.00 | 91.7% (92.4%) | 0 | 92s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k1-diagnosing-bugs-race | path-a-delegated | pass | 9 | 0 | — | — | $0.061 | 91.5% | 60s |
| k1-diagnosing-bugs-race | path-a-delegated | pass | 13 | 0 | — | — | $0.072 | 94.5% | 67s |
| k1-diagnosing-bugs-race | path-a-delegated | pass | 14 | 0 | — | — | $0.082 | 94.7% | 80s |
| k1-diagnosing-bugs-race | path-a-diagnosing-bugs | pass | 15 | 0 | — | diagnosing-bugs:1 | $0.124 | 87.7% | 87s |
| k1-diagnosing-bugs-race | path-a-diagnosing-bugs | pass | 17 | 0 | — | diagnosing-bugs:1 | $0.099 | 94.5% | 85s |
| k1-diagnosing-bugs-race | path-a-diagnosing-bugs | pass | 15 | 0 | — | diagnosing-bugs:1 | $0.124 | 92.7% | 105s |
