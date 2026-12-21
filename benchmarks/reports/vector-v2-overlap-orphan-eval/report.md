# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-direct | 2/4 (50.0%) [15-85%] | 0 | $0.044 | $0.022 | 12.2 | 0.00 | 90.7% (89.8%) | 0 | 182s |
| luna-vector-skill | 4/4 (100.0%) [51-100%] | 0 | $0.048 | $0.012 | 13.0 | 0.00 | 89.3% (88.8%) | 0 | 94s |
| sol-direct | 3/4 (75.0%) [30-95%] | 0 | $0.751 | $0.250 | 17.0 | 0.00 | 92.9% (92.5%) | 0 | 190s |
| sol-vector-skill | 4/4 (100.0%) [51-100%] | 0 | $0.600 | $0.150 | 18.8 | 0.00 | 94.1% (93.7%) | 0 | 120s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| c3-vector-brand-cleanup | luna-direct | pass | 8 | 0 | other_agent:1 | — | $0.007 | 87.5% | 115s |
| c3-vector-brand-cleanup | luna-direct | pass | 15 | 0 | artist:1 | — | $0.010 | 91.9% | 179s |
| c3-vector-brand-cleanup | luna-vector-skill | pass | 11 | 0 | other_agent:1 | clean-vector-svg:1 | $0.008 | 88.7% | 61s |
| c3-vector-brand-cleanup | luna-vector-skill | pass | 15 | 0 | artist:1 | clean-vector-svg:1 | $0.017 | 86.7% | 135s |
| c3-vector-brand-cleanup | sol-direct | pass | 18 | 0 | artist:1 | — | $0.149 | 93.8% | 161s |
| c3-vector-brand-cleanup | sol-direct | pass | 19 | 0 | artist:1 | — | $0.140 | 94.3% | 158s |
| c3-vector-brand-cleanup | sol-vector-skill | pass | 20 | 0 | artist:1 | clean-vector-svg:1 | $0.104 | 94.8% | 92s |
| c3-vector-brand-cleanup | sol-vector-skill | pass | 22 | 0 | artist:1 | clean-vector-svg:1 | $0.149 | 95.2% | 143s |
| c5-vector-mosaic-cloisonne | luna-direct | fail | 12 | 0 | — | — | $0.012 | 91.0% | 207s |
| c5-vector-mosaic-cloisonne | luna-direct | fail | 14 | 0 | — | — | $0.015 | 90.6% | 228s |
| c5-vector-mosaic-cloisonne | luna-vector-skill | pass | 16 | 0 | — | clean-vector-svg:1 | $0.013 | 92.5% | 96s |
| c5-vector-mosaic-cloisonne | luna-vector-skill | pass | 10 | 0 | — | clean-vector-svg:1 | $0.010 | 88.0% | 86s |
| c5-vector-mosaic-cloisonne | sol-direct | fail | 19 | 0 | general:1, reviewer:1 | — | $0.249 | 93.2% | 245s |
| c5-vector-mosaic-cloisonne | sol-direct | pass | 12 | 0 | — | — | $0.213 | 89.5% | 198s |
| c5-vector-mosaic-cloisonne | sol-vector-skill | pass | 11 | 0 | — | clean-vector-svg:1 | $0.138 | 90.8% | 97s |
| c5-vector-mosaic-cloisonne | sol-vector-skill | pass | 22 | 0 | explore:1, reviewer:1 | clean-vector-svg:1 | $0.208 | 94.5% | 145s |
