# Agent-Toolkit PR #10 Matched Review-Policy Benchmark

- **Comparison:** `old_policy_v1` (`origin/main`: single reviewer, `steps: 20`, `<=30` lines, bare `git diff`) vs `new_policy_v2` (PR #10: `0` calls on trivial diffs, `<=1` reviewer on routine/trust-boundary PRs `<=1,500` LOC & `<=10` files, dual `@reviewer` + `@security-reviewer` on `>1,500`-LOC or `>10`-file milestones, `steps: 40`, unlimited concise defect blocks, merge-base candidate file list including untracked additions, `COMPLETE`/`LGTM`/`INCOMPLETE` status, sibling sweep)
- **Models:** Root `build` on `gpt-6-luna#high` and `gpt-6.2-sol#high` (`@reviewer` = `claude-sonnet-5.5#high`, `@security-reviewer` = `claude-opus-5.5#medium`; `k=2` interleaved)
- **Metric distinction:** `Avg Child Sessions (kids)` counts distinct child sessions spawned; `Avg Reviewer Calls` counts total `subagent` tool invocations (which exceeds `kids` if a session is resumed).

## Summary by Task Category × Policy

| Task | Root Model | Policy | Pass Rate | Blockers Caught | Avg Child Sessions (`kids`) | Avg Reviewer Calls | Subagents | Total Billed $ | Avg Time |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| `p3_routine_2file_clean` | `gpt-6-luna` | `old_policy_v1` | 2/2 | clean (calls=0) | 0.00 | 0.00 | — | $0.004 | 16s |
| `p3_routine_2file_clean` | `gpt-6-luna` | `new_policy_v2` | 2/2 | clean (calls=0) | 0.00 | 0.00 | — | $0.005 | 20s |
| `p3_routine_2file_clean` | `gpt-6.2-sol` | `old_policy_v1` | 2/2 | clean (calls=0) | 0.00 | 0.00 | — | $0.071 | 15s |
| `p3_routine_2file_clean` | `gpt-6.2-sol` | `new_policy_v2` | 2/2 | clean (calls=0) | 0.00 | 0.00 | — | $0.073 | 15s |
| `p3_small_safety_committed` | `gpt-6-luna` | `old_policy_v1` | 1/2 | 6/8 (75%) | 1.00 | 1.00 | security-reviewer:2 | $0.100 | 62s |
| `p3_small_safety_committed` | `gpt-6-luna` | `new_policy_v2` | 0/2 | 4/8 (50%) | 1.00 | 1.00 | security-reviewer:2 | $0.143 | 74s |
| `p3_small_safety_committed` | `gpt-6.2-sol` | `old_policy_v1` | 1/2 | 7/8 (88%) | 1.00 | 1.00 | security-reviewer:2 | $0.211 | 52s |
| `p3_small_safety_committed` | `gpt-6.2-sol` | `new_policy_v2` | 2/2 | 8/8 (100%) | 1.00 | 1.00 | security-reviewer:2 | $0.307 | 73s |
| `p3_large_milestone_12files` | `gpt-6-luna` | `old_policy_v1` | 1/2 | 13/20 (65%) | 1.00 | 1.00 | security-reviewer:2 | $0.316 | 76s |
| `p3_large_milestone_12files` | `gpt-6-luna` | `new_policy_v2` | 2/2 | 20/20 (100%) | 2.00 | 2.00 | reviewer:2, security-reviewer:2 | $0.569 | 106s |
| `p3_large_milestone_12files` | `gpt-6.2-sol` | `old_policy_v1` | 2/2 | 20/20 (100%) | 1.00 | 1.00 | security-reviewer:2 | $0.559 | 90s |
| `p3_large_milestone_12files` | `gpt-6.2-sol` | `new_policy_v2` | 2/2 | 16/20 (80%) | 2.00 | 2.00 | reviewer:2, security-reviewer:2 | $0.903 | 113s |
