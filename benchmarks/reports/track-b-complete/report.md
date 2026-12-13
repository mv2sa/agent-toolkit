# OpenCode V2 vs. OMOS Benchmark Report

## Summary by Arm

| Arm | Pass Rate | Infra | Avg $/Task | $/Pass | Avg Steps | Avg Children | Reuse % | Cache Hit | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| base-luna | 4/4 (100.0%) | 0 | $0.140 | $0.140 | 68.5 | 0.00 | — | 96.3% | 0 | 624s |
| base-sol | 4/4 (100.0%) | 0 | $1.027 | $1.027 | 51.8 | 0.00 | — | 95.2% | 0 | 554s |
| base-sol-agents | 3/3 (100.0%) | 0 | $0.918 | $0.918 | 51.0 | 0.00 | — | 94.3% | 0 | 571s |
| base-v2-lean-orch | 4/4 (100.0%) | 0 | $1.993 | $1.993 | 315.0 | 10.25 | 56% | 95.2% | 0 | 805s |
| omos-luna | 3/3 (100.0%) | 0 | $0.155 | $0.155 | 158.7 | 7.33 | 39% | 92.7% | 0 | 686s |
| omos-mixed | 4/4 (100.0%) | 0 | $1.609 | $1.609 | 168.2 | 6.50 | 49% | 94.5% | 0 | 596s |
| omos-sol-luna | 4/4 (100.0%) | 0 | $1.390 | $1.390 | 184.2 | 5.25 | 60% | 95.1% | 0 | 645s |

## Per-Task Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Cost ($) | Cache % | Time | Step Rewards |
| --- | --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- |
| b1-monorepo-pivot | base-luna | pass | 49 | 0 | — | $0.071 | 93.1% | 480s | 01-feature=P, 02-pivot=P, 03-concurrency=P, 04-review-harden=P |
| b1-monorepo-pivot | base-sol | pass | 43 | 0 | — | $0.846 | 92.8% | 505s | 01-feature=P, 02-pivot=P, 03-concurrency=P, 04-review-harden=P |
| b1-monorepo-pivot | base-sol-agents | pass | 43 | 0 | — | $0.934 | 92.8% | 541s | 01-feature=P, 02-pivot=P, 03-concurrency=P, 04-review-harden=P |
| b1-monorepo-pivot | base-v2-lean-orch | pass | 213 | 8 | fixer:9 | $1.284 | 93.8% | 627s | 01-feature=P, 02-pivot=P, 03-concurrency=P, 04-review-harden=P |
| b1-monorepo-pivot | omos-luna | pass | 155 | 8 | explorer:1, fixer:14 | $0.148 | 92.6% | 609s | 01-feature=P, 02-pivot=P, 03-concurrency=P, 04-review-harden=P |
| b1-monorepo-pivot | omos-mixed | pass | 191 | 9 | fixer:17 | $1.524 | 93.1% | 547s | 01-feature=P, 02-pivot=P, 03-concurrency=P, 04-review-harden=P |
| b1-monorepo-pivot | omos-sol-luna | pass | 149 | 4 | fixer:10 | $1.129 | 94.6% | 646s | 01-feature=P, 02-pivot=P, 03-concurrency=P, 04-review-harden=P |
| b2-cross-cutting-migration | base-luna | pass | 46 | 0 | — | $0.043 | 93.5% | 280s | 01-core-and-half=P, 02-remaining-services=P, 03-remove-legacy=P, 04-deadline-audit=P |
| b2-cross-cutting-migration | base-sol | pass | 31 | 0 | — | $0.483 | 91.6% | 265s | 01-core-and-half=P, 02-remaining-services=P, 03-remove-legacy=P, 04-deadline-audit=P |
| b2-cross-cutting-migration | base-sol-agents | pass | 32 | 0 | — | $0.463 | 91.1% | 262s | 01-core-and-half=P, 02-remaining-services=P, 03-remove-legacy=P, 04-deadline-audit=P |
| b2-cross-cutting-migration | base-v2-lean-orch | pass | 163 | 5 | explorer:2, fixer:11 | $0.695 | 94.3% | 348s | 01-core-and-half=P, 02-remaining-services=P, 03-remove-legacy=P, 04-deadline-audit=P |
| b2-cross-cutting-migration | omos-luna | pass | 120 | 6 | explorer:1, fixer:6 | $0.107 | 91.8% | 427s | 01-core-and-half=P, 02-remaining-services=P, 03-remove-legacy=P, 04-deadline-audit=P |
| b2-cross-cutting-migration | omos-mixed | pass | 63 | 2 | fixer:4 | $0.568 | 92.9% | 227s | 01-core-and-half=P, 02-remaining-services=P, 03-remove-legacy=P, 04-deadline-audit=P |
| b2-cross-cutting-migration | omos-sol-luna | pass | 75 | 2 | fixer:5 | $0.514 | 92.0% | 227s | 01-core-and-half=P, 02-remaining-services=P, 03-remove-legacy=P, 04-deadline-audit=P |
| b3-bug-hunt-hardening | base-luna | pass | 80 | 0 | — | $0.138 | 94.2% | 791s | 01-diagnose-fix=P, 02-audit-replay=P, 03-adversarial-hardening=P, 04-review-polish=P |
| b3-bug-hunt-hardening | base-sol | pass | 69 | 0 | — | $1.228 | 95.9% | 763s | 01-diagnose-fix=P, 02-audit-replay=P, 03-adversarial-hardening=P, 04-review-polish=P |
| b3-bug-hunt-hardening | base-sol-agents | pass | 78 | 0 | — | $1.356 | 95.7% | 910s | 01-diagnose-fix=P, 02-audit-replay=P, 03-adversarial-hardening=P, 04-review-polish=P |
| b3-bug-hunt-hardening | base-v2-lean-orch | pass | 384 | 12 | explorer:1, fixer:27, oracle:3 | $2.174 | 95.7% | 880s | 01-diagnose-fix=P, 02-audit-replay=P, 03-adversarial-hardening=P, 04-review-polish=P |
| b3-bug-hunt-hardening | omos-luna | pass | 201 | 8 | explorer:4, fixer:10 | $0.212 | 93.2% | 1024s | 01-diagnose-fix=P, 02-audit-replay=P, 03-adversarial-hardening=P, 04-review-polish=P |
| b3-bug-hunt-hardening | omos-mixed | pass | 149 | 6 | fixer:9 | $1.456 | 93.3% | 652s | 01-diagnose-fix=P, 02-audit-replay=P, 03-adversarial-hardening=P, 04-review-polish=P |
| b3-bug-hunt-hardening | omos-sol-luna | pass | 178 | 7 | explorer:1, fixer:12 | $1.316 | 93.8% | 648s | 01-diagnose-fix=P, 02-audit-replay=P, 03-adversarial-hardening=P, 04-review-polish=P |
| b4-compaction-stress | base-luna | pass | 99 | 0 | — | $0.308 | 97.5% | 944s | 01-forensics-and-fixes=P, 02-multicurrency-v2=P, 03-saga-wal-recovery=P, 04-perf-and-adversarial-audit=P |
| b4-compaction-stress | base-sol | pass | 64 | 0 | — | $1.551 | 96.0% | 682s | 01-forensics-and-fixes=P, 02-multicurrency-v2=P, 03-saga-wal-recovery=P, 04-perf-and-adversarial-audit=P |
| b4-compaction-stress | base-v2-lean-orch | pass | 500 | 16 | explorer:1, fixer:36, oracle:3 | $3.818 | 95.4% | 1366s | 01-forensics-and-fixes=P, 02-multicurrency-v2=P, 03-saga-wal-recovery=P, 04-perf-and-adversarial-audit=P |
| b4-compaction-stress | omos-mixed | pass | 270 | 9 | fixer:21 | $2.890 | 95.6% | 958s | 01-forensics-and-fixes=P, 02-multicurrency-v2=P, 03-saga-wal-recovery=P, 04-perf-and-adversarial-audit=P |
| b4-compaction-stress | omos-sol-luna | pass | 335 | 8 | fixer:24 | $2.601 | 95.8% | 1059s | 01-forensics-and-fixes=P, 02-multicurrency-v2=P, 03-saga-wal-recovery=P, 04-perf-and-adversarial-audit=P |
