# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sol-artist-vector | 0/2 (0.0%) [0-66%] | 0 | $1.676 | — | 43.0 | 1.00 | 92.0% (92.4%) | 0 | 421s |
| sol-direct | 2/2 (100.0%) [34-100%] | 0 | $0.492 | $0.246 | 28.0 | 0.00 | 96.0% (95.2%) | 0 | 233s |
| sol-vector-skill | 2/2 (100.0%) [34-100%] | 0 | $0.402 | $0.201 | 16.0 | 0.00 | 90.9% (90.9%) | 0 | 162s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| c4-vector-brand-author | sol-artist-vector | timeout (AgentTimeoutError) | 46 | 1 | artist:2 | clean-vector-svg:2 | $1.192 | 90.1% | 421s |
| c4-vector-brand-author | sol-artist-vector | timeout (AgentTimeoutError) | 40 | 1 | artist:1 | clean-vector-svg:2 | $0.485 | 94.0% | 421s |
| c4-vector-brand-author | sol-direct | pass | 40 | 0 | artist:1 | — | $0.290 | 97.0% | 277s |
| c4-vector-brand-author | sol-direct | pass | 16 | 0 | — | — | $0.202 | 93.4% | 189s |
| c4-vector-brand-author | sol-vector-skill | pass | 13 | 0 | artist:1 | clean-vector-svg:1 | $0.211 | 84.9% | 160s |
| c4-vector-brand-author | sol-vector-skill | pass | 19 | 0 | artist:1 | clean-vector-svg:1 | $0.191 | 94.5% | 164s |
