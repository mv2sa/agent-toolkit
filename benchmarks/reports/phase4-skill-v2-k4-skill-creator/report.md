# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-core-skills | 0/3 (0.0%) [0-56%] | 0 | $0.602 | — | 20.7 | 0.00 | 85.5% (85.3%) | 0 | 132s |
| path-a-delegated | 0/3 (0.0%) [0-56%] | 0 | $0.205 | — | 13.3 | 0.00 | 92.6% (92.3%) | 0 | 62s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k4-skill-creator-quality | path-a-core-skills | fail | 19 | 0 | — | opencode:1, other_skill:1, skill-creator:1 | $0.171 | 87.4% | 120s |
| k4-skill-creator-quality | path-a-core-skills | fail | 18 | 0 | — | opencode:1, other_skill:1, skill-creator:1 | $0.196 | 81.5% | 145s |
| k4-skill-creator-quality | path-a-core-skills | fail | 25 | 0 | — | opencode:1, other_skill:2, skill-creator:1 | $0.236 | 86.5% | 131s |
| k4-skill-creator-quality | path-a-delegated | fail | 13 | 0 | — | opencode:1 | $0.065 | 93.1% | 59s |
| k4-skill-creator-quality | path-a-delegated | fail | 13 | 0 | — | opencode:1, other_skill:1 | $0.071 | 90.9% | 60s |
| k4-skill-creator-quality | path-a-delegated | fail | 14 | 0 | — | opencode:1, other_skill:1 | $0.070 | 93.7% | 68s |
