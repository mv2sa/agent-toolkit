# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-skill-agent-maintainer | 2/2 (100.0%) [34-100%] | 0 | $0.014 | $0.007 | 11.5 | 0.00 | 86.3% (87.8%) | 0 | 68s |
| luna-skill-control | 0/2 (0.0%) [0-66%] | 0 | $0.013 | — | 14.0 | 0.00 | 88.6% (88.9%) | 0 | 66s |
| sol-skill-agent-maintainer | 2/2 (100.0%) [34-100%] | 0 | $0.167 | $0.084 | 9.0 | 0.00 | 85.4% (87.6%) | 0 | 74s |
| sol-skill-control | 0/2 (0.0%) [0-66%] | 0 | $0.147 | — | 8.0 | 0.00 | 82.2% (83.8%) | 0 | 62s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| k5-agent-maintainer-audit | luna-skill-agent-maintainer | pass | 11 | 0 | other_agent:1, reviewer:1 | agent-maintainer:1, opencode:1 | $0.006 | 89.4% | 64s |
| k5-agent-maintainer-audit | luna-skill-agent-maintainer | pass | 12 | 0 | other_agent:1, reviewer:1 | agent-maintainer:1 | $0.007 | 83.3% | 71s |
| k5-agent-maintainer-audit | luna-skill-control | fail | 12 | 0 | other_agent:1, reviewer:1 | opencode:1 | $0.006 | 81.5% | 59s |
| k5-agent-maintainer-audit | luna-skill-control | fail | 16 | 0 | other_agent:1, reviewer:1 | opencode:1 | $0.007 | 92.9% | 74s |
| k5-agent-maintainer-audit | sol-skill-agent-maintainer | pass | 9 | 0 | — | agent-maintainer:1, opencode:1 | $0.092 | 79.7% | 72s |
| k5-agent-maintainer-audit | sol-skill-agent-maintainer | pass | 9 | 0 | — | agent-maintainer:1, opencode:1 | $0.075 | 91.1% | 77s |
| k5-agent-maintainer-audit | sol-skill-control | fail | 7 | 0 | — | opencode:1 | $0.078 | 71.2% | 55s |
| k5-agent-maintainer-audit | sol-skill-control | fail | 9 | 0 | — | opencode:1 | $0.069 | 90.5% | 69s |
