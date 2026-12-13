# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-artist-vector | 2/2 (100.0%) [34-100%] | 0 | $1.526 | $0.763 | 20.0 | 1.00 | 82.2% (81.2%) | 0 | 402s |
| luna-direct | 1/2 (50.0%) [9-91%] | 0 | $0.036 | $0.036 | 18.5 | 0.00 | 93.0% (91.5%) | 0 | 182s |
| luna-vector-skill | 2/2 (100.0%) [34-100%] | 0 | $0.020 | $0.010 | 11.0 | 0.00 | 88.0% (87.7%) | 0 | 100s |
| sol-artist-vector | 0/2 (0.0%) [0-66%] | 0 | $1.824 | — | 25.0 | 1.00 | 85.2% (85.1%) | 0 | 421s |
| sol-direct | 0/2 (0.0%) [0-66%] | 0 | $0.427 | — | 21.5 | 0.00 | 94.8% (94.7%) | 0 | 204s |
| sol-vector-skill | 0/2 (0.0%) [0-66%] | 0 | $0.277 | — | 13.5 | 0.00 | 91.8% (91.6%) | 0 | 109s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| c4-vector-brand-author | luna-artist-vector | pass | 17 | 1 | artist:1 | clean-vector-svg:2 | $0.738 | 78.4% | 421s |
| c4-vector-brand-author | luna-artist-vector | pass | 23 | 1 | artist:2 | clean-vector-svg:2 | $0.788 | 84.4% | 384s |
| c4-vector-brand-author | luna-direct | fail | 12 | 0 | artist:1 | — | $0.012 | 88.9% | 120s |
| c4-vector-brand-author | luna-direct | pass | 25 | 0 | artist:1 | — | $0.024 | 94.2% | 243s |
| c4-vector-brand-author | luna-vector-skill | pass | 11 | 0 | artist:1 | clean-vector-svg:1 | $0.009 | 87.7% | 94s |
| c4-vector-brand-author | luna-vector-skill | pass | 11 | 0 | — | clean-vector-svg:1 | $0.011 | 88.2% | 107s |
| c4-vector-brand-author | sol-artist-vector | timeout (AgentTimeoutError) | 25 | 1 | artist:1 | clean-vector-svg:2 | $0.824 | 85.7% | 421s |
| c4-vector-brand-author | sol-artist-vector | timeout (AgentTimeoutError) | 25 | 1 | artist:1 | clean-vector-svg:2 | $1.000 | 84.7% | 421s |
| c4-vector-brand-author | sol-direct | fail | 20 | 0 | artist:1 | — | $0.192 | 94.5% | 187s |
| c4-vector-brand-author | sol-direct | fail | 23 | 0 | artist:1 | — | $0.235 | 95.0% | 222s |
| c4-vector-brand-author | sol-vector-skill | fail | 14 | 0 | — | clean-vector-svg:1, opencode:1 | $0.127 | 92.4% | 94s |
| c4-vector-brand-author | sol-vector-skill | fail | 13 | 0 | artist:1 | clean-vector-svg:1 | $0.150 | 91.2% | 125s |
