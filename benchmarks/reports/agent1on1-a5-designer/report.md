# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-direct | 2/2 (100.0%) [34-100%] | 0 | $0.011 | $0.005 | 7.5 | 0.00 | 85.0% (83.9%) | 0 | 55s |
| luna-only-designer | 2/2 (100.0%) [34-100%] | 0 | $0.012 | $0.006 | 8.5 | 0.00 | 82.6% (84.4%) | 0 | 55s |
| sol-direct | 2/2 (100.0%) [34-100%] | 0 | $0.426 | $0.213 | 23.0 | 0.00 | 93.7% (93.4%) | 0 | 190s |
| sol-only-designer | 2/2 (100.0%) [34-100%] | 0 | $0.996 | $0.498 | 34.0 | 1.00 | 92.5% (92.4%) | 0 | 187s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| a5-designer-dashboard | luna-direct | pass | 8 | 0 | — | — | $0.005 | 87.7% | 50s |
| a5-designer-dashboard | luna-direct | pass | 7 | 0 | — | — | $0.006 | 82.2% | 60s |
| a5-designer-dashboard | luna-only-designer | pass | 6 | 0 | — | — | $0.005 | 85.1% | 48s |
| a5-designer-dashboard | luna-only-designer | pass | 11 | 0 | — | — | $0.007 | 81.3% | 61s |
| a5-designer-dashboard | sol-direct | pass | 18 | 0 | designer:1 | — | $0.204 | 92.5% | 171s |
| a5-designer-dashboard | sol-direct | pass | 28 | 0 | designer:1, other_agent:1 | — | $0.222 | 94.5% | 209s |
| a5-designer-dashboard | sol-only-designer | pass | 27 | 1 | designer:1 | — | $0.302 | 91.6% | 147s |
| a5-designer-dashboard | sol-only-designer | pass | 41 | 1 | designer:1 | — | $0.694 | 92.8% | 226s |
