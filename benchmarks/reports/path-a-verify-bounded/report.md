# OpenCode V2 vs. OMOS Benchmark Report

## Summary by Arm

| Arm | Pass Rate | Infra | Avg $/Task | $/Pass | Avg Steps | Avg Children | Reuse % | Cache Hit | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| base-v2-autonomous-bounded | 1/1 (100.0%) | 0 | $1.532 | $1.532 | 86.0 | 4.00 | 0% | 94.0% | 0 | 639s |

## Per-Task Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Cost ($) | Cache % | Time | Step Rewards |
| --- | --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- |
| b3-bug-hunt-hardening | base-v2-autonomous-bounded | pass | 86 | 4 | security-reviewer:4 | $1.532 | 94.0% | 639s | 01-diagnose-fix=P, 02-audit-replay=P, 03-adversarial-hardening=P, 04-review-polish=P |
