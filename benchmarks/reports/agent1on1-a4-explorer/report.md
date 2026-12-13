# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-direct | 2/2 (100.0%) [34-100%] | 0 | $0.011 | $0.005 | 12.5 | 0.00 | 91.8% (91.6%) | 0 | 55s |
| luna-only-explorer | 2/2 (100.0%) [34-100%] | 0 | $0.015 | $0.007 | 18.5 | 1.00 | 83.9% (84.2%) | 0 | 58s |
| sol-direct | 2/2 (100.0%) [34-100%] | 0 | $0.110 | $0.055 | 11.0 | 0.00 | 92.5% (92.2%) | 0 | 46s |
| sol-only-explorer | 2/2 (100.0%) [34-100%] | 0 | $0.117 | $0.059 | 18.5 | 1.00 | 86.5% (88.4%) | 0 | 43s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| a4-explorer-loghunt | luna-direct | pass | 13 | 0 | explorer:1 | — | $0.006 | 92.0% | 60s |
| a4-explorer-loghunt | luna-direct | pass | 12 | 0 | explorer:1 | — | $0.005 | 91.7% | 51s |
| a4-explorer-loghunt | luna-only-explorer | pass | 17 | 1 | explorer:2 | — | $0.008 | 76.9% | 69s |
| a4-explorer-loghunt | luna-only-explorer | pass | 20 | 1 | explorer:1 | — | $0.007 | 88.4% | 48s |
| a4-explorer-loghunt | sol-direct | pass | 11 | 0 | explorer:1, other_agent:1 | — | $0.052 | 93.0% | 45s |
| a4-explorer-loghunt | sol-direct | pass | 11 | 0 | explorer:1 | — | $0.059 | 92.2% | 46s |
| a4-explorer-loghunt | sol-only-explorer | pass | 21 | 1 | explorer:1 | — | $0.073 | 84.0% | 44s |
| a4-explorer-loghunt | sol-only-explorer | pass | 16 | 1 | explorer:1 | — | $0.044 | 90.5% | 43s |
