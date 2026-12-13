# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.007 | $0.004 | 6.5 | 0.00 | 87.0% (85.9%) | 0 | 45s |
| luna-skill-crit-thinking | 2/2 (100.0%) [34-100%] | 0 | $0.009 | $0.004 | 5.5 | 0.00 | 74.1% (75.7%) | 0 | 50s |
| luna-skill-peer-review | 0/2 (0.0%) [0-66%] | 0 | $0.003 | — | 5.0 | 0.00 | 76.9% (81.2%) | 0 | 18s |
| sol-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.149 | $0.075 | 5.5 | 0.00 | 86.3% (84.4%) | 0 | 84s |
| sol-skill-crit-thinking | 2/2 (100.0%) [34-100%] | 0 | $0.223 | $0.112 | 7.5 | 0.00 | 80.9% (83.4%) | 0 | 103s |
| sol-skill-peer-review | 1/2 (50.0%) [9-91%] | 0 | $0.162 | $0.162 | 6.0 | 0.00 | 79.2% (75.9%) | 0 | 72s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| h6-critical-review-hard | luna-skill-control | pass | 6 | 0 | — | — | $0.004 | 85.6% | 50s |
| h6-critical-review-hard | luna-skill-control | pass | 7 | 0 | — | — | $0.003 | 88.3% | 41s |
| h6-critical-review-hard | luna-skill-crit-thinking | pass | 5 | 0 | — | scientific-critical-thinking:1 | $0.004 | 61.6% | 43s |
| h6-critical-review-hard | luna-skill-crit-thinking | pass | 6 | 0 | — | scientific-critical-thinking:1 | $0.005 | 83.9% | 56s |
| h6-critical-review-hard | luna-skill-peer-review | fail | 5 | 0 | — | peer-review:1 | $0.001 | 90.0% | 19s |
| h6-critical-review-hard | luna-skill-peer-review | fail | 5 | 0 | — | peer-review:1 | $0.002 | 63.9% | 16s |
| h6-critical-review-hard | sol-skill-control | pass | 6 | 0 | — | — | $0.077 | 87.4% | 90s |
| h6-critical-review-hard | sol-skill-control | pass | 5 | 0 | — | — | $0.072 | 85.0% | 78s |
| h6-critical-review-hard | sol-skill-crit-thinking | pass | 7 | 0 | — | scientific-critical-thinking:1 | $0.092 | 86.8% | 95s |
| h6-critical-review-hard | sol-skill-crit-thinking | pass | 8 | 0 | — | scientific-critical-thinking:1 | $0.131 | 76.2% | 110s |
| h6-critical-review-hard | sol-skill-peer-review | pass | 8 | 0 | — | peer-review:1 | $0.121 | 87.5% | 120s |
| h6-critical-review-hard | sol-skill-peer-review | fail | 4 | 0 | — | peer-review:1 | $0.041 | 53.3% | 23s |
