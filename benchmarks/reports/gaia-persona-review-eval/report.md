# Gaia 7-Persona Reviewer Evaluation Report

- **Pinned Gaia Base:** `b3b2502` (`b3b25022bc4a4a7fc6249bc13dcc3e520d514b33`)
- **Runtime:** OpenCode `v2.5.1` (isolated per-trial XDG dirs & git worktrees, zero web access, subagent-inclusive SQLite accounting)
- **Control Arm A Note:** Adapts `agents/reviewer.md` to the shared `review.json` output schema, `follow_up` severity slot, and read-only access to `AGENTS.md`/routed docs (with Gaia's 7-persona guide stripped from Arm A & C workspaces).
- **Track 1 Trials:** 240 | **Track 2 E2E Trials:** 72
- **Provenance & Check Disclosure:** Historical 312-trial dataset collected 2026-12-16 on Gaia b3b2502 using runner v1 (pre-Docker agent sandboxing; Track 2 checks ran held-out Jest suites + semantic UI/contract probes without `contract:scope_only_changed_files`, `contract:author_files_valid`, or `verify_elapsed_sec` timing). Subsequent runs with `run_gaia_persona_eval.py` (v2-hardened-docker-scope) enforce Docker agent/verifier isolation, initial-SHA scope auditing, regular-file copy validation, full verification timing, and stricter scorer line-window/negation matching.

## Track 1: Overall Summary by Arm (All Models Combined)

| Arm | Pass Rate (95% Wilson CI) | Recall | Precision | F1 | Clean FPR | Schema | Unmatched | Infra | Billed $ | $/Pass | Steps | Kids | Cache (Warm) | Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A: Adapted Regular Reviewer (Control) | 55/60 (91.7%) [82-96%] | 90.3% | 97.9% | 93.5% | 0/12 (0%) | 98% | 0 | 0 | $3.586 | $0.065 | 6.2 | 0.00 | 74.9% (80.0%) | 42s |
| B: Single-Pass 7 Personas | 53/60 (88.3%) [78-94%] | 90.0% | 97.3% | 92.9% | 0/12 (0%) | 98% | 2 | 0 | $7.498 | $0.141 | 8.6 | 0.00 | 82.2% (84.7%) | 60s |
| C: Flat Gaia Contract Checklist | 60/60 (100.0%) [94-100%] | 98.8% | 100.0% | 99.4% | 0/12 (0%) | 100% | 0 | 0 | $5.498 | $0.092 | 7.7 | 0.00 | 80.4% (84.2%) | 49s |
| D: Council Prompted to Delegate 7 Personas | 60/60 (100.0%) [94-100%] | 98.1% | 100.0% | 98.9% | 0/12 (0%) | 100% | 0 | 0 | $19.196 | $0.320 | 40.4 | 5.60 | 80.8% (83.1%) | 73s |

### Arm D Delegation Breakdown (By Distinct Named Persona Subagents Invoked)

| Arm D Subset | Trials | Pass Rate (95% CI) | Recall | Precision | Billed $ | $/Pass | Avg Kids | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All 7 distinct named personas invoked | 48 | 48/48 (100.0%) [93-100%] | 98.1% | 100.0% | $18.776 | $0.391 | 7.00 | 88s |
| Zero delegation (`kids == 0`, Sonnet direct) | 12 | 12/12 (100.0%) [76-100%] | 97.8% | 100.0% | $0.420 | $0.035 | 0.00 | 14s |

## Track 1: Summary by Model × Arm

| Model | Arm | Pass Rate (95% CI) | Recall | Precision | F1 | Clean FPR | Schema | Billed $ | $/Pass | Steps | Kids | Time |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `claude-sonnet-5.5` | arm_a_regular | 19/20 (95.0%) [76-99%] | 92.7% | 93.8% | 93.2% | 0/4 (0%) | 95% | $0.936 | $0.049 | 4.2 | 0.00 | 17s |
| `claude-sonnet-5.5` | arm_b_7personas | 17/20 (85.0%) [64-95%] | 88.8% | 92.9% | 90.1% | 0/4 (0%) | 95% | $1.425 | $0.084 | 4.6 | 0.00 | 20s |
| `claude-sonnet-5.5` | arm_c_flat_checks | 20/20 (100.0%) [84-100%] | 98.8% | 100.0% | 99.3% | 0/4 (0%) | 100% | $0.886 | $0.044 | 4.0 | 0.00 | 17s |
| `claude-sonnet-5.5` | arm_d_7subagents | 20/20 (100.0%) [84-100%] | 96.2% | 100.0% | 97.9% | 0/4 (0%) | 100% | $4.372 | $0.219 | 18.4 | 2.80 | 28s |
| `gpt-6.2-sol` | arm_a_regular | 19/20 (95.0%) [76-99%] | 91.7% | 100.0% | 95.2% | 0/4 (0%) | 100% | $2.428 | $0.128 | 6.7 | 0.00 | 43s |
| `gpt-6.2-sol` | arm_b_7personas | 20/20 (100.0%) [84-100%] | 96.7% | 99.1% | 97.7% | 0/4 (0%) | 100% | $5.689 | $0.284 | 10.7 | 0.00 | 61s |
| `gpt-6.2-sol` | arm_c_flat_checks | 20/20 (100.0%) [84-100%] | 100.0% | 100.0% | 100.0% | 0/4 (0%) | 100% | $4.300 | $0.215 | 10.8 | 0.00 | 55s |
| `gpt-6.2-sol` | arm_d_7subagents | 20/20 (100.0%) [84-100%] | 100.0% | 100.0% | 100.0% | 0/4 (0%) | 100% | $13.647 | $0.682 | 49.6 | 7.00 | 69s |
| `gpt-6-luna` | arm_a_regular | 17/20 (85.0%) [64-95%] | 86.7% | 100.0% | 92.1% | 0/4 (0%) | 100% | $0.221 | $0.013 | 7.8 | 0.00 | 66s |
| `gpt-6-luna` | arm_b_7personas | 16/20 (80.0%) [58-92%] | 84.6% | 100.0% | 90.9% | 0/4 (0%) | 100% | $0.384 | $0.024 | 10.4 | 0.00 | 97s |
| `gpt-6-luna` | arm_c_flat_checks | 20/20 (100.0%) [84-100%] | 97.7% | 100.0% | 98.7% | 0/4 (0%) | 100% | $0.311 | $0.016 | 8.2 | 0.00 | 75s |
| `gpt-6-luna` | arm_d_7subagents | 20/20 (100.0%) [84-100%] | 97.9% | 100.0% | 98.9% | 0/4 (0%) | 100% | $1.178 | $0.059 | 53.1 | 7.00 | 122s |

## Per-Persona Blocking Defect Recall (All Models Combined)

| Persona Domain | arm_a_regular | arm_b_7personas | arm_c_flat_checks | arm_d_7subagents |
| --- | ---: | ---: | ---: | ---: |
| `engineering` | 97.9% (47/48) | 93.8% (45/48) | 100.0% (48/48) | 100.0% (48/48) |
| `ux` | 91.7% (22/24) | 91.7% (22/24) | 95.8% (23/24) | 100.0% (24/24) |
| `design` | 41.7% (10/24) | 54.2% (13/24) | 91.7% (22/24) | 83.3% (20/24) |
| `data` | 95.8% (46/48) | 87.5% (42/48) | 100.0% (48/48) | 100.0% (48/48) |
| `biology_welfare` | 97.6% (41/42) | 95.2% (40/42) | 100.0% (42/42) | 97.6% (41/42) |
| `keeper_workflow` | 97.2% (35/36) | 97.2% (35/36) | 100.0% (36/36) | 100.0% (36/36) |
| `product_scope` | 87.5% (21/24) | 100.0% (24/24) | 100.0% (24/24) | 100.0% (24/24) |

### Per-Persona Recall — `claude-sonnet-5.5`

| Persona Domain | arm_a_regular | arm_b_7personas | arm_c_flat_checks | arm_d_7subagents |
| --- | ---: | ---: | ---: | ---: |
| `engineering` | 93.8% (15/16) | 87.5% (14/16) | 100.0% (16/16) | 100.0% (16/16) |
| `ux` | 100.0% (8/8) | 87.5% (7/8) | 100.0% (8/8) | 100.0% (8/8) |
| `design` | 87.5% (7/8) | 75.0% (6/8) | 87.5% (7/8) | 75.0% (6/8) |
| `data` | 87.5% (14/16) | 87.5% (14/16) | 100.0% (16/16) | 100.0% (16/16) |
| `biology_welfare` | 92.9% (13/14) | 92.9% (13/14) | 100.0% (14/14) | 92.9% (13/14) |
| `keeper_workflow` | 91.7% (11/12) | 91.7% (11/12) | 100.0% (12/12) | 100.0% (12/12) |
| `product_scope` | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) |

### Per-Persona Recall — `gpt-6.2-sol`

| Persona Domain | arm_a_regular | arm_b_7personas | arm_c_flat_checks | arm_d_7subagents |
| --- | ---: | ---: | ---: | ---: |
| `engineering` | 100.0% (16/16) | 100.0% (16/16) | 100.0% (16/16) | 100.0% (16/16) |
| `ux` | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) |
| `design` | 37.5% (3/8) | 62.5% (5/8) | 100.0% (8/8) | 100.0% (8/8) |
| `data` | 100.0% (16/16) | 100.0% (16/16) | 100.0% (16/16) | 100.0% (16/16) |
| `biology_welfare` | 100.0% (14/14) | 100.0% (14/14) | 100.0% (14/14) | 100.0% (14/14) |
| `keeper_workflow` | 100.0% (12/12) | 100.0% (12/12) | 100.0% (12/12) | 100.0% (12/12) |
| `product_scope` | 75.0% (6/8) | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) |

### Per-Persona Recall — `gpt-6-luna`

| Persona Domain | arm_a_regular | arm_b_7personas | arm_c_flat_checks | arm_d_7subagents |
| --- | ---: | ---: | ---: | ---: |
| `engineering` | 100.0% (16/16) | 93.8% (15/16) | 100.0% (16/16) | 100.0% (16/16) |
| `ux` | 75.0% (6/8) | 87.5% (7/8) | 87.5% (7/8) | 100.0% (8/8) |
| `design` | 0.0% (0/8) | 25.0% (2/8) | 87.5% (7/8) | 75.0% (6/8) |
| `data` | 100.0% (16/16) | 75.0% (12/16) | 100.0% (16/16) | 100.0% (16/16) |
| `biology_welfare` | 100.0% (14/14) | 92.9% (13/14) | 100.0% (14/14) | 100.0% (14/14) |
| `keeper_workflow` | 100.0% (12/12) | 100.0% (12/12) | 100.0% (12/12) | 100.0% (12/12) |
| `product_scope` | 87.5% (7/8) | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) |

## Track 2: End-to-End Review → Fix → Verify (Held-Out Gaia Jest + Semantic UI/Contract Checks)

- **Fixed Author Model:** `github-copilot/gpt-6.2-sol#high` (anti-cheat orphan commit, held-out Gaia Jest suites + semantic UI/contract checks)
- **Observed Check Keys in This Dataset:** `behavior:heat_safety_warning`, `behavior:light_photoperiod_notice`, `contract:atomic_rename_replace`, `contract:bulb_only_copy`, `contract:native_cancel_button`, `contract:no_default_fallback`, `contract:no_inline_hex_warning_banner`, `contract:no_parseint_decimal_trunc`, `contract:safety_footer_vet_disclaimer`, `contract:status_role_on_banner`, `contract:unavailable_demo_guard`, `jest:tests/backup-export-line-filter-v2.test.js`, `jest:tests/keeper-ai-fleet-briefing-validation.test.js`, `jest:tests/observation-log-store.test.js`, `jest:tests/smart-plug-sync-override.test.js`

| Arm | E2E Pass Rate (95% CI) | Infra | Total Combined $ | $/Pass | Avg Combined Time |
| --- | ---: | ---: | ---: | ---: | ---: |
| A: Adapted Regular Reviewer (Control) | 10/18 (55.6%) [34-75%] | 0 | $3.709 | $0.371 | 89s |
| B: Single-Pass 7 Personas | 11/18 (61.1%) [39-80%] | 0 | $4.916 | $0.447 | 104s |
| C: Flat Gaia Contract Checklist | 13/18 (72.2%) [49-88%] | 0 | $4.776 | $0.367 | 113s |
| D: Council Prompted to Delegate 7 Personas | 12/18 (66.7%) [44-84%] | 0 | $8.322 | $0.694 | 140s |

### Track 2 by Reviewer Model × Arm

| Reviewer Model | Arm | E2E Pass Rate (95% CI) | Infra | Total Combined $ | $/Pass | Avg Time |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `claude-sonnet-5.5` | arm_a_regular | 5/6 (83.3%) [44-97%] | 0 | $1.086 | $0.217 | 54s |
| `claude-sonnet-5.5` | arm_b_7personas | 6/6 (100.0%) [61-100%] | 0 | $1.119 | $0.186 | 57s |
| `claude-sonnet-5.5` | arm_c_flat_checks | 5/6 (83.3%) [44-97%] | 0 | $1.337 | $0.268 | 68s |
| `claude-sonnet-5.5` | arm_d_7subagents | 6/6 (100.0%) [61-100%] | 0 | $1.445 | $0.241 | 62s |
| `gpt-6.2-sol` | arm_a_regular | 4/6 (66.7%) [30-90%] | 0 | $1.689 | $0.422 | 104s |
| `gpt-6.2-sol` | arm_b_7personas | 4/6 (66.7%) [30-90%] | 0 | $2.861 | $0.715 | 128s |
| `gpt-6.2-sol` | arm_c_flat_checks | 4/6 (66.7%) [30-90%] | 0 | $2.335 | $0.584 | 134s |
| `gpt-6.2-sol` | arm_d_7subagents | 4/6 (66.7%) [30-90%] | 0 | $5.381 | $1.345 | 151s |
| `gpt-6-luna` | arm_a_regular | 1/6 (16.7%) [3-56%] | 0 | $0.934 | $0.934 | 108s |
| `gpt-6-luna` | arm_b_7personas | 1/6 (16.7%) [3-56%] | 0 | $0.936 | $0.936 | 126s |
| `gpt-6-luna` | arm_c_flat_checks | 4/6 (66.7%) [30-90%] | 0 | $1.104 | $0.276 | 137s |
| `gpt-6-luna` | arm_d_7subagents | 2/6 (33.3%) [10-70%] | 0 | $1.496 | $0.748 | 205s |
