# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.009 | $0.005 | 8.0 | 0.00 | 88.7% (87.8%) | 0 | 52s |
| luna-skill-stat-power | 2/2 (100.0%) [34-100%] | 0 | $0.012 | $0.006 | 11.5 | 0.00 | 91.2% (90.8%) | 0 | 61s |
| sol-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.097 | $0.049 | 6.0 | 0.00 | 90.5% (89.2%) | 0 | 50s |
| sol-skill-stat-power | 2/2 (100.0%) [34-100%] | 0 | $0.117 | $0.058 | 6.0 | 0.00 | 87.1% (85.8%) | 0 | 52s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| h4-statistical-power-hard | luna-skill-control | pass | 7 | 0 | — | — | $0.003 | 89.3% | 36s |
| h4-statistical-power-hard | luna-skill-control | pass | 9 | 0 | — | — | $0.006 | 88.4% | 67s |
| h4-statistical-power-hard | luna-skill-stat-power | pass | 13 | 0 | — | statistical-power:1 | $0.007 | 91.7% | 73s |
| h4-statistical-power-hard | luna-skill-stat-power | pass | 10 | 0 | — | statistical-power:1 | $0.005 | 90.6% | 48s |
| h4-statistical-power-hard | sol-skill-control | pass | 6 | 0 | — | — | $0.053 | 88.8% | 54s |
| h4-statistical-power-hard | sol-skill-control | pass | 6 | 0 | — | — | $0.044 | 92.4% | 47s |
| h4-statistical-power-hard | sol-skill-stat-power | pass | 6 | 0 | — | statistical-power:1 | $0.057 | 87.3% | 50s |
| h4-statistical-power-hard | sol-skill-stat-power | pass | 6 | 0 | — | statistical-power:1 | $0.060 | 86.9% | 54s |
