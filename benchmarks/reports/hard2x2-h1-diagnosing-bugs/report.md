# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.024 | $0.012 | 15.0 | 0.00 | 88.7% (89.7%) | 0 | 110s |
| luna-skill-diagnosing-bugs | 2/2 (100.0%) [34-100%] | 0 | $0.033 | $0.016 | 17.5 | 0.00 | 90.7% (90.9%) | 0 | 145s |
| sol-skill-control | 2/2 (100.0%) [34-100%] | 0 | $0.333 | $0.167 | 13.5 | 0.00 | 88.5% (89.5%) | 0 | 138s |
| sol-skill-diagnosing-bugs | 2/2 (100.0%) [34-100%] | 0 | $0.346 | $0.173 | 18.0 | 0.00 | 91.6% (92.6%) | 0 | 140s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| h1-diagnosing-bugs-hard | luna-skill-control | pass | 15 | 0 | — | — | $0.014 | 86.9% | 126s |
| h1-diagnosing-bugs-hard | luna-skill-control | pass | 15 | 0 | reviewer:1 | — | $0.010 | 91.1% | 94s |
| h1-diagnosing-bugs-hard | luna-skill-diagnosing-bugs | pass | 19 | 0 | other_agent:1, reviewer:1 | diagnosing-bugs:1 | $0.018 | 92.4% | 164s |
| h1-diagnosing-bugs-hard | luna-skill-diagnosing-bugs | pass | 16 | 0 | other_agent:1, reviewer:1 | — | $0.014 | 88.0% | 126s |
| h1-diagnosing-bugs-hard | sol-skill-control | pass | 14 | 0 | general:1, reviewer:1 | — | $0.176 | 91.2% | 161s |
| h1-diagnosing-bugs-hard | sol-skill-control | pass | 13 | 0 | general:1, reviewer:1 | — | $0.157 | 85.3% | 115s |
| h1-diagnosing-bugs-hard | sol-skill-diagnosing-bugs | pass | 17 | 0 | reviewer:1 | diagnosing-bugs:1 | $0.150 | 93.8% | 136s |
| h1-diagnosing-bugs-hard | sol-skill-diagnosing-bugs | pass | 19 | 0 | other_agent:1, reviewer:1 | diagnosing-bugs:1 | $0.196 | 89.8% | 144s |
