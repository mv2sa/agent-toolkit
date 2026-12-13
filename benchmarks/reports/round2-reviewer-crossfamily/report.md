# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sol-direct | 0/2 (0.0%) [0-66%] | 0 | $0.458 | — | 13.5 | 0.00 | 88.5% (89.7%) | 0 | 200s |
| sol-only-reviewer | 0/2 (0.0%) [0-66%] | 0 | $0.592 | — | 16.0 | 1.00 | 85.0% (86.2%) | 0 | 207s |
| sol-only-reviewer-sol | 0/2 (0.0%) [0-66%] | 0 | $0.793 | — | 27.0 | 1.00 | 91.7% (91.5%) | 0 | 309s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| r2-reviewer-subtle | sol-direct | fail | 13 | 0 | security-reviewer:1 | — | $0.210 | 91.0% | 192s |
| r2-reviewer-subtle | sol-direct | fail | 14 | 0 | general:1, security-reviewer:1 | — | $0.247 | 86.2% | 208s |
| r2-reviewer-subtle | sol-only-reviewer | fail | 18 | 1 | reviewer:1 | — | $0.342 | 82.3% | 224s |
| r2-reviewer-subtle | sol-only-reviewer | fail | 14 | 1 | reviewer:1 | — | $0.249 | 88.6% | 190s |
| r2-reviewer-subtle | sol-only-reviewer-sol | fail | 23 | 1 | reviewer:1 | — | $0.398 | 90.9% | 315s |
| r2-reviewer-subtle | sol-only-reviewer-sol | fail | 31 | 1 | reviewer:1 | — | $0.396 | 92.5% | 303s |
