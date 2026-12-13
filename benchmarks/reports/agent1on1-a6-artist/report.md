# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-direct | 2/2 (100.0%) [34-100%] | 0 | $0.004 | $0.002 | 6.0 | 0.00 | 90.9% (89.8%) | 0 | 27s |
| luna-only-artist | 1/2 (50.0%) [9-91%] | 0 | $0.005 | $0.005 | 6.5 | 0.00 | 79.9% (85.2%) | 0 | 28s |
| sol-direct | 2/2 (100.0%) [34-100%] | 0 | $0.086 | $0.043 | 7.5 | 0.00 | 90.5% (89.9%) | 0 | 43s |
| sol-only-artist | 2/2 (100.0%) [34-100%] | 0 | $1.367 | $0.683 | 26.0 | 1.00 | 81.3% (81.2%) | 0 | 285s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| a6-artist-svg | luna-direct | pass | 7 | 0 | — | — | $0.003 | 91.0% | 32s |
| a6-artist-svg | luna-direct | pass | 5 | 0 | — | — | $0.001 | 90.7% | 22s |
| a6-artist-svg | luna-only-artist | fail | 8 | 0 | — | — | $0.003 | 73.5% | 31s |
| a6-artist-svg | luna-only-artist | pass | 5 | 0 | — | — | $0.002 | 90.9% | 24s |
| a6-artist-svg | sol-direct | pass | 7 | 0 | artist:1, other_agent:1 | — | $0.038 | 93.0% | 42s |
| a6-artist-svg | sol-direct | pass | 8 | 0 | artist:1 | — | $0.048 | 88.5% | 45s |
| a6-artist-svg | sol-only-artist | pass | 24 | 1 | artist:1 | — | $0.612 | 77.0% | 258s |
| a6-artist-svg | sol-only-artist | pass | 28 | 1 | artist:1 | — | $0.755 | 84.0% | 313s |
