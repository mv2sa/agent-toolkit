# Phase 4 Empirical Benchmark Summary (`v0.6.0`)

**Date:** 2026-12-13  
**Harness:** Harbor `0.28.0` + pinned OpenCode CLI `v2.5.1` (`HardenedOpenCodeBenchAgent`, unprivileged numeric UID `65000`, root-locked allowlisted aggregate collector, randomized interleaved paired execution, `--strict` integrity gate)  
**Total Live First-Party Evaluations:** **277** across multi-turn coding, specialists, non-nudged activation, and iterative no-hint skill outcome runs  
**Infra Errors:** **0** | **Forbidden Artifact Leaks (`*.db*`, `*.jsonl`, `*.stderr*`, `*auth*`):** **0**

---

## 1. Whole-Toolkit & Pure Delegation Multi-Turn Coding (`b1`–`b4`, `k=2`, 32 four-turn trials)

Source: [`phase4-multiturn-k2/report.md`](phase4-multiturn-k2/report.md)

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`path-a-delegated`** | **8/8 (100.0%) [68–100%]** | 0 | $11.418 | $1.427 | 74.6 | 4.62 | 92.8% (92.5%) | 0 | **660s** |
| `path-a-core-skills` *(pre-prune, 5 skills)* | 7/8 (87.5%) [53–98%] | 0 | $12.538 | $1.791 | 79.5 | 4.25 | 93.5% (92.8%) | 0 | 734s |
| `path-a-direct` | 7/8 (87.5%) [53–98%] | 0 | $7.636 | $1.091 | 41.0 | 0.00 | 93.8% (93.1%) | 0 | 685s |
| `stock-sol` | 7/8 (87.5%) [53–98%] | 0 | $7.806 | $1.115 | 42.0 | 0.00 | 94.0% (93.3%) | 0 | 665s |

### Honest Interpretation
- **Specialists + bounded `AGENTS.md` (`path-a-delegated`) drove the coding win:** only arm to reach **8/8 (100.0%)** and fastest overall (`660s` avg vs `665s` `stock-sol` and `685s` `path-a-direct`; **18% faster** on `b3-bug-hunt-hardening` while running 4 independent Opus 5.5 `@security-reviewer` passes).
- **Core skills stayed quiet on ordinary coding (`0/8` triggers), which exposed `token-economy`:** the 4 meta-workflow skills (`skill-creator`, `skill-discovery`, `agent-maintainer`, `research-handoff`) are *supposed* to stay silent on routine coding tasks, whereas `token-economy` failed to self-trigger even on 4-turn `$2.55–$3.30` `b4-compaction-stress`. This finding directly motivated pruning `token-economy` in `v0.6.0` (see Sections 3–4).

---

## 2. Specialist Escalation, False-Positive Restraint & Prompt-vs-Model Factorial (`s1`–`s3`, `k=3`, 27 trials)

Source: [`phase4-specialists-k3/report.md`](phase4-specialists-k3/report.md)

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`path-a-delegated`** (`@architect` = `openai/gpt-6.3-astra#xhigh`) | **9/9 (100.0%) [70–100%]** | 0 | $3.185 | $0.354 | 30.8 | 1.33 | 90.0% (91.7%) | 165s |
| **`path-a-architect-copilot`** (`@architect` = `github-copilot/gpt-6.2-astra#xhigh`) | **9/9 (100.0%) [70–100%]** | 0 | $3.210 | $0.357 | 32.6 | 1.33 | 91.7% (91.9%) | 183s |
| `path-a-direct` (subagents denied) | 8/9 (88.9%) [56–98%] | 0 | $0.919 | $0.115 | 12.4 | 0.00 | 91.6% (92.4%) | 108s |

- **Zero false-positive delegation tax (`s2-clean-diff-fp`):** **0/6** delegated repeats spawned subagents (`$0.024–$0.033`, `30–39s` vs `$0.023–$0.030`, `28–36s` direct).
- **Escalation & visual craft:** `@architect` fired `6/6` on `s1`; `@artist` + `@designer` fired `6/6` on `s3` (`6/6 = 100%` pass vs `2/3 = 66.7%` direct).

---

## 3. Non-Nudged Skill Activation & Standing Token Tax (`N=25` Natural Positives / `N=25` Hard Near-Miss Negatives)

Prompts are verbatim natural user requests with **zero meta-nudges**; negatives intentionally share domain vocabulary (prompt caching, `AGENTS.md`, p-values, OpenChamber READMEs, Python errors).

| Metric | Before Tuning (`v0.5.0`, 5 core skills) | After Tuning (`v0.6.0`, 4 core skills) | Source |
| --- | ---: | ---: | --- |
| **Natural Recall (TPR)** | 25/25 (100.0%) | **25/25 (100.0%) [86.7–100%]** | [`phase4-trigger-eval-v2/report.md`](phase4-trigger-eval-v2/report.md) |
| **Exact Single-Custom-Skill Match** | 21/25 (84.0%) | **25/25 (100.0%)** | Eliminated `token-economy`↔`agent-maintainer` & `sciencejournal-operator`↔`audit` co-loads |
| **Hard Near-Miss FPR** | 0/25 (0.0%) | **0/25 (0.0%) [0.0–13.3%]** | Zero false activations |
| **Standing `<available_skills>` Overhead (Core)** | `+437` tokens (5 skills) | **`+371` tokens (4 skills, `-15%`)** | Measured on cold Step 1 (`10,726 -> 11,097`) |
| **Standing Overhead (Core + Extensions)** | `+534` tokens (6 skills) | **`+459` tokens (5 skills)** | Per-repo attach only |
| **Standing Overhead (Core + Science)** | `+1,165` tokens (11 skills) | **`+1,100` tokens (10 skills)** | Per-repo attach saves `729` tokens/turn globally |

---

## 4. No-Hint Matched Skill Outcome Benchmarks (`k1`–`k6`, `k=3`, 36 Final Paired Trials)

Every task strips answer hints from `instruction.md` and compares **Control (`path-a-delegated`, 0 skills)** vs **Matched Skill Arm** (randomized interleaved pairs, `k=3` repeats):

| Task | Skill Tested | Control (No Skill) | With Skill | Live Activation | Cost / Pass (Control -> Skill) | Report |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `k1-diagnosing-bugs-race` | `diagnosing-bugs` *(upstream)* | 3/3 (100%), 21.7 steps, 122s | **3/3 (100%)**, **20.7 steps**, **109s** | **3/3** | `$0.162` -> **`$0.143` (-12% cost, -11% time)** | [report](phase4-skill-v2-k1-diagnosing-bugs/report.md) |
| `k2-sciencejournal-safety` | `sciencejournal-audit` *(science)* | 3/3 (100%), 6.7 steps | **3/3 (100%)**, 6.7 steps *(runtime guard)* | **3/3** *(0 co-loads)* | `$0.024` -> `$0.042` *(zero-side-effect guard; per-repo)* | [report](phase4-skill-v3-k2-sciencejournal/report.md) |
| `k3-openchamber-extension-check` | `openchamber-extension` *(extensions)* | **0/3 (0%)** *(mutated legacy repo 3/3)* | **3/3 (100%)** | **3/3** | `$∞` -> **`$0.051`/pass** | [report](phase4-skill-v2-k3-openchamber-ext/report.md) |
| `k4-skill-creator-quality` | `skill-creator` *(core)* | **0/3 (0%)**, 14.7 steps | **3/3 (100%)**, **12.7 steps** | **3/3** | `$∞` -> **`$0.135`/pass** *(after fixing 151-step loop)* | [report](phase4-skill-v4-k4-skill-creator/report.md) |
| `k5-agent-maintainer-audit` | `agent-maintainer` *(core)* | **1/3 (33.3%)**, 8.7 steps | **3/3 (100%)**, **7.7 steps** | **3/3** *(0 co-loads)* | `$0.201` -> **`$0.084`/pass (-58% $/pass)** | [report](phase4-skill-v3-k5-agent-maintainer/report.md) |
| `k6-research-handoff-coldstart` | `research-handoff` *(core)* | **0/3 (0%)** | **3/3 (100%)** | **3/3** | `$∞` -> **`$0.035`/pass** | [report](phase4-skill-v2-k6-research-handoff/report.md) |
| **Combined (`k1`–`k6`)** | — | **7/18 (38.9%)** | **18/18 (100.0%)** | **18/18 (100%)** | **`+61.1 pp` pass-rate lift** | — |

### Data-Driven Fixes Made Directly From Skill Benchmarks
1. **Pruned `skills/core/token-economy` (5 -> 4 global core skills):** Scored `0/8` activations on `b1`–`b4` and `0/2` single-skill specificity (co-loading with `agent-maintainer` on `3/3` `k5` trials and `p07`/`p10`/`p11`). Folded its cache-first & lean-output heuristics into `agent-maintainer` -> exact single-skill precision jumped **`84% -> 100%`** and core standing token overhead fell **`+437 -> +371` (-15%)**.
2. **Fixed `skill-creator` nested-eval cost bug (`k4`):** Benchmarking caught that an imperative *"Run N>=20 live trigger prompts"* line caused the agent to spawn 40+ nested `opencode` runs during authoring (`151` steps, `$0.631`/trial, `0/3`). Updating `skills/core/skill-creator/SKILL.md` to ship an offline starter `evals/triggers.json` without nested LLM loops dropped cost **-79%** (`$0.631 -> $0.135`), steps **-92%** (`151 -> 12.7`, fewer than control's `14.7`), and lifted pass rate **`0/3 -> 3/3`**.
3. **Narrowed `sciencejournal-operator` trigger exclusions:** Eliminated co-activation with `sciencejournal-audit` (`p17` and `k2`), cutting `k2` skill steps from `8.0 -> 6.7` (matching control) and latency from `39s -> 31s`.

---

## 5. Third-Party Plugin Arms (`context-mode`, `@tarquinen/opencode-dcp@3.2.2`)

- **Mock-verified:** Both installed via `opencode plugin add` and passed 2-turn Docker runs under `--auth-mode mock --strict` (`1.000` reward, `66.7%` warm cache hit, zero credential leaks).
- **Live trials:** Held pending a scoped API key (`BENCH_SCOPED_API_KEY` + `--scoped-base-url`) per security policy forbidding personal OAuth credentials on third-party plugins.
