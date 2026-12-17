# Unbounded Deep Reviewer & Parallel Read-Batching Benchmark Report

- **Control Ref:** `de6b5c14eb41bc47f1995105f5c96a80f09d582d` (resolved SHA `de6b5c14eb41bc47f1995105f5c96a80f09d582d`; validated `steps: 40`, original read-only git allowlist, no parallel read-batching, original `INCOMPLETE` wording)
- **Ablation Arm:** `ablation_unbounded_only` (`steps: 40` removed + `git rev-parse *` / `git branch --show-current` allowlisted; original prompt body unchanged)
- **Treatment Arm:** `treatment_unbounded_batched` (`steps:` omitted, `git rev-parse *` / `git branch --show-current` allowlisted, direct-git/no-pipes guidance, parallel per-module read-batching, external-limit `INCOMPLETE` wording)
- **Design:** Randomized interleaved paired trials (`k=2`, `seed=20261217`, isolated temp XDG/HOME dirs with allowlisted env, read-only coordinator permissions, external directory denied, zero web access, path-stripped finding-local defect scoring, subagent-inclusive OpenCode SQLite accounting via `benchmarks/configs/pricing.json`, fail-closed `all_attempts_cost_per_pass`).
- **Total Trials:** 60 | **Infra Errors:** 0

## Pooled Summary by Task x Arm

| Task | Arm | Pass Rate (95% CI) | Confirmed Complete | Hit Cap / #56250 | Defect Recall | Late-Module Recall | Avg Steps (Max Sess) | Reads/Batch | Avg Calls | Total $ | $/Pass | Avg Time |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `m1_milestone_56file_correctness` | `control_steps40` | 3/4 (75%) [30-95%] | 3/4 | 1 / 0 | 21/24 (88%) | 8/8 (100%) | 21.2 (21.2) | 4.22 | 0.00 | $0.924 | $0.308 | 117s |
| `m1_milestone_56file_correctness` | `ablation_unbounded_only` | 4/4 (100%) [51-100%] | 4/4 | 0 / 0 | 21/24 (88%) | 8/8 (100%) | 15.5 (15.5) | 4.19 | 0.00 | $0.853 | $0.213 | 127s |
| `m1_milestone_56file_correctness` | `treatment_unbounded_batched` | 3/4 (75%) [30-95%] | 3/4 | 0 / 0 | 21/24 (88%) | 8/8 (100%) | 7.8 (7.8) | 1.62 | 0.00 | $0.707 | $0.236 | 102s |
| `m2_milestone_56file_security` | `control_steps40` | 0/4 (0%) [0-49%] | 2/4 | 0 / 0 | 19/24 (79%) | 8/8 (100%) | 19.2 (19.2) | 5.80 | 0.00 | $1.236 | n/a | 132s |
| `m2_milestone_56file_security` | `ablation_unbounded_only` | 0/4 (0%) [0-49%] | 2/4 | 0 / 0 | 20/24 (83%) | 8/8 (100%) | 18.5 (18.5) | 3.35 | 0.00 | $1.141 | n/a | 119s |
| `m2_milestone_56file_security` | `treatment_unbounded_batched` | 3/4 (75%) [30-95%] | 4/4 | 0 / 0 | 20/24 (83%) | 8/8 (100%) | 9.0 (9.0) | 1.25 | 0.00 | $0.825 | $0.275 | 85s |
| `m5_deep_120file_correctness` | `control_steps40` | 3/4 (75%) [30-95%] | 3/4 | 0 / 0 | 22/24 (92%) | 8/8 (100%) | 19.5 (19.5) | 5.08 | 0.00 | $1.248 | $0.416 | 184s |
| `m5_deep_120file_correctness` | `ablation_unbounded_only` | 4/4 (100%) [51-100%] | 4/4 | 0 / 0 | 21/24 (88%) | 8/8 (100%) | 23.5 (23.5) | 3.86 | 0.00 | $1.085 | $0.271 | 174s |
| `m5_deep_120file_correctness` | `treatment_unbounded_batched` | 4/4 (100%) [51-100%] | 4/4 | 0 / 0 | 21/24 (88%) | 8/8 (100%) | 10.5 (10.5) | 2.25 | 0.00 | $0.901 | $0.225 | 152s |
| `m3_coordinator_dual_milestone` | `control_steps40` | 1/4 (25%) [5-70%] | 3/4 | 0 / 0 | 31/32 (97%) | 8/8 (100%) | 33.5 (13.0) | 5.09 | 2.75 | $3.074 | $3.074 | 205s |
| `m3_coordinator_dual_milestone` | `treatment_unbounded_batched` | 3/4 (75%) [30-95%] | 4/4 | 0 / 0 | 31/32 (97%) | 8/8 (100%) | 26.5 (10.2) | 2.82 | 2.25 | $2.199 | $0.733 | 149s |
| `m4a_build_2file_clean` | `control_steps40` | 4/4 (100%) [51-100%] | 4/4 | 0 / 0 | clean | clean | 3.2 (3.2) | 0.00 | 0.00 | $0.063 | $0.016 | 13s |
| `m4a_build_2file_clean` | `treatment_unbounded_batched` | 4/4 (100%) [51-100%] | 4/4 | 0 / 0 | clean | clean | 3.5 (3.5) | 0.88 | 0.00 | $0.067 | $0.017 | 12s |
| `m4b_reviewer_4file_clean` | `control_steps40` | 2/2 (100%) [34-100%] | 2/2 | 0 / 0 | clean | clean | 2.0 (2.0) | 0.00 | 0.00 | $0.019 | $0.009 | 6s |
| `m4b_reviewer_4file_clean` | `treatment_unbounded_batched` | 2/2 (100%) [34-100%] | 2/2 | 0 / 0 | clean | clean | 2.0 (2.0) | 0.00 | 0.00 | $0.024 | $0.012 | 7s |
| `m4b_security_4file_clean` | `control_steps40` | 0/2 (0%) [0-66%] | 0/2 | 0 / 0 | clean | clean | 3.0 (3.0) | 4.00 | 0.00 | $0.089 | n/a | 17s |
| `m4b_security_4file_clean` | `treatment_unbounded_batched` | 2/2 (100%) [34-100%] | 2/2 | 0 / 0 | clean | clean | 2.0 (2.0) | 0.00 | 0.00 | $0.074 | $0.037 | 8s |

## Detailed Breakdown by Task x Model x Arm

| Task | Model | Arm | Pass Rate | Complete | Hit Cap | Recall | Late Recall | Avg Steps | Reads/Batch | Kids / Calls | Total $ | $/Pass | Avg Time |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `m1_milestone_56file_correctness` | `claude-sonnet-5.5` | `control_steps40` | 1/2 | 1/2 | 0 | 10/12 (83%) | 4/4 (100%) | 9.0 | 6.72 | 0.00 / 0.00 | $0.355 | $0.355 | 65s |
| `m1_milestone_56file_correctness` | `claude-sonnet-5.5` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 10/12 (83%) | 4/4 (100%) | 11.0 | 6.38 | 0.00 / 0.00 | $0.329 | $0.165 | 68s |
| `m1_milestone_56file_correctness` | `claude-sonnet-5.5` | `treatment_unbounded_batched` | 1/2 | 1/2 | 0 | 10/12 (83%) | 4/4 (100%) | 6.0 | 2.50 | 0.00 / 0.00 | $0.248 | $0.248 | 52s |
| `m1_milestone_56file_correctness` | `gpt-6.2-sol` | `control_steps40` | 2/2 | 2/2 | 1 | 11/12 (92%) | 4/4 (100%) | 33.5 | 1.71 | 0.00 / 0.00 | $0.569 | $0.284 | 169s |
| `m1_milestone_56file_correctness` | `gpt-6.2-sol` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 11/12 (92%) | 4/4 (100%) | 20.0 | 2.00 | 0.00 / 0.00 | $0.524 | $0.262 | 186s |
| `m1_milestone_56file_correctness` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 11/12 (92%) | 4/4 (100%) | 9.5 | 0.75 | 0.00 / 0.00 | $0.459 | $0.230 | 152s |
| `m2_milestone_56file_security` | `claude-opus-5.5` | `control_steps40` | 0/2 | 0/2 | 0 | 12/12 (100%) | 4/4 (100%) | 11.0 | 4.75 | 0.00 / 0.00 | $0.660 | n/a | 77s |
| `m2_milestone_56file_security` | `claude-opus-5.5` | `ablation_unbounded_only` | 0/2 | 0/2 | 0 | 12/12 (100%) | 4/4 (100%) | 13.0 | 5.17 | 0.00 / 0.00 | $0.676 | n/a | 69s |
| `m2_milestone_56file_security` | `claude-opus-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 12/12 (100%) | 4/4 (100%) | 7.0 | 2.50 | 0.00 / 0.00 | $0.421 | $0.210 | 48s |
| `m2_milestone_56file_security` | `gpt-6.2-sol` | `control_steps40` | 0/2 | 2/2 | 0 | 7/12 (58%) | 4/4 (100%) | 27.5 | 6.86 | 0.00 / 0.00 | $0.576 | n/a | 187s |
| `m2_milestone_56file_security` | `gpt-6.2-sol` | `ablation_unbounded_only` | 0/2 | 2/2 | 0 | 8/12 (67%) | 4/4 (100%) | 24.0 | 1.54 | 0.00 / 0.00 | $0.466 | n/a | 169s |
| `m2_milestone_56file_security` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 1/2 | 2/2 | 0 | 8/12 (67%) | 4/4 (100%) | 11.0 | 0.00 | 0.00 / 0.00 | $0.404 | $0.404 | 122s |
| `m5_deep_120file_correctness` | `claude-sonnet-5.5` | `control_steps40` | 1/2 | 1/2 | 0 | 10/12 (83%) | 4/4 (100%) | 9.5 | 7.25 | 0.00 / 0.00 | $0.512 | $0.512 | 72s |
| `m5_deep_120file_correctness` | `claude-sonnet-5.5` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 11/12 (92%) | 4/4 (100%) | 10.5 | 5.42 | 0.00 / 0.00 | $0.397 | $0.198 | 65s |
| `m5_deep_120file_correctness` | `claude-sonnet-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 10/12 (83%) | 4/4 (100%) | 7.0 | 2.75 | 0.00 / 0.00 | $0.268 | $0.134 | 51s |
| `m5_deep_120file_correctness` | `gpt-6.2-sol` | `control_steps40` | 2/2 | 2/2 | 0 | 12/12 (100%) | 4/4 (100%) | 29.5 | 2.90 | 0.00 / 0.00 | $0.736 | $0.368 | 297s |
| `m5_deep_120file_correctness` | `gpt-6.2-sol` | `ablation_unbounded_only` | 2/2 | 2/2 | 0 | 10/12 (83%) | 4/4 (100%) | 36.5 | 2.30 | 0.00 / 0.00 | $0.688 | $0.344 | 284s |
| `m5_deep_120file_correctness` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 11/12 (92%) | 4/4 (100%) | 14.0 | 1.75 | 0.00 / 0.00 | $0.632 | $0.316 | 253s |
| `m3_coordinator_dual_milestone` | `gpt-6-luna` | `control_steps40` | 0/2 | 1/2 | 0 | 15/16 (94%) | 4/4 (100%) | 32.5 | 5.23 | 2.00 / 3.00 | $1.595 | n/a | 218s |
| `m3_coordinator_dual_milestone` | `gpt-6-luna` | `treatment_unbounded_batched` | 1/2 | 2/2 | 0 | 15/16 (94%) | 4/4 (100%) | 25.0 | 2.99 | 2.00 / 2.50 | $0.923 | $0.923 | 141s |
| `m3_coordinator_dual_milestone` | `gpt-6.2-sol` | `control_steps40` | 1/2 | 2/2 | 0 | 16/16 (100%) | 4/4 (100%) | 34.5 | 4.96 | 2.00 / 2.50 | $1.479 | $1.479 | 192s |
| `m3_coordinator_dual_milestone` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | 16/16 (100%) | 4/4 (100%) | 28.0 | 2.65 | 2.00 / 2.00 | $1.276 | $0.638 | 157s |
| `m4a_build_2file_clean` | `gpt-6-luna` | `control_steps40` | 2/2 | 2/2 | 0 | clean | clean | 3.0 | 0.00 | 0.00 / 0.00 | $0.004 | $0.002 | 16s |
| `m4a_build_2file_clean` | `gpt-6-luna` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 2.5 | 0.00 | 0.00 / 0.00 | $0.003 | $0.002 | 13s |
| `m4a_build_2file_clean` | `gpt-6.2-sol` | `control_steps40` | 2/2 | 2/2 | 0 | clean | clean | 3.5 | 0.00 | 0.00 / 0.00 | $0.059 | $0.030 | 10s |
| `m4a_build_2file_clean` | `gpt-6.2-sol` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 4.5 | 1.75 | 0.00 / 0.00 | $0.064 | $0.032 | 11s |
| `m4b_reviewer_4file_clean` | `claude-sonnet-5.5` | `control_steps40` | 2/2 | 2/2 | 0 | clean | clean | 2.0 | 0.00 | 0.00 / 0.00 | $0.019 | $0.009 | 6s |
| `m4b_reviewer_4file_clean` | `claude-sonnet-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 2.0 | 0.00 | 0.00 / 0.00 | $0.024 | $0.012 | 7s |
| `m4b_security_4file_clean` | `claude-opus-5.5` | `control_steps40` | 0/2 | 0/2 | 0 | clean | clean | 3.0 | 4.00 | 0.00 / 0.00 | $0.089 | n/a | 17s |
| `m4b_security_4file_clean` | `claude-opus-5.5` | `treatment_unbounded_batched` | 2/2 | 2/2 | 0 | clean | clean | 2.0 | 0.00 | 0.00 / 0.00 | $0.074 | $0.037 | 8s |
