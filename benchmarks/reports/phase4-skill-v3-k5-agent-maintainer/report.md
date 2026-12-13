# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-core-skills | 3/3 (100.0%) [44-100%] | 0 | $0.252 | $0.084 | 7.7 | 0.00 | 86.9% (87.9%) | 0 | 76s |
| path-a-delegated | 1/3 (33.3%) [6-79%] | 0 | $0.201 | $0.201 | 8.7 | 0.00 | 90.6% (89.8%) | 0 | 64s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k5-agent-maintainer-audit | path-a-core-skills | pass | 7 | 0 | — | agent-maintainer:1, opencode:1 | $0.097 | 73.0% | 74s |
| k5-agent-maintainer-audit | path-a-core-skills | pass | 7 | 0 | — | agent-maintainer:1, opencode:1 | $0.069 | 92.1% | 69s |
| k5-agent-maintainer-audit | path-a-core-skills | pass | 9 | 0 | — | agent-maintainer:1, opencode:1 | $0.086 | 93.1% | 85s |
| k5-agent-maintainer-audit | path-a-delegated | fail | 10 | 0 | — | opencode:1 | $0.075 | 91.2% | 68s |
| k5-agent-maintainer-audit | path-a-delegated | pass | 8 | 0 | — | opencode:1 | $0.057 | 90.3% | 54s |
| k5-agent-maintainer-audit | path-a-delegated | fail | 8 | 0 | — | opencode:1 | $0.068 | 90.2% | 70s |
