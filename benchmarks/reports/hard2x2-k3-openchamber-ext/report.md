# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-control | 0/2 (0.0%) [0-66%] | 0 | $0.007 | — | 12.0 | 0.00 | 92.9% (92.6%) | 0 | 46s |
| luna-skill-openchamber-ext | 2/2 (100.0%) [34-100%] | 0 | $0.008 | $0.004 | 14.0 | 0.00 | 90.1% (92.1%) | 0 | 45s |
| sol-skill-control | 0/2 (0.0%) [0-66%] | 0 | $0.079 | — | 10.5 | 0.00 | 92.8% (92.5%) | 0 | 35s |
| sol-skill-openchamber-ext | 2/2 (100.0%) [34-100%] | 0 | $0.110 | $0.055 | 12.0 | 0.00 | 89.2% (91.7%) | 0 | 47s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k3-openchamber-extension-check | luna-skill-control | fail | 12 | 0 | — | — | $0.003 | 93.1% | 46s |
| k3-openchamber-extension-check | luna-skill-control | fail | 12 | 0 | — | — | $0.004 | 92.8% | 47s |
| k3-openchamber-extension-check | luna-skill-openchamber-ext | pass | 13 | 0 | — | openchamber-extension:1 | $0.004 | 93.6% | 48s |
| k3-openchamber-extension-check | luna-skill-openchamber-ext | pass | 15 | 0 | — | openchamber-extension:1 | $0.004 | 87.3% | 42s |
| k3-openchamber-extension-check | sol-skill-control | fail | 9 | 0 | — | opencode:1 | $0.031 | 93.6% | 30s |
| k3-openchamber-extension-check | sol-skill-control | fail | 12 | 0 | — | opencode:1 | $0.048 | 92.4% | 41s |
| k3-openchamber-extension-check | sol-skill-openchamber-ext | pass | 12 | 0 | — | openchamber-extension:1 | $0.045 | 94.8% | 49s |
| k3-openchamber-extension-check | sol-skill-openchamber-ext | pass | 12 | 0 | — | openchamber-extension:1 | $0.065 | 83.8% | 45s |
