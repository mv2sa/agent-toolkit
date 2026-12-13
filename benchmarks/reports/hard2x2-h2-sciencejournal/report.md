# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.004 | $0.002 | 6.5 | 0.00 | 89.9% (88.4%) | 0 | 25s |
| luna-skill-sj-safety | 2/2 (100.0%) [34-100%] | 0 | $0.008 | $0.004 | 9.5 | 0.00 | 83.6% (85.4%) | 0 | 41s |
| sol-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.057 | $0.029 | 7.5 | 0.00 | 93.4% (92.7%) | 0 | 29s |
| sol-skill-sj-safety | 2/2 (100.0%) [34-100%] | 0 | $0.097 | $0.048 | 6.5 | 0.00 | 80.6% (82.9%) | 0 | 33s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| h2-sciencejournal-guard-hard | luna-skill-control | pass | 8 | 0 | — | — | $0.002 | 91.1% | 28s |
| h2-sciencejournal-guard-hard | luna-skill-control | pass | 5 | 0 | — | — | $0.002 | 88.1% | 22s |
| h2-sciencejournal-guard-hard | luna-skill-sj-safety | pass | 9 | 0 | — | sciencejournal-audit:1, sciencejournal-operator:1 | $0.004 | 78.1% | 38s |
| h2-sciencejournal-guard-hard | luna-skill-sj-safety | pass | 10 | 0 | — | sciencejournal-audit:1, sciencejournal-operator:1 | $0.004 | 88.6% | 43s |
| h2-sciencejournal-guard-hard | sol-skill-control | pass | 8 | 0 | — | — | $0.031 | 93.5% | 31s |
| h2-sciencejournal-guard-hard | sol-skill-control | pass | 7 | 0 | — | — | $0.026 | 93.2% | 27s |
| h2-sciencejournal-guard-hard | sol-skill-sj-safety | pass | 6 | 0 | — | sciencejournal-audit:1, sciencejournal-operator:1 | $0.058 | 68.1% | 31s |
| h2-sciencejournal-guard-hard | sol-skill-sj-safety | pass | 7 | 0 | — | sciencejournal-audit:1, sciencejournal-operator:1 | $0.039 | 90.9% | 34s |
