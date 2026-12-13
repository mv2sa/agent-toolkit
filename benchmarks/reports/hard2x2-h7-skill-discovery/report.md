# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.002 | $0.001 | 5.0 | 0.00 | 92.6% (91.3%) | 0 | 16s |
| luna-skill-skill-discovery | 2/2 (100.0%) [34-100%] | 0 | $0.003 | $0.002 | 6.0 | 0.00 | 79.1% (83.8%) | 0 | 20s |
| sol-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.043 | $0.022 | 5.5 | 0.00 | 92.0% (90.8%) | 0 | 22s |
| sol-skill-skill-discovery | 2/2 (100.0%) [34-100%] | 0 | $0.075 | $0.037 | 5.5 | 0.00 | 78.1% (82.8%) | 0 | 28s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| h7-skill-discovery-judgment | luna-skill-control | pass | 5 | 0 | — | — | $0.001 | 92.8% | 16s |
| h7-skill-discovery-judgment | luna-skill-control | pass | 5 | 0 | — | — | $0.001 | 92.5% | 16s |
| h7-skill-discovery-judgment | luna-skill-skill-discovery | pass | 6 | 0 | — | skill-discovery:1 | $0.001 | 92.3% | 20s |
| h7-skill-discovery-judgment | luna-skill-skill-discovery | pass | 6 | 0 | — | skill-discovery:1 | $0.002 | 65.8% | 20s |
| h7-skill-discovery-judgment | sol-skill-control | pass | 6 | 0 | — | opencode:1 | $0.023 | 92.4% | 23s |
| h7-skill-discovery-judgment | sol-skill-control | pass | 5 | 0 | — | opencode:1 | $0.021 | 91.4% | 22s |
| h7-skill-discovery-judgment | sol-skill-skill-discovery | pass | 6 | 0 | — | opencode:1, skill-discovery:1 | $0.049 | 67.8% | 29s |
| h7-skill-discovery-judgment | sol-skill-skill-discovery | pass | 5 | 0 | — | opencode:1, skill-discovery:1 | $0.026 | 90.1% | 26s |
