# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-delegated | 3/3 (100.0%) [44-100%] | 0 | $0.485 | $0.162 | 21.7 | 0.67 | 90.6% (91.4%) | 0 | 122s |
| path-a-diagnosing-bugs | 3/3 (100.0%) [44-100%] | 0 | $0.431 | $0.143 | 20.7 | 0.67 | 91.1% (91.5%) | 0 | 109s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k1-diagnosing-bugs-race | path-a-delegated | pass | 28 | 1 | reviewer:1 | — | $0.193 | 92.2% | 145s |
| k1-diagnosing-bugs-race | path-a-delegated | pass | 10 | 0 | — | — | $0.081 | 92.5% | 76s |
| k1-diagnosing-bugs-race | path-a-delegated | pass | 27 | 1 | reviewer:1 | — | $0.211 | 88.3% | 146s |
| k1-diagnosing-bugs-race | path-a-diagnosing-bugs | pass | 23 | 1 | reviewer:1 | diagnosing-bugs:1 | $0.148 | 92.2% | 113s |
| k1-diagnosing-bugs-race | path-a-diagnosing-bugs | pass | 24 | 1 | reviewer:1 | diagnosing-bugs:1 | $0.149 | 92.5% | 112s |
| k1-diagnosing-bugs-race | path-a-diagnosing-bugs | pass | 15 | 0 | — | diagnosing-bugs:1 | $0.134 | 87.4% | 102s |
