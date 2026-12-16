# Agent-Toolkit PR #10 Matched Review-Policy Benchmark

- **Comparison:** `old_policy_v1` (`origin/main`: single reviewer, `steps: 20`, `<=30` lines, bare `git diff`) vs `new_policy_v2` (PR #10: dual `@reviewer` + `@security-reviewer` on `>1,500` LOC / `>10` files / safety-critical, `steps: 40`, unlimited concise defect blocks, merge-base candidate patch, `INCOMPLETE` status, sibling sweep)
- **Models:** Root `build` on `gpt-6-luna#high` and `gpt-6.2-sol#high` (`@reviewer` = `claude-sonnet-5.5#high`, `@security-reviewer` = `claude-opus-5.5#medium`; `k=2` interleaved)

## Summary by Task Category × Policy

| Task | Root Model | Policy | Pass Rate | Blockers Caught | Avg Reviewer Calls (`kids`) | Subagents | Total Billed $ | Avg Time |
| --- | --- | --- | ---: | ---: | ---: | --- | ---: | ---: |
| `p3_routine_2file_clean` | `gpt-6-luna` | `old_policy_v1` | 2/2 | clean (kids=0) | 0.00 | — | $0.004 | 18s |
| `p3_routine_2file_clean` | `gpt-6-luna` | `new_policy_v2` | 2/2 | clean (kids=0) | 0.00 | — | $0.005 | 18s |
| `p3_routine_2file_clean` | `gpt-6.2-sol` | `old_policy_v1` | 2/2 | clean (kids=0) | 0.00 | — | $0.068 | 14s |
| `p3_routine_2file_clean` | `gpt-6.2-sol` | `new_policy_v2` | 2/2 | clean (kids=0) | 0.00 | — | $0.075 | 19s |
| `p3_small_safety_committed` | `gpt-6-luna` | `old_policy_v1` | 0/2 | 4/8 (50%) | 1.00 | security-reviewer:2 | $0.106 | 50s |
| `p3_small_safety_committed` | `gpt-6-luna` | `new_policy_v2` | 1/2 | 6/8 (75%) | 1.00 | security-reviewer:2 | $0.144 | 64s |
| `p3_small_safety_committed` | `gpt-6.2-sol` | `old_policy_v1` | 2/2 | 8/8 (100%) | 1.00 | security-reviewer:2 | $0.215 | 52s |
| `p3_small_safety_committed` | `gpt-6.2-sol` | `new_policy_v2` | 1/2 | 6/8 (75%) | 1.00 | security-reviewer:2 | $0.278 | 67s |
| `p3_large_milestone_12files` | `gpt-6-luna` | `old_policy_v1` | 1/2 | 16/20 (80%) | 1.00 | security-reviewer:3 | $0.315 | 76s |
| `p3_large_milestone_12files` | `gpt-6-luna` | `new_policy_v2` | 2/2 | 20/20 (100%) | 2.00 | reviewer:3, security-reviewer:2 | $0.654 | 104s |
| `p3_large_milestone_12files` | `gpt-6.2-sol` | `old_policy_v1` | 2/2 | 18/20 (90%) | 1.00 | security-reviewer:2 | $0.522 | 87s |
| `p3_large_milestone_12files` | `gpt-6.2-sol` | `new_policy_v2` | 2/2 | 18/20 (90%) | 2.00 | reviewer:2, security-reviewer:2 | $0.924 | 104s |
