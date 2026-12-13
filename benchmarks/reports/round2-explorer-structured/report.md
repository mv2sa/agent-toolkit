# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sol-direct | 2/2 (100.0%) [34-100%] | 0 | $0.104 | $0.052 | 11.0 | 0.00 | 93.3% (93.0%) | 0 | 44s |
| sol-only-explorer | 2/2 (100.0%) [34-100%] | 0 | $0.120 | $0.060 | 16.5 | 1.00 | 86.3% (87.7%) | 0 | 42s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| a4-explorer-loghunt | sol-direct | pass | 13 | 0 | explorer:1 | — | $0.062 | 93.2% | 49s |
| a4-explorer-loghunt | sol-direct | pass | 9 | 0 | explorer:1 | — | $0.042 | 93.5% | 39s |
| a4-explorer-loghunt | sol-only-explorer | pass | 17 | 1 | explorer:1 | — | $0.049 | 93.0% | 43s |
| a4-explorer-loghunt | sol-only-explorer | pass | 16 | 1 | explorer:1 | — | $0.071 | 78.7% | 42s |
