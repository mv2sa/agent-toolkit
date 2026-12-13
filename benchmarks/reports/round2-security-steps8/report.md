# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sol-direct | 2/2 (100.0%) [34-100%] | 0 | $0.509 | $0.254 | 17.5 | 0.00 | 93.1% (92.9%) | 0 | 223s |
| sol-only-security-reviewer | 2/2 (100.0%) [34-100%] | 0 | $0.619 | $0.309 | 18.5 | 1.00 | 88.3% (89.0%) | 0 | 212s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| a3-security-webhook | sol-direct | pass | 19 | 0 | general:1, security-reviewer:1 | — | $0.251 | 93.8% | 218s |
| a3-security-webhook | sol-direct | pass | 16 | 0 | other_agent:1, security-reviewer:1 | — | $0.257 | 92.2% | 228s |
| a3-security-webhook | sol-only-security-reviewer | pass | 18 | 1 | security-reviewer:1 | — | $0.328 | 84.4% | 204s |
| a3-security-webhook | sol-only-security-reviewer | pass | 19 | 1 | security-reviewer:1 | — | $0.291 | 91.8% | 221s |
