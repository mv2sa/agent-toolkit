# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-control | 0/2 (0.0%) [0-66%] | 0 | $0.005 | — | 6.5 | 0.00 | 86.7% (85.4%) | 0 | 34s |
| luna-skill-skill-creator | 1/2 (50.0%) [9-91%] | 0 | $0.012 | $0.012 | 9.0 | 0.00 | 82.5% (83.2%) | 0 | 65s |
| sol-skill-control | 0/2 (0.0%) [0-66%] | 0 | $0.172 | — | 15.0 | 0.00 | 92.5% (92.2%) | 0 | 75s |
| sol-skill-skill-creator | 2/2 (100.0%) [34-100%] | 0 | $0.322 | $0.161 | 12.5 | 0.00 | 86.4% (87.2%) | 0 | 128s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k4-skill-creator-quality | luna-skill-control | fail | 6 | 0 | — | opencode:1 | $0.002 | 86.7% | 30s |
| k4-skill-creator-quality | luna-skill-control | fail | 7 | 0 | — | opencode:1 | $0.003 | 86.8% | 38s |
| k4-skill-creator-quality | luna-skill-skill-creator | pass | 10 | 0 | — | skill-creator:1 | $0.008 | 87.9% | 86s |
| k4-skill-creator-quality | luna-skill-skill-creator | fail | 8 | 0 | — | skill-creator:1 | $0.005 | 73.3% | 43s |
| k4-skill-creator-quality | sol-skill-control | fail | 16 | 0 | — | opencode:1, other_skill:1 | $0.091 | 92.3% | 78s |
| k4-skill-creator-quality | sol-skill-control | fail | 14 | 0 | — | opencode:1, other_skill:1 | $0.082 | 92.6% | 71s |
| k4-skill-creator-quality | sol-skill-skill-creator | pass | 14 | 0 | — | opencode:1, other_skill:1, skill-creator:1 | $0.151 | 90.2% | 124s |
| k4-skill-creator-quality | sol-skill-skill-creator | pass | 11 | 0 | — | opencode:1, other_skill:1, skill-creator:1 | $0.171 | 81.4% | 132s |
