# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-artist-vector | 2/2 (100.0%) [34-100%] | 0 | $0.837 | $0.418 | 20.5 | 1.00 | 78.8% (79.3%) | 0 | 186s |
| luna-direct | 2/2 (100.0%) [34-100%] | 0 | $0.021 | $0.010 | 13.5 | 0.00 | 90.0% (89.8%) | 0 | 105s |
| luna-vector-skill | 2/2 (100.0%) [34-100%] | 0 | $0.014 | $0.007 | 11.0 | 0.00 | 86.7% (87.6%) | 0 | 62s |
| sol-artist-vector | 2/2 (100.0%) [34-100%] | 0 | $1.458 | $0.729 | 48.0 | 1.00 | 90.9% (91.1%) | 0 | 220s |
| sol-direct | 2/2 (100.0%) [34-100%] | 0 | $0.256 | $0.128 | 17.5 | 0.00 | 93.7% (93.7%) | 0 | 120s |
| sol-vector-skill | 2/2 (100.0%) [34-100%] | 0 | $0.257 | $0.128 | 15.5 | 0.00 | 91.2% (91.1%) | 0 | 86s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| c3-vector-brand-cleanup | luna-artist-vector | pass | 20 | 1 | artist:1 | clean-vector-svg:2 | $0.443 | 73.0% | 169s |
| c3-vector-brand-cleanup | luna-artist-vector | pass | 21 | 1 | artist:1 | clean-vector-svg:2 | $0.394 | 84.7% | 204s |
| c3-vector-brand-cleanup | luna-direct | pass | 13 | 0 | artist:1 | — | $0.009 | 90.2% | 90s |
| c3-vector-brand-cleanup | luna-direct | pass | 14 | 0 | artist:1 | — | $0.012 | 89.9% | 120s |
| c3-vector-brand-cleanup | luna-vector-skill | pass | 12 | 0 | artist:1 | clean-vector-svg:1 | $0.008 | 89.8% | 69s |
| c3-vector-brand-cleanup | luna-vector-skill | pass | 10 | 0 | artist:1 | clean-vector-svg:1 | $0.006 | 82.6% | 54s |
| c3-vector-brand-cleanup | sol-artist-vector | pass | 43 | 1 | artist:1 | clean-vector-svg:2 | $0.635 | 90.2% | 217s |
| c3-vector-brand-cleanup | sol-artist-vector | pass | 53 | 1 | artist:2 | clean-vector-svg:2 | $0.823 | 91.4% | 222s |
| c3-vector-brand-cleanup | sol-direct | pass | 16 | 0 | artist:1 | — | $0.105 | 94.3% | 103s |
| c3-vector-brand-cleanup | sol-direct | pass | 19 | 0 | artist:1 | — | $0.150 | 93.2% | 138s |
| c3-vector-brand-cleanup | sol-vector-skill | pass | 11 | 0 | artist:1 | clean-vector-svg:1 | $0.103 | 84.6% | 57s |
| c3-vector-brand-cleanup | sol-vector-skill | pass | 20 | 0 | artist:1 | clean-vector-svg:1 | $0.154 | 94.4% | 115s |
