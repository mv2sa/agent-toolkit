# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-direct | 2/2 (100.0%) [34-100%] | 0 | $0.031 | $0.016 | 21.0 | 0.00 | 93.6% (93.6%) | 0 | 138s |
| luna-only-reviewer | 2/2 (100.0%) [34-100%] | 0 | $0.143 | $0.072 | 27.0 | 0.50 | 88.7% (89.6%) | 0 | 144s |
| sol-direct | 2/2 (100.0%) [34-100%] | 0 | $0.383 | $0.191 | 16.5 | 0.00 | 92.8% (92.7%) | 0 | 161s |
| sol-only-reviewer | 2/2 (100.0%) [34-100%] | 0 | $0.638 | $0.319 | 26.0 | 1.00 | 90.3% (90.7%) | 0 | 234s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| a2-reviewer-billing | luna-direct | pass | 21 | 0 | — | — | $0.017 | 93.4% | 144s |
| a2-reviewer-billing | luna-direct | pass | 21 | 0 | reviewer:1 | — | $0.014 | 93.8% | 133s |
| a2-reviewer-billing | luna-only-reviewer | pass | 16 | 0 | — | — | $0.012 | 88.5% | 107s |
| a2-reviewer-billing | luna-only-reviewer | pass | 38 | 1 | reviewer:2 | — | $0.132 | 88.7% | 181s |
| a2-reviewer-billing | sol-direct | pass | 17 | 0 | reviewer:1 | — | $0.196 | 92.2% | 156s |
| a2-reviewer-billing | sol-direct | pass | 16 | 0 | reviewer:1 | — | $0.187 | 93.5% | 167s |
| a2-reviewer-billing | sol-only-reviewer | pass | 22 | 1 | reviewer:1 | — | $0.257 | 90.3% | 190s |
| a2-reviewer-billing | sol-only-reviewer | pass | 30 | 1 | reviewer:1 | — | $0.381 | 90.3% | 278s |
