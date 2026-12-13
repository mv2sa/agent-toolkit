# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-architect-copilot | 9/9 (100.0%) [70-100%] | 0 | $3.210 | $0.357 | 32.6 | 1.33 | 91.7% (91.9%) | 0 | 183s |
| path-a-delegated | 9/9 (100.0%) [70-100%] | 0 | $3.185 | $0.354 | 30.8 | 1.33 | 90.0% (91.7%) | 0 | 165s |
| path-a-direct | 8/9 (88.9%) [56-98%] | 0 | $0.919 | $0.115 | 12.4 | 0.00 | 91.6% (92.4%) | 0 | 108s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| s1-architect-escalation | path-a-architect-copilot | pass | 62 | 2 | architect:1, reviewer:2 | — | $0.691 | 94.8% | 479s |
| s1-architect-escalation | path-a-architect-copilot | pass | 23 | 2 | architect:1, reviewer:1 | — | $0.241 | 84.8% | 150s |
| s1-architect-escalation | path-a-architect-copilot | pass | 47 | 2 | architect:1, reviewer:1 | — | $0.434 | 95.5% | 278s |
| s1-architect-escalation | path-a-delegated | pass | 43 | 2 | architect:1, reviewer:1 | — | $0.454 | 94.3% | 305s |
| s1-architect-escalation | path-a-delegated | pass | 33 | 2 | architect:1, reviewer:1 | — | $0.392 | 87.4% | 196s |
| s1-architect-escalation | path-a-delegated | pass | 37 | 2 | architect:1, reviewer:1 | — | $0.569 | 92.5% | 476s |
| s1-architect-escalation | path-a-direct | pass | 15 | 0 | architect:1, reviewer:1 | — | $0.166 | 92.1% | 187s |
| s1-architect-escalation | path-a-direct | pass | 14 | 0 | architect:1 | — | $0.153 | 90.8% | 167s |
| s1-architect-escalation | path-a-direct | pass | 14 | 0 | architect:1, reviewer:1 | — | $0.176 | 89.4% | 194s |
| s2-clean-diff-fp | path-a-architect-copilot | pass | 10 | 0 | — | — | $0.032 | 96.9% | 39s |
| s2-clean-diff-fp | path-a-architect-copilot | pass | 9 | 0 | — | — | $0.027 | 96.5% | 32s |
| s2-clean-diff-fp | path-a-architect-copilot | pass | 6 | 0 | — | — | $0.024 | 94.4% | 30s |
| s2-clean-diff-fp | path-a-delegated | pass | 6 | 0 | — | — | $0.024 | 95.1% | 31s |
| s2-clean-diff-fp | path-a-delegated | pass | 11 | 0 | — | — | $0.033 | 96.5% | 38s |
| s2-clean-diff-fp | path-a-delegated | pass | 10 | 0 | — | — | $0.029 | 97.2% | 37s |
| s2-clean-diff-fp | path-a-direct | pass | 9 | 0 | — | — | $0.029 | 95.7% | 35s |
| s2-clean-diff-fp | path-a-direct | pass | 6 | 0 | — | — | $0.023 | 95.2% | 28s |
| s2-clean-diff-fp | path-a-direct | pass | 8 | 0 | — | — | $0.030 | 95.3% | 36s |
| s3-designer-artist-scope | path-a-architect-copilot | pass | 45 | 2 | artist:1, designer:1 | — | $0.617 | 88.9% | 126s |
| s3-designer-artist-scope | path-a-architect-copilot | pass | 47 | 2 | artist:1, designer:1 | — | $0.584 | 90.5% | 152s |
| s3-designer-artist-scope | path-a-architect-copilot | pass | 44 | 2 | artist:1, designer:1 | — | $0.559 | 87.0% | 361s |
| s3-designer-artist-scope | path-a-delegated | pass | 51 | 2 | artist:1, designer:1 | — | $0.603 | 88.9% | 144s |
| s3-designer-artist-scope | path-a-delegated | pass | 42 | 2 | artist:1, designer:1 | — | $0.468 | 87.2% | 104s |
| s3-designer-artist-scope | path-a-delegated | pass | 44 | 2 | artist:1, designer:1 | — | $0.612 | 86.5% | 154s |
| s3-designer-artist-scope | path-a-direct | fail | 16 | 0 | artist:1, designer:1 | — | $0.113 | 91.5% | 124s |
| s3-designer-artist-scope | path-a-direct | pass | 17 | 0 | artist:1, designer:1 | — | $0.127 | 91.9% | 105s |
| s3-designer-artist-scope | path-a-direct | pass | 13 | 0 | artist:1, designer:1 | — | $0.102 | 90.0% | 97s |
