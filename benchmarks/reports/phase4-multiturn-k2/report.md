# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| path-a-core-skills | 7/8 (87.5%) [53-98%] | 0 | $12.538 | $1.791 | 79.5 | 4.25 | 93.5% (92.8%) | 0 | 734s |
| path-a-delegated | 8/8 (100.0%) [68-100%] | 0 | $11.418 | $1.427 | 74.6 | 4.62 | 92.8% (92.5%) | 0 | 660s |
| path-a-direct | 7/8 (87.5%) [53-98%] | 0 | $7.636 | $1.091 | 41.0 | 0.00 | 93.8% (93.1%) | 0 | 685s |
| stock-sol | 7/8 (87.5%) [53-98%] | 0 | $7.806 | $1.115 | 42.0 | 0.00 | 94.0% (93.3%) | 0 | 665s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| b1-monorepo-pivot | path-a-core-skills | fail | 61 | 4 | security-reviewer:4 | — | $1.129 | 91.9% | 578s |
| b1-monorepo-pivot | path-a-core-skills | pass | 62 | 4 | security-reviewer:4 | — | $1.176 | 91.8% | 601s |
| b1-monorepo-pivot | path-a-delegated | pass | 63 | 4 | security-reviewer:4 | — | $1.130 | 92.6% | 601s |
| b1-monorepo-pivot | path-a-delegated | pass | 62 | 4 | security-reviewer:4 | — | $1.120 | 92.2% | 600s |
| b1-monorepo-pivot | path-a-direct | pass | 37 | 0 | security-reviewer:4 | — | $0.817 | 92.3% | 578s |
| b1-monorepo-pivot | path-a-direct | fail | 34 | 0 | security-reviewer:4 | — | $0.837 | 92.2% | 627s |
| b1-monorepo-pivot | stock-sol | pass | 41 | 0 | — | — | $0.844 | 93.6% | 633s |
| b1-monorepo-pivot | stock-sol | fail | 38 | 0 | — | — | $0.867 | 92.3% | 603s |
| b2-cross-cutting-migration | path-a-core-skills | pass | 68 | 4 | reviewer:4 | — | $0.732 | 91.1% | 354s |
| b2-cross-cutting-migration | path-a-core-skills | pass | 57 | 3 | reviewer:3 | — | $0.620 | 92.0% | 336s |
| b2-cross-cutting-migration | path-a-delegated | pass | 66 | 4 | reviewer:4 | — | $0.750 | 91.0% | 345s |
| b2-cross-cutting-migration | path-a-delegated | pass | 71 | 4 | reviewer:4 | — | $0.741 | 91.5% | 356s |
| b2-cross-cutting-migration | path-a-direct | pass | 29 | 0 | reviewer:3 | — | $0.470 | 90.9% | 294s |
| b2-cross-cutting-migration | path-a-direct | pass | 30 | 0 | reviewer:3 | — | $0.419 | 91.9% | 260s |
| b2-cross-cutting-migration | stock-sol | pass | 29 | 0 | — | — | $0.436 | 91.2% | 288s |
| b2-cross-cutting-migration | stock-sol | pass | 32 | 0 | — | — | $0.449 | 91.6% | 275s |
| b3-bug-hunt-hardening | path-a-core-skills | pass | 67 | 4 | security-reviewer:4 | — | $1.326 | 92.6% | 602s |
| b3-bug-hunt-hardening | path-a-core-skills | pass | 85 | 4 | security-reviewer:4 | — | $1.701 | 94.0% | 828s |
| b3-bug-hunt-hardening | path-a-delegated | pass | 66 | 4 | security-reviewer:4 | — | $1.285 | 92.7% | 629s |
| b3-bug-hunt-hardening | path-a-delegated | pass | 70 | 4 | security-reviewer:4 | — | $1.377 | 92.8% | 668s |
| b3-bug-hunt-hardening | path-a-direct | pass | 45 | 0 | security-reviewer:4 | — | $0.952 | 94.1% | 727s |
| b3-bug-hunt-hardening | path-a-direct | pass | 47 | 0 | security-reviewer:4 | — | $1.118 | 94.2% | 796s |
| b3-bug-hunt-hardening | stock-sol | pass | 44 | 0 | — | — | $1.080 | 93.7% | 773s |
| b3-bug-hunt-hardening | stock-sol | pass | 46 | 0 | — | — | $1.111 | 93.9% | 816s |
| b4-compaction-stress | path-a-core-skills | pass | 129 | 5 | explorer:1, reviewer:4, security-reviewer:1 | — | $3.304 | 94.8% | 1626s |
| b4-compaction-stress | path-a-core-skills | pass | 107 | 6 | architect:2, security-reviewer:4 | — | $2.550 | 93.9% | 947s |
| b4-compaction-stress | path-a-delegated | pass | 110 | 7 | architect:2, explorer:1, security-reviewer:4 | — | $2.668 | 93.8% | 1162s |
| b4-compaction-stress | path-a-delegated | pass | 89 | 6 | architect:2, security-reviewer:4 | — | $2.346 | 93.7% | 920s |
| b4-compaction-stress | path-a-direct | pass | 52 | 0 | architect:2, explorer:1, security-reviewer:4 | — | $1.502 | 94.7% | 1123s |
| b4-compaction-stress | path-a-direct | pass | 54 | 0 | architect:1, explorer:1, reviewer:1, security-reviewer:3 | — | $1.521 | 95.0% | 1074s |
| b4-compaction-stress | stock-sol | pass | 58 | 0 | — | — | $1.670 | 95.4% | 1001s |
| b4-compaction-stress | stock-sol | pass | 48 | 0 | — | — | $1.349 | 94.6% | 931s |
