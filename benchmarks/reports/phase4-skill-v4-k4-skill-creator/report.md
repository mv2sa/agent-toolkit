# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-core-skills | 3/3 (100.0%) [44-100%] | 0 | $0.405 | $0.135 | 12.7 | 0.00 | 91.7% (91.3%) | 0 | 122s |
| path-a-delegated | 0/3 (0.0%) [0-56%] | 0 | $0.259 | — | 14.7 | 0.00 | 92.4% (92.1%) | 0 | 75s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k4-skill-creator-quality | path-a-core-skills | pass | 10 | 0 | — | opencode:1, skill-creator:1 | $0.115 | 91.6% | 110s |
| k4-skill-creator-quality | path-a-core-skills | pass | 12 | 0 | — | opencode:1, other_skill:1, skill-creator:1 | $0.155 | 90.6% | 138s |
| k4-skill-creator-quality | path-a-core-skills | pass | 16 | 0 | — | opencode:1, skill-creator:1 | $0.135 | 92.6% | 119s |
| k4-skill-creator-quality | path-a-delegated | fail | 15 | 0 | — | opencode:1, other_skill:1 | $0.095 | 94.1% | 85s |
| k4-skill-creator-quality | path-a-delegated | fail | 16 | 0 | — | opencode:1, other_skill:1 | $0.070 | 95.1% | 71s |
| k4-skill-creator-quality | path-a-delegated | fail | 13 | 0 | — | opencode:1, other_skill:1 | $0.094 | 88.0% | 68s |
