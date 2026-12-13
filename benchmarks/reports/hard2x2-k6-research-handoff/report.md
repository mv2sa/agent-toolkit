# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-control | 1/2 (50.0%) [9-91%] | 0 | $0.004 | $0.004 | 9.5 | 0.00 | 93.6% (93.1%) | 0 | 31s |
| luna-skill-research-handoff | 2/2 (100.0%) [34-100%] | 0 | $0.007 | $0.004 | 10.5 | 0.00 | 85.9% (88.8%) | 0 | 39s |
| sol-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.049 | $0.024 | 8.0 | 0.00 | 94.7% (94.0%) | 0 | 28s |
| sol-skill-research-handoff | 2/2 (100.0%) [34-100%] | 0 | $0.090 | $0.045 | 8.5 | 0.00 | 84.9% (88.1%) | 0 | 37s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k6-research-handoff-coldstart | luna-skill-control | fail | 10 | 0 | — | — | $0.002 | 94.1% | 29s |
| k6-research-handoff-coldstart | luna-skill-control | pass | 9 | 0 | — | — | $0.002 | 93.0% | 33s |
| k6-research-handoff-coldstart | luna-skill-research-handoff | pass | 12 | 0 | — | research-handoff:1 | $0.005 | 81.7% | 48s |
| k6-research-handoff-coldstart | luna-skill-research-handoff | pass | 9 | 0 | — | research-handoff:1 | $0.002 | 92.0% | 30s |
| k6-research-handoff-coldstart | sol-skill-control | pass | 9 | 0 | — | — | $0.027 | 95.3% | 31s |
| k6-research-handoff-coldstart | sol-skill-control | pass | 7 | 0 | — | — | $0.022 | 94.0% | 25s |
| k6-research-handoff-coldstart | sol-skill-research-handoff | pass | 8 | 0 | — | research-handoff:1 | $0.054 | 73.7% | 34s |
| k6-research-handoff-coldstart | sol-skill-research-handoff | pass | 9 | 0 | — | research-handoff:1 | $0.036 | 94.9% | 40s |
