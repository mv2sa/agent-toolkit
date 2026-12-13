# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-direct | 1/2 (50.0%) [9-91%] | 0 | $0.022 | $0.022 | 13.5 | 0.00 | 88.9% (89.7%) | 0 | 111s |
| luna-only-architect | 1/2 (50.0%) [9-91%] | 0 | $0.187 | $0.187 | 20.5 | 1.00 | 88.5% (89.3%) | 0 | 120s |
| sol-direct | 2/2 (100.0%) [34-100%] | 0 | $0.349 | $0.175 | 17.5 | 0.00 | 91.0% (92.0%) | 0 | 148s |
| sol-only-architect | 2/2 (100.0%) [34-100%] | 0 | $0.438 | $0.219 | 16.0 | 1.00 | 86.6% (87.3%) | 0 | 128s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| a1-architect-mvcc | luna-direct | fail | 13 | 0 | architect:1, reviewer:1 | — | $0.010 | 86.2% | 98s |
| a1-architect-mvcc | luna-direct | pass | 14 | 0 | architect:1, other_agent:1 | — | $0.012 | 91.0% | 124s |
| a1-architect-mvcc | luna-only-architect | pass | 21 | 1 | architect:1 | — | $0.092 | 90.0% | 124s |
| a1-architect-mvcc | luna-only-architect | fail | 20 | 1 | architect:1 | — | $0.094 | 87.2% | 114s |
| a1-architect-mvcc | sol-direct | pass | 18 | 0 | architect:1, general:1, reviewer:1 | — | $0.140 | 94.0% | 131s |
| a1-architect-mvcc | sol-direct | pass | 17 | 0 | architect:1, general:1, reviewer:1 | — | $0.209 | 88.1% | 166s |
| a1-architect-mvcc | sol-only-architect | pass | 14 | 1 | architect:1 | — | $0.218 | 81.3% | 126s |
| a1-architect-mvcc | sol-only-architect | pass | 18 | 1 | architect:1 | — | $0.220 | 90.4% | 129s |
