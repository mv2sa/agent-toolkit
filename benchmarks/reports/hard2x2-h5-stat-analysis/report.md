# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.009 | $0.005 | 7.0 | 0.00 | 84.5% (82.9%) | 0 | 54s |
| luna-skill-stat-analysis | 0/2 (0.0%) [0-66%] | 0 | $0.010 | — | 7.0 | 0.00 | 79.8% (81.6%) | 0 | 43s |
| sol-skill-control | 0/2 (0.0%) [0-66%] | 0 | $0.109 | — | 6.5 | 0.00 | 88.7% (87.6%) | 0 | 53s |
| sol-skill-stat-analysis | 0/2 (0.0%) [0-66%] | 0 | $0.222 | — | 8.5 | 0.00 | 85.9% (88.0%) | 0 | 85s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| h5-statistical-analysis-hard | luna-skill-control | pass | 6 | 0 | — | — | $0.004 | 82.4% | 46s |
| h5-statistical-analysis-hard | luna-skill-control | pass | 8 | 0 | — | — | $0.005 | 85.8% | 63s |
| h5-statistical-analysis-hard | luna-skill-stat-analysis | fail | 7 | 0 | — | statistical-analysis:1 | $0.004 | 85.2% | 44s |
| h5-statistical-analysis-hard | luna-skill-stat-analysis | fail | 7 | 0 | — | statistical-analysis:1 | $0.005 | 74.5% | 42s |
| h5-statistical-analysis-hard | sol-skill-control | fail | 7 | 0 | — | — | $0.058 | 88.9% | 57s |
| h5-statistical-analysis-hard | sol-skill-control | fail | 6 | 0 | — | — | $0.051 | 88.5% | 49s |
| h5-statistical-analysis-hard | sol-skill-stat-analysis | fail | 8 | 0 | — | statistical-analysis:1 | $0.091 | 92.7% | 84s |
| h5-statistical-analysis-hard | sol-skill-stat-analysis | fail | 9 | 0 | — | statistical-analysis:1 | $0.131 | 80.2% | 86s |
