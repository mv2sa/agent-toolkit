# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-core-skills | 3/3 (100.0%) [44-100%] | 0 | $0.244 | $0.081 | 7.7 | 0.00 | 84.8% (86.5%) | 0 | 69s |
| path-a-delegated | 1/3 (33.3%) [6-79%] | 0 | $0.211 | $0.211 | 9.3 | 0.00 | 88.3% (88.9%) | 0 | 62s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k5-agent-maintainer-audit | path-a-core-skills | pass | 8 | 0 | — | agent-maintainer:1, opencode:1, token-economy:1 | $0.069 | 90.2% | 65s |
| k5-agent-maintainer-audit | path-a-core-skills | pass | 8 | 0 | — | agent-maintainer:1, opencode:1, token-economy:1 | $0.110 | 76.4% | 81s |
| k5-agent-maintainer-audit | path-a-core-skills | pass | 7 | 0 | — | agent-maintainer:1, opencode:1, token-economy:1 | $0.064 | 89.1% | 62s |
| k5-agent-maintainer-audit | path-a-delegated | pass | 8 | 0 | — | opencode:1 | $0.057 | 92.8% | 57s |
| k5-agent-maintainer-audit | path-a-delegated | fail | 12 | 0 | — | opencode:1 | $0.078 | 92.8% | 73s |
| k5-agent-maintainer-audit | path-a-delegated | fail | 8 | 0 | — | opencode:1 | $0.076 | 75.1% | 56s |
