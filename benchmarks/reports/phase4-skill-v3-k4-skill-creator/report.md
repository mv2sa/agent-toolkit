# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-core-skills | 0/3 (0.0%) [0-56%] | 0 | $1.892 | — | 151.0 | 0.00 | 93.4% (93.5%) | 0 | 202s |
| path-a-delegated | 0/3 (0.0%) [0-56%] | 0 | $0.201 | — | 13.3 | 0.00 | 93.7% (93.3%) | 0 | 63s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k4-skill-creator-quality | path-a-core-skills | fail | 144 | 0 | — | opencode:1, other_skill:21, skill-creator:1 | $0.603 | 93.6% | 197s |
| k4-skill-creator-quality | path-a-core-skills | fail | 156 | 0 | — | opencode:1, other_skill:23, skill-creator:1 | $0.633 | 93.5% | 214s |
| k4-skill-creator-quality | path-a-core-skills | fail | 153 | 0 | — | opencode:1, other_skill:23, skill-creator:1 | $0.656 | 93.2% | 193s |
| k4-skill-creator-quality | path-a-delegated | fail | 16 | 0 | — | opencode:1, other_skill:1 | $0.073 | 95.0% | 69s |
| k4-skill-creator-quality | path-a-delegated | fail | 12 | 0 | — | opencode:1, other_skill:1 | $0.053 | 94.2% | 54s |
| k4-skill-creator-quality | path-a-delegated | fail | 12 | 0 | — | opencode:1, other_skill:2 | $0.075 | 91.4% | 67s |
