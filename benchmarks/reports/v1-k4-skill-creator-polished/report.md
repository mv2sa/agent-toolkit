# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-control | 0/2 (0.0%) [0-66%] | 0 | $0.007 | — | 8.0 | 0.00 | 81.1% (83.5%) | 0 | 39s |
| luna-skill-skill-creator | 2/2 (100.0%) [34-100%] | 0 | $0.016 | $0.008 | 11.0 | 0.00 | 84.9% (86.0%) | 0 | 74s |
| sol-skill-control | 0/2 (0.0%) [0-66%] | 0 | $0.191 | — | 17.0 | 0.00 | 90.1% (91.0%) | 0 | 72s |
| sol-skill-skill-creator | 2/2 (100.0%) [34-100%] | 0 | $0.417 | $0.209 | 16.0 | 0.00 | 91.0% (91.4%) | 0 | 182s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k4-skill-creator-quality | luna-skill-control | fail | 8 | 0 | — | opencode:1 | $0.003 | 73.0% | 35s |
| k4-skill-creator-quality | luna-skill-control | fail | 8 | 0 | — | opencode:1 | $0.003 | 88.3% | 42s |
| k4-skill-creator-quality | luna-skill-skill-creator | pass | 12 | 0 | — | skill-creator:1 | $0.007 | 90.0% | 72s |
| k4-skill-creator-quality | luna-skill-skill-creator | pass | 10 | 0 | — | skill-creator:1 | $0.008 | 78.4% | 75s |
| k4-skill-creator-quality | sol-skill-control | fail | 16 | 0 | — | opencode:1, other_skill:1 | $0.108 | 84.7% | 69s |
| k4-skill-creator-quality | sol-skill-control | fail | 18 | 0 | — | opencode:1, other_skill:2 | $0.082 | 94.8% | 75s |
| k4-skill-creator-quality | sol-skill-skill-creator | pass | 12 | 0 | — | opencode:1, other_skill:1, skill-creator:1 | $0.150 | 90.9% | 143s |
| k4-skill-creator-quality | sol-skill-skill-creator | pass | 20 | 0 | — | opencode:1, skill-creator:1 | $0.267 | 91.0% | 221s |
