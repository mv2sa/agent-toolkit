# Unbounded Deep Reviewer & Parallel Read-Batching Benchmark Report

- **Control Ref:** `de6b5c14eb41bc47f1995105f5c96a80f09d582d` (resolved SHA `de6b5c14eb41bc47f1995105f5c96a80f09d582d`; validated `steps: 40`, original read-only git allowlist, no parallel read-batching, original `INCOMPLETE` wording)
- **Ablation Arm:** `ablation_unbounded_only` (`steps: 40` removed + `git rev-parse *` / `git branch --show-current` allowlisted; original prompt body unchanged)
- **Treatment Arm:** `treatment_unbounded_batched` (`steps:` omitted, `git rev-parse *` / `git branch --show-current` allowlisted, direct-git/no-pipes guidance, parallel per-module read-batching, external-limit `INCOMPLETE` wording)
- **Design:** Randomized interleaved paired trials (`k=2`, `seed=20261217`, isolated temp XDG/HOME dirs with allowlisted env, read-only coordinator permissions, external directory denied, zero web access, path-stripped finding-local defect scoring, subagent-inclusive OpenCode SQLite accounting via `benchmarks/configs/pricing.json`, fail-closed `all_attempts_cost_per_pass`).
- **Total Trials:** 60 | **Infra Errors:** 0

## Pooled Summary by Task x Arm

| Task | Arm | Pass Rate (95% CI) | Confirmed Complete | Pass 1 Clean | Hit Cap / #56250 | Defect Recall | Late-Module Recall | Avg Steps (Max Sess) | Reads/Batch | Avg Calls | Total $ | $/Pass | Avg Time |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `m1_milestone_56file_correctness` | `control_steps40` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | 22/24 (92%) | 6/8 (75%) | 18.8 (18.8) | 4.55 | 0.00 | $0.889 | $0.222 | 131s |
| `m1_milestone_56file_correctness` | `ablation_unbounded_only` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | 22/24 (92%) | 7/8 (88%) | 20.2 (20.2) | 4.62 | 0.00 | $0.956 | $0.239 | 120s |
| `m1_milestone_56file_correctness` | `treatment_unbounded_batched` | 3/4 (75%) [30-95%] | 4/4 | n/a | 0 / 0 | 20/24 (83%) | 6/8 (75%) | 8.5 (8.5) | 3.62 | 0.00 | $0.714 | $0.238 | 103s |
| `m2_milestone_56file_security` | `control_steps40` | 1/4 (25%) [5-70%] | 2/4 | n/a | 0 / 0 | 20/24 (83%) | 8/8 (100%) | 22.8 (22.8) | 5.63 | 0.25 | $1.320 | $1.320 | 148s |
| `m2_milestone_56file_security` | `ablation_unbounded_only` | 2/4 (50%) [15-85%] | 2/4 | n/a | 0 / 0 | 22/24 (92%) | 8/8 (100%) | 22.5 (22.5) | 2.45 | 0.00 | $1.213 | $0.607 | 128s |
| `m2_milestone_56file_security` | `treatment_unbounded_batched` | 3/4 (75%) [30-95%] | 4/4 | n/a | 0 / 0 | 21/24 (88%) | 8/8 (100%) | 8.5 (8.5) | 1.67 | 0.00 | $0.885 | $0.295 | 99s |
| `m5_deep_120file_correctness` | `control_steps40` | 3/4 (75%) [30-95%] | 3/4 | n/a | 0 / 0 | 21/24 (88%) | 6/8 (75%) | 20.8 (20.8) | 4.77 | 0.00 | $1.161 | $0.387 | 157s |
| `m5_deep_120file_correctness` | `ablation_unbounded_only` | 3/4 (75%) [30-95%] | 3/4 | n/a | 0 / 0 | 22/24 (92%) | 7/8 (88%) | 25.0 (25.0) | 4.98 | 0.50 | $1.385 | $0.462 | 197s |
| `m5_deep_120file_correctness` | `treatment_unbounded_batched` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | 21/24 (88%) | 6/8 (75%) | 13.0 (13.0) | 2.75 | 0.25 | $1.297 | $0.324 | 194s |
| `m3_coordinator_dual_milestone` | `control_steps40` | 2/4 (50%) [15-85%] | 4/4 | 1/4 | 0 / 0 | 28/32 (88%) | 8/8 (100%) | 36.5 (15.5) | 6.28 | 3.00 | $3.278 | $1.639 | 206s |
| `m3_coordinator_dual_milestone` | `treatment_unbounded_batched` | 3/4 (75%) [30-95%] | 4/4 | 3/4 | 0 / 0 | 29/32 (91%) | 8/8 (100%) | 27.8 (11.8) | 2.71 | 2.25 | $2.403 | $0.801 | 163s |
| `m4a_build_2file_clean` | `control_steps40` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | clean | clean | 3.2 (3.2) | 0.50 | 0.00 | $0.065 | $0.016 | 13s |
| `m4a_build_2file_clean` | `treatment_unbounded_batched` | 4/4 (100%) [51-100%] | 4/4 | n/a | 0 / 0 | clean | clean | 3.0 (3.0) | 0.00 | 0.00 | $0.065 | $0.016 | 13s |
| `m4b_reviewer_4file_clean` | `control_steps40` | 2/2 (100%) [34-100%] | 2/2 | n/a | 0 / 0 | clean | clean | 2.0 (2.0) | 0.00 | 0.00 | $0.019 | $0.010 | 5s |
| `m4b_reviewer_4file_clean` | `treatment_unbounded_batched` | 2/2 (100%) [34-100%] | 2/2 | n/a | 0 / 0 | clean | clean | 2.0 (2.0) | 0.00 | 0.00 | $0.023 | $0.012 | 9s |
| `m4b_security_4file_clean` | `control_steps40` | 0/2 (0%) [0-66%] | 0/2 | n/a | 0 / 0 | clean | clean | 3.0 (3.0) | 4.00 | 0.00 | $0.084 | n/a | 15s |
| `m4b_security_4file_clean` | `treatment_unbounded_batched` | 2/2 (100%) [34-100%] | 2/2 | n/a | 0 / 0 | clean | clean | 2.0 (2.0) | 0.00 | 0.00 | $0.071 | $0.035 | 8s |

## Detailed Breakdown by Task x Model x Arm

| Task | Model | Arm | Pass Rate | Complete | Hit Cap | Recall | Late Recall | Avg Steps | Reads/Batch | Kids / Calls | Total $ | $/Pass | Avg Time |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `m1_milestone_56file_correctness` | `claude-sonnet-5.5` | `control_steps40` | 2/2 | 2/2 | 0 | 12/12 (100%) | 4/4 (100%) | 10.0 | 5.33 | 0.00 / 0.00 | $0.324 | $0.162 | 58s |
| `m1_milestone_56file_correctness` | `claude-sonnet-5.5` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 11/12 (92%) | 4/4 (100%) | 10.5 | 7.25 | 0.00 / 0.00 | $0.380 | $0.190 | 68s |
| `m1_milestone_56file_correctness` | `claude-sonnet-5.5` | `treatment_unbounded_batched` | 1/2 | 2/2 | 0 | 10/12 (83%) | 4/4 (100%) | 6.5 | 2.50 | 0.00 / 0.00 | $0.235 | $0.235 | 49s |
| `m1_milestone_56file_correctness` | `gpt-6.2-sol` | `control_steps40` | 2/2 | 2/2 | 0 | 10/12 (83%) | 2/4 (50%) | 27.5 | 3.77 | 0.00 / 0.00 | $0.566 | $0.283 | 204s |
| `m1_milestone_56file_correctness` | `gpt-6.2-sol` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 11/12 (92%) | 3/4 (75%) | 30.0 | 2.00 | 0.00 / 0.00 | $0.576 | $0.288 | 172s |
| `m1_milestone_56file_correctness` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 10/12 (83%) | 2/4 (50%) | 10.5 | 4.75 | 0.00 / 0.00 | $0.478 | $0.239 | 157s |
| `m2_milestone_56file_security` | `claude-opus-5.5` | `control_steps40` | 0/2 | 0/2 | 0 | 11/12 (92%) | 4/4 (100%) | 12.0 | 5.38 | 0.00 / 0.50 | $0.732 | n/a | 84s |
| `m2_milestone_56file_security` | `claude-opus-5.5` | `ablation_unbounded_only` | 0/2 | 0/2 | 0 | 11/12 (92%) | 4/4 (100%) | 14.5 | 3.91 | 0.00 / 0.00 | $0.709 | n/a | 71s |
| `m2_milestone_56file_security` | `claude-opus-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 12/12 (100%) | 4/4 (100%) | 7.5 | 3.33 | 0.00 / 0.00 | $0.451 | $0.226 | 55s |
| `m2_milestone_56file_security` | `gpt-6.2-sol` | `control_steps40` | 1/2 | 2/2 | 0 | 9/12 (75%) | 4/4 (100%) | 33.5 | 5.87 | 0.00 / 0.00 | $0.589 | $0.589 | 213s |
| `m2_milestone_56file_security` | `gpt-6.2-sol` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 11/12 (92%) | 4/4 (100%) | 30.5 | 1.00 | 0.00 / 0.00 | $0.504 | $0.252 | 184s |
| `m2_milestone_56file_security` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 1/2 | 2/2 | 0 | 9/12 (75%) | 4/4 (100%) | 9.5 | 0.00 | 0.00 / 0.00 | $0.434 | $0.434 | 143s |
| `m5_deep_120file_correctness` | `claude-sonnet-5.5` | `control_steps40` | 1/2 | 1/2 | 0 | 11/12 (92%) | 4/4 (100%) | 10.0 | 6.54 | 0.00 / 0.00 | $0.453 | $0.453 | 67s |
| `m5_deep_120file_correctness` | `claude-sonnet-5.5` | `ablation_unbounded_only` | 1/2 | 1/2 | 0 | 11/12 (92%) | 4/4 (100%) | 13.0 | 5.96 | 0.00 / 0.00 | $0.579 | $0.579 | 81s |
| `m5_deep_120file_correctness` | `claude-sonnet-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 11/12 (92%) | 4/4 (100%) | 7.5 | 2.25 | 0.00 / 0.00 | $0.292 | $0.146 | 58s |
| `m5_deep_120file_correctness` | `gpt-6.2-sol` | `control_steps40` | 2/2 | 2/2 | 0 | 10/12 (83%) | 2/4 (50%) | 31.5 | 3.00 | 0.00 / 0.00 | $0.708 | $0.354 | 247s |
| `m5_deep_120file_correctness` | `gpt-6.2-sol` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 11/12 (92%) | 3/4 (75%) | 37.0 | 4.00 | 0.00 / 1.00 | $0.806 | $0.403 | 312s |
| `m5_deep_120file_correctness` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 10/12 (83%) | 2/4 (50%) | 18.5 | 3.25 | 0.00 / 0.50 | $1.004 | $0.502 | 329s |
| `m3_coordinator_dual_milestone` | `gpt-6-luna` | `control_steps40` | 1/2 | 2/2 | 0 | 14/16 (88%) | 4/4 (100%) | 36.0 | 5.88 | 2.00 / 3.50 | $1.556 | $1.556 | 187s |
| `m3_coordinator_dual_milestone` | `gpt-6-luna` | `treatment_unbounded_batched` | 1/2 | 2/2 | 0 | 14/16 (88%) | 4/4 (100%) | 25.5 | 1.94 | 2.00 / 2.50 | $1.006 | $1.006 | 146s |
| `m3_coordinator_dual_milestone` | `gpt-6.2-sol` | `control_steps40` | 1/2 | 2/2 | 0 | 14/16 (88%) | 4/4 (100%) | 37.0 | 6.69 | 2.00 / 2.50 | $1.722 | $1.722 | 226s |
| `m3_coordinator_dual_milestone` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 15/16 (94%) | 4/4 (100%) | 30.0 | 3.49 | 2.00 / 2.00 | $1.397 | $0.698 | 180s |
| `m4a_build_2file_clean` | `gpt-6-luna` | `control_steps40` | 2/2 | 2/2 | 0 | clean | clean | 3.5 | 1.00 | 0.00 / 0.00 | $0.004 | $0.002 | 16s |
| `m4a_build_2file_clean` | `gpt-6-luna` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 3.0 | 0.00 | 0.00 / 0.00 | $0.004 | $0.002 | 15s |
| `m4a_build_2file_clean` | `gpt-6.2-sol` | `control_steps40` | 2/2 | 2/2 | 0 | clean | clean | 3.0 | 0.00 | 0.00 / 0.00 | $0.061 | $0.031 | 10s |
| `m4a_build_2file_clean` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 3.0 | 0.00 | 0.00 / 0.00 | $0.061 | $0.031 | 10s |
| `m4b_reviewer_4file_clean` | `claude-sonnet-5.5` | `control_steps40` | 2/2 | 2/2 | 0 | clean | clean | 2.0 | 0.00 | 0.00 / 0.00 | $0.019 | $0.010 | 5s |
| `m4b_reviewer_4file_clean` | `claude-sonnet-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 2.0 | 0.00 | 0.00 / 0.00 | $0.023 | $0.012 | 9s |
| `m4b_security_4file_clean` | `claude-opus-5.5` | `control_steps40` | 0/2 | 0/2 | 0 | clean | clean | 3.0 | 4.00 | 0.00 / 0.00 | $0.084 | n/a | 15s |
| `m4b_security_4file_clean` | `claude-opus-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 2.0 | 0.00 | 0.00 / 0.00 | $0.071 | $0.035 | 8s |
