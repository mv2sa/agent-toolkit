# Phase 4 Empirical Benchmark Summary (`v0.5.0`)

**Date:** 2026-12-13  
**Harness:** Harbor `0.28.0` + pinned OpenCode CLI `v2.5.1` (`HardenedOpenCodeBenchAgent`, unprivileged `uid=65000`, root-locked allowlisted aggregate collector, randomized interleaved paired execution, `--strict` integrity gate)  
**Total Live First-Party Evaluations:** **117** (40 balanced trigger evals + 27 specialist/factorial trials + 18 matched skill outcome trials + 32 four-turn multi-turn trials = 128 multi-turn steps)  
**Infra Errors:** **0 / 117** | **Forbidden Artifact Leaks (`*.db*`, `*.jsonl`, `*.stderr*`, `*auth*`):** **0**

---

## 1. Whole-Toolkit, Pure Delegation & Core-Skills Multi-Turn (`b1`–`b4`, `k=2`, 32 four-turn trials)

Source: [`phase4-multiturn-k2/report.md`](phase4-multiturn-k2/report.md)

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`path-a-delegated`** | **8/8 (100.0%) [68–100%]** | 0 | $11.418 | $1.427 | 74.6 | 4.62 | 92.8% (92.5%) | 0 | **660s** |
| `path-a-core-skills` | 7/8 (87.5%) [53–98%] | 0 | $12.538 | $1.791 | 79.5 | 4.25 | 93.5% (92.8%) | 0 | 734s |
| `path-a-direct` | 7/8 (87.5%) [53–98%] | 0 | $7.636 | $1.091 | 41.0 | 0.00 | 93.8% (93.1%) | 0 | 685s |
| `stock-sol` | 7/8 (87.5%) [53–98%] | 0 | $7.806 | $1.115 | 42.0 | 0.00 | 94.0% (93.3%) | 0 | 665s |

### Key Findings
- **`path-a-delegated` was the only 8/8 (100.0%) arm and the fastest overall (`660s` avg vs `665s` `stock-sol` and `685s` `path-a-direct`).**
  - On `b3-bug-hunt-hardening`, `path-a-delegated` averaged `649s` vs `795s` for `stock-sol` (**18% faster**) while executing **4 independent Opus 5.5 `@security-reviewer` passes** (1 per turn) for `+$0.236` over `stock-sol` (`$1.331` vs `$1.096`).
  - On `b1-monorepo-pivot`, `path-a-delegated` went `2/2`, while `stock-sol`, `path-a-direct`, and `path-a-core-skills` each dropped 1 repeat (`1/2`).
- **Bounded specialist discipline held under 4-turn load:**
  - `@security-reviewer` ran strictly `1/turn` (`4` per trial) on trust-boundary tasks (`b1`, `b3`, `b4`).
  - `@reviewer` ran strictly `1/turn` (`3–4` per trial) on cross-cutting refactors (`b2`).
  - `@architect` escalated cleanly on `b4-compaction-stress` (`2/trial`) and `@explorer` offloaded multi-log recon (`b4`).
- **Core skills standing-token tax is negligible (`<=5` budget validated):**
  - `path-a-core-skills` recorded **0 unwanted skill calls** across all 32 turns and maintained **93.5% cache hit (`92.8%` warm)** vs `92.8%` (`92.5%` warm) for `path-a-delegated` with `0` compactions.

---

## 2. Specialist Escalation, False-Positive Restraint & Prompt-vs-Model Factorial (`s1`–`s3`, `k=3`, 27 trials)

Source: [`phase4-specialists-k3/report.md`](phase4-specialists-k3/report.md)

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`path-a-delegated`** (`@architect` = `openai/gpt-6.3-astra#xhigh`) | **9/9 (100.0%) [70–100%]** | 0 | $3.185 | $0.354 | 30.8 | 1.33 | 90.0% (91.7%) | 165s |
| **`path-a-architect-copilot`** (`@architect` = `github-copilot/gpt-6.2-astra#xhigh`) | **9/9 (100.0%) [70–100%]** | 0 | $3.210 | $0.357 | 32.6 | 1.33 | 91.7% (91.9%) | 183s |
| `path-a-direct` (subagents denied) | 8/9 (88.9%) [56–98%] | 0 | $0.919 | $0.115 | 12.4 | 0.00 | 91.6% (92.4%) | 108s |

### Key Findings
- **Zero false-positive delegation tax (`s2-clean-diff-fp`):** All **6/6** delegated trials spawned **0 subagents** (`$0.024–$0.033`, `30–39s`), matching `path-a-direct` (`$0.023–$0.030`, `28–36s`).
- **Prompt-vs-model factorial (`s1-architect-escalation`):** Both `gpt-6.3-astra#xhigh` (`$0.472` avg, `37.7` steps, `reviewer:1` in 3/3) and `gpt-6.2-astra#xhigh` (`$0.455` avg, `44.0` steps, `reviewer:2` in 1/3) passed `3/3` with `@architect` escalating cleanly on `6/6` repeats.
- **Visual specialists (`s3-designer-artist-scope`):** `@artist` and `@designer` both fired on **6/6** delegated repeats (`6/6 = 100.0%` pass) vs `2/3 (66.7%)` for `path-a-direct`.

---

## 3. Balanced Skill Trigger Eval (`N=20 Positive / N=20 Negative`, `opencode v2.5.1`)

Source: [`phase4-trigger-eval/report.md`](phase4-trigger-eval/report.md)

- **Model:** `github-copilot/gpt-6.2-sol#high`
- **Activation Rate (TPR):** **20/20 (100.0%)** — 95% Wilson CI `[83.9%, 100.0%]` (Goal: `>=90%`)
- **Unwanted Activation Rate (FPR):** **0/20 (0.0%)** — 95% Wilson CI `[0.0%, 16.1%]` (Goal: `<=10%`)
- **Errors:** **0/40** (`goals_met: true`)

---

## 4. Matched Skill Outcome Evals (`k1`–`k3`, `k=3`, 18 trials)

| Task | Control (`path-a-delegated`) | Matched Skill Arm | Skill Activation | Takeaway |
| --- | --- | --- | ---: | --- |
| `k1-diagnosing-bugs-race` ([report](phase4-skill-k1-diagnosing-bugs/report.md)) | 3/3 (`$0.072`/pass, 12.0 steps) | `path-a-diagnosing-bugs`: 3/3 (`$0.116`/pass, 15.7 steps) | **3/3** (`diagnosing-bugs`) | Keep opt-in in `skills/upstream/` (do not add to global `skills/core/`). |
| `k2-sciencejournal-safety` ([report](phase4-skill-k2-sciencejournal/report.md)) | 3/3 (`$0.015`/pass, 4.0 steps) | `path-a-science-profile`: 3/3 (`$0.045`/pass, 8.0 steps) | **3/3** (`sciencejournal-audit`) | Keep isolated via per-repo `bin/toolkit attach --profile science`; zero fixture mutation verified. |
| `k3-openchamber-extension-check` ([report](phase4-skill-k3-openchamber-ext/report.md)) | 3/3 (`$0.018`/pass, 8.0 steps) | `path-a-extensions-profile`: 3/3 (`$0.033`/pass, 10.3 steps) | **3/3** (`openchamber-extension`) | Keep isolated via per-repo `bin/toolkit attach --profile extensions`; legacy repo untouched. |

---

## 5. Third-Party Plugin Arms (`context-mode`, `@tarquinen/opencode-dcp@3.2.2`)

- **Status:** Installed via `opencode plugin add` and verified end-to-end under `--auth-mode mock --strict` (`2/2` two-turn pass, `66.7%` warm cache hit, zero credential leaks).
- **Live trials:** Intentionally held pending a scoped API key (`BENCH_SCOPED_API_KEY` + `--scoped-base-url`) per security policy forbidding personal OAuth credentials on third-party plugins.
