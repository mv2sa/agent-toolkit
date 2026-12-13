# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-direct | 0/2 (0.0%) [0-66%] | 0 | $0.044 | — | 26.5 | 0.00 | 94.0% (94.0%) | 0 | 198s |
| luna-only-security-reviewer | 0/2 (0.0%) [0-66%] | 0 | $0.178 | — | 26.0 | 1.00 | 91.6% (91.8%) | 0 | 155s |
| sol-direct | 0/2 (0.0%) [0-66%] | 0 | $0.488 | — | 16.0 | 0.00 | 92.3% (92.1%) | 0 | 223s |
| sol-only-security-reviewer | 0/2 (0.0%) [0-66%] | 0 | $0.584 | — | 19.0 | 1.00 | 88.5% (89.2%) | 0 | 208s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| a3-security-webhook | luna-direct | fail | 26 | 0 | reviewer:1, security-reviewer:1 | — | $0.022 | 94.1% | 198s |
| a3-security-webhook | luna-direct | fail | 27 | 0 | security-reviewer:1 | — | $0.022 | 93.9% | 199s |
| a3-security-webhook | luna-only-security-reviewer | fail | 28 | 1 | security-reviewer:1 | — | $0.072 | 94.1% | 173s |
| a3-security-webhook | luna-only-security-reviewer | fail | 24 | 1 | security-reviewer:1 | — | $0.106 | 88.6% | 136s |
| a3-security-webhook | sol-direct | fail | 17 | 0 | general:1, security-reviewer:1 | — | $0.249 | 92.4% | 218s |
| a3-security-webhook | sol-direct | fail | 15 | 0 | security-reviewer:1 | — | $0.239 | 92.1% | 227s |
| a3-security-webhook | sol-only-security-reviewer | fail | 20 | 1 | security-reviewer:1 | — | $0.315 | 88.2% | 226s |
| a3-security-webhook | sol-only-security-reviewer | fail | 18 | 1 | security-reviewer:1 | — | $0.269 | 88.7% | 189s |
