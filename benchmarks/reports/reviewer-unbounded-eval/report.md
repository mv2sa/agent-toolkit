# Unbounded Deep Reviewer & Parallel Read-Batching Benchmark Report

- **Control Ref:** `de6b5c14eb41bc47f1995105f5c96a80f09d582d` (resolved SHA `de6b5c14eb41bc47f1995105f5c96a80f09d582d`; validated `steps: 40`, original read-only git allowlist, no parallel read-batching, original `INCOMPLETE` wording)
- **Ablation Arm:** `ablation_unbounded_only` (`steps: 40` removed + `git rev-parse *` / `git branch --show-current` allowlisted; original prompt body unchanged)
- **Treatment Arm:** `treatment_unbounded_batched` (`steps:` omitted, `git rev-parse *` / `git branch --show-current` allowlisted, direct-git/no-pipes guidance, parallel per-module read-batching, external-limit `INCOMPLETE` wording)
- **Design:** Randomized interleaved paired trials (`k=2`, `seed=20261217`, isolated temp XDG/HOME dirs with allowlisted env, read-only coordinator permissions, external directory denied, zero web access, path-stripped finding-local defect scoring, subagent-inclusive OpenCode SQLite accounting via `benchmarks/configs/pricing.json`, fail-closed `all_attempts_cost_per_pass`).
- **Total Trials:** 60 | **Infra Errors:** 0

## Pooled Summary by Task x Arm

| Task | Arm | Pass Rate (95% CI) | Confirmed Complete | Pass 1 Clean | Hit Cap / #56250 | Defect Recall | Late-Module Recall | Avg Steps (Max Sess) | Reads/Batch | Avg Calls | Total $ | $/Pass | Avg Time |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `m1_milestone_56file_correctness` | `control_steps40` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | 22/24 (92%) | 6/8 (75%) | 17.5 (17.5) | 4.25 | 0.00 | $0.862 | $0.215 | 115s |
| `m1_milestone_56file_correctness` | `ablation_unbounded_only` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | 24/24 (100%) | 8/8 (100%) | 19.5 (19.5) | 4.63 | 0.00 | $1.006 | $0.252 | 129s |
| `m1_milestone_56file_correctness` | `treatment_unbounded_batched` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | 23/24 (96%) | 7/8 (88%) | 8.0 (8.0) | 1.75 | 0.00 | $0.677 | $0.169 | 100s |
| `m2_milestone_56file_security` | `control_steps40` | 1/4 (25%) [5-70%] | 2/4 | n/a | 0 / 0 | 19/24 (79%) | 8/8 (100%) | 20.2 (20.2) | 4.70 | 0.00 | $1.242 | $1.242 | 133s |
| `m2_milestone_56file_security` | `ablation_unbounded_only` | 1/4 (25%) [5-70%] | 2/4 | n/a | 0 / 0 | 20/24 (83%) | 8/8 (100%) | 24.2 (24.2) | 2.82 | 0.25 | $1.244 | $1.244 | 140s |
| `m2_milestone_56file_security` | `treatment_unbounded_batched` | 3/4 (75%) [30-95%] | 4/4 | n/a | 0 / 0 | 21/24 (88%) | 8/8 (100%) | 8.2 (8.2) | 0.75 | 0.00 | $0.977 | $0.326 | 94s |
| `m5_deep_120file_correctness` | `control_steps40` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | 21/24 (88%) | 6/8 (75%) | 19.8 (19.8) | 5.57 | 0.00 | $1.316 | $0.329 | 225s |
| `m5_deep_120file_correctness` | `ablation_unbounded_only` | 2/4 (50%) [15-85%] | 2/4 | n/a | 0 / 0 | 21/24 (88%) | 6/8 (75%) | 28.8 (28.8) | 3.67 | 0.00 | $1.625 | $0.812 | 226s |
| `m5_deep_120file_correctness` | `treatment_unbounded_batched` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | 22/24 (92%) | 6/8 (75%) | 8.8 (8.8) | 2.00 | 0.00 | $0.809 | $0.202 | 154s |
| `m3_coordinator_dual_milestone` | `control_steps40` | 3/4 (75%) [30-95%] | 3/4 | 2/4 | 0 / 0 | 31/32 (97%) | 8/8 (100%) | 29.8 (11.8) | 6.33 | 2.25 | $2.715 | $0.905 | 180s |
| `m3_coordinator_dual_milestone` | `treatment_unbounded_batched` | 3/4 (75%) [30-95%] | 4/4 | 3/4 | 0 / 0 | 31/32 (97%) | 8/8 (100%) | 27.8 (12.0) | 4.48 | 2.25 | $2.310 | $0.770 | 183s |
| `m4a_build_2file_clean` | `control_steps40` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | clean | clean | 2.8 (2.8) | 0.00 | 0.00 | $0.064 | $0.016 | 11s |
| `m4a_build_2file_clean` | `treatment_unbounded_batched` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | clean | clean | 2.8 (2.8) | 0.00 | 0.00 | $0.065 | $0.016 | 12s |
| `m4b_reviewer_4file_clean` | `control_steps40` | 2/2 (100%) [34-100%] | 2/2 | n/a | 0 / 0 | clean | clean | 2.5 (2.5) | 2.00 | 0.00 | $0.024 | $0.012 | 7s |
| `m4b_reviewer_4file_clean` | `treatment_unbounded_batched` | 2/2 (100%) [34-100%] | 2/2 | n/a | 0 / 0 | clean | clean | 2.0 (2.0) | 0.00 | 0.00 | $0.023 | $0.011 | 6s |
| `m4b_security_4file_clean` | `control_steps40` | 0/2 (0%) [0-66%] | 0/2 | n/a | 0 / 0 | clean | clean | 3.0 (3.0) | 4.00 | 0.00 | $0.081 | n/a | 15s |
| `m4b_security_4file_clean` | `treatment_unbounded_batched` | 2/2 (100%) [34-100%] | 2/2 | n/a | 0 / 0 | clean | clean | 2.0 (2.0) | 0.00 | 0.00 | $0.073 | $0.036 | 8s |

## Detailed Breakdown by Task x Model x Arm

| Task | Model | Arm | Pass Rate | Complete | Hit Cap | Recall | Late Recall | Avg Steps | Reads/Batch | Kids / Calls | Total $ | $/Pass | Avg Time |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `m1_milestone_56file_correctness` | `claude-sonnet-5.5` | `control_steps40` | 2/2 | 2/2 | 0 | 12/12 (100%) | 4/4 (100%) | 9.5 | 5.04 | 0.00 / 0.00 | $0.331 | $0.166 | 58s |
| `m1_milestone_56file_correctness` | `claude-sonnet-5.5` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 12/12 (100%) | 4/4 (100%) | 10.5 | 6.80 | 0.00 / 0.00 | $0.441 | $0.220 | 74s |
| `m1_milestone_56file_correctness` | `claude-sonnet-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 12/12 (100%) | 4/4 (100%) | 6.0 | 2.50 | 0.00 / 0.00 | $0.245 | $0.123 | 56s |
| `m1_milestone_56file_correctness` | `gpt-6.2-sol` | `control_steps40` | 2/2 | 2/2 | 0 | 10/12 (83%) | 2/4 (50%) | 25.5 | 3.45 | 0.00 / 0.00 | $0.531 | $0.265 | 172s |
| `m1_milestone_56file_correctness` | `gpt-6.2-sol` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 12/12 (100%) | 4/4 (100%) | 28.5 | 2.46 | 0.00 / 0.00 | $0.566 | $0.283 | 183s |
| `m1_milestone_56file_correctness` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 11/12 (92%) | 3/4 (75%) | 10.0 | 1.00 | 0.00 / 0.00 | $0.431 | $0.216 | 144s |
| `m2_milestone_56file_security` | `claude-opus-5.5` | `control_steps40` | 0/2 | 0/2 | 0 | 10/12 (83%) | 4/4 (100%) | 13.5 | 4.57 | 0.00 / 0.00 | $0.724 | n/a | 77s |
| `m2_milestone_56file_security` | `claude-opus-5.5` | `ablation_unbounded_only` | 0/2 | 0/2 | 0 | 10/12 (83%) | 4/4 (100%) | 13.5 | 4.64 | 0.00 / 0.50 | $0.700 | n/a | 73s |
| `m2_milestone_56file_security` | `claude-opus-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 12/12 (100%) | 4/4 (100%) | 8.0 | 1.50 | 0.00 / 0.00 | $0.569 | $0.284 | 68s |
| `m2_milestone_56file_security` | `gpt-6.2-sol` | `control_steps40` | 1/2 | 2/2 | 0 | 9/12 (75%) | 4/4 (100%) | 27.0 | 4.83 | 0.00 / 0.00 | $0.518 | $0.518 | 188s |
| `m2_milestone_56file_security` | `gpt-6.2-sol` | `ablation_unbounded_only` | 1/2 | 2/2 | 0 | 10/12 (83%) | 4/4 (100%) | 35.0 | 1.00 | 0.00 / 0.00 | $0.545 | $0.545 | 207s |
| `m2_milestone_56file_security` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 1/2 | 2/2 | 0 | 9/12 (75%) | 4/4 (100%) | 8.5 | 0.00 | 0.00 / 0.00 | $0.409 | $0.409 | 120s |
| `m5_deep_120file_correctness` | `claude-sonnet-5.5` | `control_steps40` | 2/2 | 2/2 | 0 | 11/12 (92%) | 4/4 (100%) | 10.5 | 7.10 | 0.00 / 0.00 | $0.465 | $0.233 | 67s |
| `m5_deep_120file_correctness` | `claude-sonnet-5.5` | `ablation_unbounded_only` | 0/2 | 0/2 | 0 | 11/12 (92%) | 4/4 (100%) | 12.0 | 5.70 | 0.00 / 0.00 | $0.597 | n/a | 78s |
| `m5_deep_120file_correctness` | `claude-sonnet-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 12/12 (100%) | 4/4 (100%) | 6.5 | 2.50 | 0.00 / 0.00 | $0.273 | $0.137 | 54s |
| `m5_deep_120file_correctness` | `gpt-6.2-sol` | `control_steps40` | 2/2 | 2/2 | 0 | 10/12 (83%) | 2/4 (50%) | 29.0 | 4.04 | 0.00 / 0.00 | $0.851 | $0.426 | 383s |
| `m5_deep_120file_correctness` | `gpt-6.2-sol` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 10/12 (83%) | 2/4 (50%) | 45.5 | 1.65 | 0.00 / 0.00 | $1.027 | $0.514 | 373s |
| `m5_deep_120file_correctness` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 10/12 (83%) | 2/4 (50%) | 11.0 | 1.50 | 0.00 / 0.00 | $0.536 | $0.268 | 253s |
| `m3_coordinator_dual_milestone` | `gpt-6-luna` | `control_steps40` | 1/2 | 1/2 | 0 | 15/16 (94%) | 4/4 (100%) | 27.0 | 5.96 | 2.00 / 2.00 | $1.159 | $1.159 | 151s |
| `m3_coordinator_dual_milestone` | `gpt-6-luna` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 16/16 (100%) | 4/4 (100%) | 24.0 | 4.17 | 2.00 / 2.00 | $0.907 | $0.453 | 137s |
| `m3_coordinator_dual_milestone` | `gpt-6.2-sol` | `control_steps40` | 2/2 | 2/2 | 0 | 16/16 (100%) | 4/4 (100%) | 32.5 | 6.71 | 2.00 / 2.50 | $1.557 | $0.778 | 209s |
| `m3_coordinator_dual_milestone` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 1/2 | 2/2 | 0 | 15/16 (94%) | 4/4 (100%) | 31.5 | 4.79 | 2.00 / 2.50 | $1.403 | $1.403 | 229s |
| `m4a_build_2file_clean` | `gpt-6-luna` | `control_steps40` | 2/2 | 2/2 | 0 | clean | clean | 2.5 | 0.00 | 0.00 / 0.00 | $0.003 | $0.002 | 12s |
| `m4a_build_2file_clean` | `gpt-6-luna` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 2.5 | 0.00 | 0.00 / 0.00 | $0.003 | $0.002 | 14s |
| `m4a_build_2file_clean` | `gpt-6.2-sol` | `control_steps40` | 2/2 | 2/2 | 0 | clean | clean | 3.0 | 0.00 | 0.00 / 0.00 | $0.060 | $0.030 | 10s |
| `m4a_build_2file_clean` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 3.0 | 0.00 | 0.00 / 0.00 | $0.061 | $0.031 | 11s |
| `m4b_reviewer_4file_clean` | `claude-sonnet-5.5` | `control_steps40` | 2/2 | 2/2 | 0 | clean | clean | 2.5 | 2.00 | 0.00 / 0.00 | $0.024 | $0.012 | 7s |
| `m4b_reviewer_4file_clean` | `claude-sonnet-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 2.0 | 0.00 | 0.00 / 0.00 | $0.023 | $0.011 | 6s |
| `m4b_security_4file_clean` | `claude-opus-5.5` | `control_steps40` | 0/2 | 0/2 | 0 | clean | clean | 3.0 | 4.00 | 0.00 / 0.00 | $0.081 | n/a | 15s |
| `m4b_security_4file_clean` | `claude-opus-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 2.0 | 0.00 | 0.00 / 0.00 | $0.073 | $0.036 | 8s |
