# Phase 4 & Rounds 2–7 Empirical Benchmark Summary (`v1.3.0`)

**Date:** 2026-12-17  
**Harness:** Harbor `0.28.0` + pinned OpenCode CLI `v2.5.1` (`HardenedOpenCodeBenchAgent`, unprivileged numeric UID `65000`, root-locked allowlisted aggregate collector, randomized interleaved paired execution, `--strict` integrity gate) + hardened Lean 4 (`v4.33.1` & `v4.36.0`) / Mathlib `CheckEnv.lean` (`importModules(trustLevel := 0)` + `Meta.isDefEq` + `Lean.collectAxioms`) kernel verifier + isolated Gaia PR-review / E2E held-out test harness + hardened interleaved reviewer policy/cap suites  
**Total Live First-Party Evaluations:** **1,155** across multi-turn coding, bundled specialists, isolated 1-on-1 agent ablations, creative Blender 3D & Clean Vector SVG 3-way benchmarks, Round 2 upgraded V2 agents, Round 3 real Lean 4 `v4.33.1` `@scientist` benchmarks, Round 4 real Lean 4 `v4.36.0` + `lean-beam-mcp` benchmarks, Round 5 Gaia 7-persona reviewer evaluation (`312` trials), Round 6 dual-pass milestone review policy evaluation (`40` trials), Round 7 unbounded deep reviewer & parallel read-batching evaluation (`60` trials), and non-nudged activation checks across all 7 kept skills  
**Infra Errors:** **0** | **Forbidden Artifact Leaks (`*.db*`, `*.jsonl`, `*.stderr*`, `*auth*`):** **0**

---

## 000. Round 7: Unbounded Deep Reviewer, Parallel Module Read-Batching & Read-Only Git Parity (60 Live Paired Trials, `v1.3.0`)

Source: [`reviewer-unbounded-eval/report.md`](reviewer-unbounded-eval/report.md) | Harness: `benchmarks/scripts/run_reviewer_unbounded_eval.py`

Randomized interleaved 3-arm comparison (`k=2`, `seed=20261217`, pinned control SHA `de6b5c14eb41`, allowlisted trial env, read-only coordinator permissions, content-hash workspace verification, path-stripped finding-local defect scoring, subagent-inclusive OpenCode SQLite accounting, fail-closed `all_attempts_cost_per_pass`):

- **`treatment_unbounded_batched` (`steps:` omitted, read-only `git rev-parse *` / `git branch --show-current` allowlisted, direct-git no-pipes guidance, parallel per-module read-batching, external-limit `INCOMPLETE` wording):** **`21/24 (87.5%)`** pass, **`24/24 (100.0%)`** confirmed complete, **`$0.260`/pass** (`$5.457` total), `10.5` avg steps, `96.6s` avg time.
- **`control_steps40` (pre-PR #12 `steps: 40`, no read-batching or read-only git parity):** `16/24 (66.7%)` pass, `19/24 (79.2%)` complete, `$0.426`/pass (`$6.817` total), `17.4` avg steps, `111.0s` avg time.
- **`ablation_unbounded_only` (`steps: 40` removed + git allowlist only on milestone tasks `m1`, `m2`, `m5`):** `9/12 (75.0%)` pass, `9/12 (75.0%)` complete, `$0.395`/pass (`$3.554` total), cleanly isolating the 3-arm milestone ladder (`66.7% -> 75.0% -> 83.3%` pass rate; `$0.421 -> $0.395 -> $0.289`/pass).
- **Key task wins:** `-39%` overall $/pass, `-40%` steps, and `-13%` time vs control; `m2` 56-file security lifted `1/4 -> 3/4` (`4/4` complete, `-78%` $/pass; Opus `0/2 -> 2/2`, `100%` recall, `$0.226`/pass); `m3` dual-review lifted `2/4 -> 3/4` (Pass 1 clean `1/4 -> 3/4`, `-51%` $/pass); `8/8 (100%)` clean/routine restraint (`m4a` + `m4b`) with `0%` false positives.

---

## 00A. Round 6: Dual-Pass Milestone Review Policy & Pass 2 Retry/Handoff (40 Live Paired Trials, `v1.3.0`)

Source: [`pr10-dual-review-policy-eval/report.md`](pr10-dual-review-policy-eval/report.md)

Interleaved paired evaluation (`k=2`, root `build` on `gpt-6-luna#high` and `gpt-6.2-sol#high`, `@reviewer` = `claude-sonnet-5.5#high`, `@security-reviewer` = `claude-opus-5.5#medium`) across 24 Task × Policy trials and 16 Pass 2 `INCOMPLETE` retry/handoff trials:

- **Routine clean-diff restraint (`p3_routine_2file_clean`):** `4/4` pass on both `old_policy_v1` and `new_policy_v2` with `0.00` reviewer calls.
- **Small trust-boundary PR (`p3_small_safety_committed`, `<=1` reviewer):** `new_policy_v2` lifted `gpt-6.2-sol` `1/2 -> 2/2` (`7/8 -> 8/8`, `100%` blockers caught) at `1.00` `@security-reviewer` call (Luna scored `0/2`, `4/8` vs `1/2`, `6/8` control).
- **Large milestone PR (`p3_large_milestone_12files`, dual `@reviewer` + `@security-reviewer`):** `new_policy_v2` achieved `4/4` pass (`2.00` kids / `2.00` calls), lifting Luna `1/2 -> 2/2` (`13/20 -> 20/20` blockers) and matching Sol `2/2` (`16/20` vs `20/20`).
- **Pass 2 `INCOMPLETE` retry & blocked-gate handoff (`16` trials):** `new_policy_v2` lifted Sol recovery on `p3_incomplete_retry_recovers` from `0/2 -> 2/2` (resuming session `kids == 1`, `calls == 2`, `part4` caught, `confirmed_complete: true`, `gate_cleared: false`), held Luna `1/2`, and passed `4/4` cap-respecting blocked-gate handoffs on `p3_incomplete_stays_blocked` (`within_cap: 4/4`, `gate_blocked: 4/4`).

---

## 00. Round 5: Gaia 7-Persona Reviewer Evaluation (312 Historical Live Paired Trials)

Source: [`gaia-persona-review-eval/report.md`](gaia-persona-review-eval/report.md) | Harness: `benchmarks/scripts/run_gaia_persona_eval.py` + `score_gaia_review.py`

> **Provenance Note:** The 312 checked-in trials below are **historical** empirical results collected prior to the v5 strict Docker-only sandbox, host egress broker, staged collector, and stricter scorer/Track 2 verifier hardening now checked into `run_gaia_persona_eval.py` and `score_gaia_review.py` (which are verified independently via offline unit tests and model-free Docker verifier smoke checks).

Evaluated Gaia Terrarium Tracker's 7 review personas (`docs/agent/review-planning-guide.md`) across 4 arms × 3 models (`claude-sonnet-5.5#high`, `gpt-6.2-sol#high`, `gpt-6-luna#high`; `k=2` interleaved) on **10 frozen Gaia PR diffs** (`8` multi-persona diffs with `41` contract-grounded blocking defects spanning all 7 domains + `2` clean false-positive controls; `240` Track 1 trials) plus **Track 2 End-to-End Review → Fix → Held-Out Gaia Jest + Semantic UI/Contract Verification** (`72` trials on `g1`–`g3` with a fixed `gpt-6.2-sol#high` author in anti-cheat orphan worktrees):

- **`arm_c_flat_checks` (Flat Persona-Free Gaia Contract Checklist — WINNER):** **60/60 (100.0%) [94–100%]**, **`98.8%` blocking recall**, **`100.0%` precision**, `0/12 (0%)` clean FPR, `100%` schema compliance, `$5.498` (`$0.092`/pass, `49s`), and **won Track 2 E2E** (`13/18 = 72.2%`, **`$0.367`/pass** — lowest E2E cost/pass). On `claude-sonnet-5.5`, Arm C scored `20/20 (100%)` cheaper than Control A (`$0.044` vs `$0.049`/pass). `gpt-6-luna + Arm C` delivered **`20/20 (100%)` at `$0.016`/pass** (beating both Sonnet and Sol Control A) and quadrupled Luna's E2E pass rate (`1/6 -> 4/6`, `$0.934 -> $0.276`/pass).
- **`arm_a_regular` (Control — Adapted Regular Reviewer Baseline + Gaia `AGENTS.md`, personas stripped):** `55/60 (91.7%) [82–96%]`, `90.3%` recall, `97.9%` precision, `0/12` clean FPR, `$3.586` (`$0.065`/pass, `42s`), Track 2 E2E `10/18 (55.6%)`, `$0.371`/pass. Adapts `agents/reviewer.md` to the shared `review.json` output protocol; blind spots were concentrated in `design` (`41.7%` recall) and `product_scope` (`87.5%`).
- **`arm_b_7personas` (Single-Pass 7 Personas — prior Gaia practice):** **`53/60 (88.3%) [78–94%]`**, `90.0%` recall, `97.3%` precision, `0/12` clean FPR, **`$7.498` (`$0.141`/pass — 2.1× Control A, +36% vs Arm C)**, `60s`, Track 2 E2E `11/18 (61.1%)`, `$0.447`/pass. Soft persona prose failed to elevate `design` token/CTA violations (`54.2%` recall) and diluted `data` (`87.5%`) and `engineering` (`93.8%`).
- **`arm_d_7subagents` (Council Prompted to Delegate 7 Personas):** `60/60 (100.0%)`, `98.1%` recall (`-0.7 pp` vs Arm C), `100.0%` precision, `0/12` clean FPR, **`$19.196` (`$0.320`/pass — 3.5× Arm C)**, `73s`, Track 2 E2E `12/18 (66.7%)`, `$0.694`/pass. Completed all 7 subagents in `48/60` trials (`20/20` Sol, `20/20` Luna, `8/20` Sonnet = `48/48`, `98.5%` recall, `$0.391`/pass); `claude-sonnet-5.5` skipped delegation on `12/20` trials (`12/12`, `96.0%` recall, `$0.036`/pass).
- **Empirical Law Confirmed:** Persona role-play prose does not beat a regular reviewer, and 7-subagent fan-out adds `3.5×` cost without beating a compact, explicit institutional contract checklist. Gaia's review guide was updated to replace the 7-persona review prose with Arm C's 7-item flat blocking contract checklist.

---

## 0. Round 4: `lean-beam-mcp` (`v0.2.0`) Evaluation & Final `@scientist` Rejection (32 Live Evaluations)

Source: [`round4-lean-beam-mcp/report.md`](round4-lean-beam-mcp/report.md) | [Issue #2](https://github.com/mv2sa/agent-toolkit/issues/2) (closed `not planned`)

- **Standing MCP Token Isolation (`opencode v2.5.1`, `gpt-6.2-sol#high`, cold Step 1):** `no_mcp = 10,150` | `unisolated legacy (24 tools) = 14,243 (+4,093)` | `codemode: true = 10,315 (+165, -96%)` | `isolated on @scientist = 10,150 (+0 on build)`.
- **32 kernel-verified trials on Lean `v4.36.0` + Mathlib `v4.36.0`** (`beam-1-multifile-repair`, `beam-2-large-calculus-holes`, `beam-3-imo1988-q6-vieta-jumping`, `beam-4-imo2019-p1-functional-eq`; `k=2`, all arms `github-copilot/gpt-6.2-sol#high`):
  - **`sol-direct` (`build`, plain `lake`/`lean`, no MCP):** **8/8 (100.0%)**, **`$0.120`/pass**, `68s`, **`11.1` steps** — **cheapest overall**.
  - **`scientist-beam-mcp` (standalone `@scientist` + isolated MCP, `+0` on `build`):** **8/8 (100.0%)**, `$0.125`/pass (`+4%`), `67s` (`-1.5%`), `12.4` steps, `4.5` Beam calls / `3.5` shell calls (`-55%`). Beat `sol-direct` only on multi-file `beam-1` (`$0.172` vs `$0.189` `-9%`, `100.5s` vs `112s` `-10%`).
  - **`sol-beam-codemode` (`build` + Code Mode MCP, `+165` tokens):** **8/8 (100.0%)**, `$0.125`/pass (`+4%`), `74s` (`+9%`), `11.6` steps, `2.9` Beam calls / `7.5` shell calls.
  - **`sol-delegated-beam-mcp` (`build` → `@scientist` + isolated MCP):** **8/8 (100.0%)**, `$0.212`/pass (`+76%`), `106s` (`+56%`), `27.0` steps, `1.00` kids.
- **Final Decision:** **Discarded both `@scientist` and `lean-beam-mcp`** (permanently logged as `rejected` in `manifests/skill-decisions.json` & CI-blocked). Across 64 combined Lean 4 + Mathlib trials (Rounds 3 & 4), plain `build` on `gpt-6.2-sol#high` scored **16/16 (100%)** at the lowest cost in both rounds, and `lean-beam` drops Lean `v4.33` (blocking pinned `v4.33.1` repos).

---

## 0A. Round 3: All-7-Skills Trigger Eval & Real Lean 4 `v4.33.1` + Mathlib `@scientist` Benchmark (`v1.2.1`, 102 Live Evaluations)

- **All-7-Skills Non-Nudged Activation ([`v1.2-trigger-eval-all7/report.md`](v1.2-trigger-eval-all7/report.md), `N=35` natural positives / `N=35` hard near-miss negatives, zero meta-nudges):**
  - **Natural Activation (TPR):** **35/35 (100.0%)** — `5/5` on every core and profile skill including `blender-modeling` and `clean-vector-svg`.
  - **Exact Single-Custom-Skill Match:** **35/35 (100.0%)** (zero cross-skill co-activation).
  - **Hard Near-Miss Negative FPR:** **0/35 (0.0%)** | **Infra Errors:** **0**.
  - **Standing `<available_skills>` Token Tax:** `+296` globally (3 core skills), `+393` (`extensions`), `+403` (`science`), `+412` (`blender`), `+416` (`vector`).
- **Real Lean 4 `v4.33.1` + Mathlib Workstation Benchmark for `@scientist` ([`round3-lean4-scientist/report.md`](round3-lean4-scientist/report.md), [Issue #2](https://github.com/mv2sa/agent-toolkit/issues/2), 32 kernel-verified trials, zero web access, `#print axioms ⊆ {propext, Classical.choice, Quot.sound}`):**
  - **Tasks (`k=2` each):** `lean-1-pell-diophantine`, `lean-2-erdos-straus-reduction`, `lean-3-heron-quadratic-convergence`, `lean-4-schur-polynomial-primes`.
  - **`sol-direct` (`build` on `gpt-6.2-sol#high`):** **8/8 (100.0%)**, **`$0.138`/pass**, **`77s` avg**, **`11.4` avg steps**, `0.00` kids — **won every metric**.
  - **`scientist-sol` (standalone `@scientist` on `gpt-6.2-sol#high`, `subagent(scientist): deny`):** **8/8 (100.0%)**, `$0.152`/pass (`+10%`), `101s` (`+31%`), `19.4` steps (`+70%`), `0.00` kids (self-spawn fixed).
  - **`sol-only-scientist-sol` (`build` → `@scientist` on `gpt-6.2-sol#high`):** **8/8 (100.0%)**, `$0.228`/pass (`+65%`), `105s` (`+36%`), `27.1` steps (`+138%`), `1.00` kids.
  - **`scientist-neon` (standalone `@scientist` on `gemini-4-neon#high`):** **8/8 (100.0%)**, `$0.269`/pass (`+95%`), `112s` (`+45%`), `8.6` steps, `0.00` kids.
  - **Verdict:** Same-model prompt-wrapped `@scientist` on `gpt-6.2-sol#high` does NOT beat `build` (`sol-direct`) on real Lean 4 + Mathlib proofs; do NOT ship `agents/scientist.md` unless backed by an isolated tool boundary (e.g. `lean-beam-mcp`) proven to lift pass rate on harder open conjectures.

---

## 0B. Creative 3D/Vector (`c1`–`c4`) & Round 2 Final Cut (`v1.2.0`, 94 Live Evaluations)

- **Zero standing MCP token tax on `build` (`creative-mcp-isolation/summary.json`):** Baseline `10,985` tokens -> unisolated `blender` MCP `11,315` (`+330`) -> **isolated (`blender_*: deny` global, `allow` on `@artist`) `10,982` (`0` standing tax on `build`)**.
- **`blender-modeling` (`c1`, `c2` — KEEP per-repo profile):** Lifted `c1-blender-enclosure` `1/2 -> 2/2` on BOTH `luna` (`$0.030`/pass) and `sol` (`$0.341`/pass, **-56% cost**, **-39% faster** `292s` vs `481s`).
- **`clean-vector-svg` (`c3`, `c4` — KEEP per-repo profile):** `audit_svg_topology.py` cut `c3` latency `-28%` on Sol and `-41%` (`-30%` cost) on Luna, cut `c4` latency `-31%` and cost `-18%` on Sol (`$0.201` vs `$0.246`), and eliminated `sol-direct` self-crossing SVG authoring bugs.
- **Cross-family `@reviewer` (`claude-sonnet-5.5#high`, `steps: 8` — KEEP):** Beat same-family `openai/gpt-6.2-sol#high` by **-33% time (`207s` vs `309s`)**, **-41% steps (`16.0` vs `27.0`)**, and **-25% cost (`$0.592` vs `$0.793`)** ([report](round2-reviewer-crossfamily/report.md)).
- **`@security-reviewer` (`steps: 8`, [report](round2-security-steps8/report.md)) & `@explorer` (`steps: 8`, [report](round2-explorer-structured/report.md)):** Both passed `2/2` faster than `sol-direct` (`212s` vs `223s`; `42s` vs `44s`).
- **Final Cuts:** Permanently pruned & CI-blocked **`@designer`** (`+134%` Sol cost on `a5` with `0` pass-rate lift); deferred **`@scientist`** in [Issue #2](https://github.com/mv2sa/agent-toolkit/issues/2) pending real Lean 4 + Mathlib workstation benchmarks (`6/6` standalone on `sci-1..3`, `0/2` routine coding FP on `s2`, while `sol-direct` also solved `sci-1` via exact integer scaling `SCALE=10**13`).

---

## 0C. Isolated 1-on-1 Individual Agent Ablations & `execute-end-to-end` (`v1.1.0`, 106 Live Evaluations)

Each specialist was tested strictly 1-on-1 (`direct` with 0 specialists vs `ONLY @<agent>` via `agent_files` isolation) on both `gpt-6-luna#high` and `gpt-6.2-sol#high`:

| Target | Luna (`Direct -> Only @X`) | Sol (`Direct -> Only @X`) | Policy Decision (`v1.1.0`) | Report |
| --- | --- | --- | --- | --- |
| `@architect` (`gpt-6.3-astra#high`) | `1/2 ($0.022) -> 1/2 ($0.187)` | `2/2 ($0.175, 148s) -> 2/2 ($0.219, 128s)` | **KEEP (2-fail escalation only):** 14% faster & fewer steps on Sol; `$0` cost on routine tasks | [a1](agent1on1-a1-architect/report.md) |
| `@reviewer` (`gpt-6.2-sol#high`) | `2/2 ($0.016) -> 2/2 ($0.072)` | `2/2 ($0.191) -> 2/2 ($0.319)` | **KEEP (bounded 1-pass on >3 files):** `0/6` routine-edit FP; drove `8/8` multi-turn win | [a2](agent1on1-a2-reviewer/report.md) |
| `@security-reviewer` (`opus-5.5#med`) | `0/2* ($0.022, 198s) -> 0/2* ($0.089, 155s)` | `0/2* ($0.244, 223s) -> 0/2* ($0.292, 208s)` | **KEEP (bounded 1-pass trust-boundary):** faster on both models, `+$0.048` on Sol (*verifier NXDOMAIN fixed to literal IP) | [a3](agent1on1-a3-security-reviewer/report.md) |
| `@explorer` (`gpt-6-luna#high`) | `2/2 ($0.005) -> 2/2 ($0.007)` | `2/2 ($0.055, 46s) -> 2/2 ($0.059, 43s; r2 $0.044)` | **KEEP (frontier root only):** skip when `build` is already `gpt-6-luna` | [a4](agent1on1-a4-explorer/report.md) |
| `@designer` (`gemini-4-neon#high`) | `2/2 ($0.005) -> 2/2 ($0.006, 0 kids)` | `2/2 ($0.213) -> 2/2 ($0.498, +134% cost)` | **EXPLICIT-ONLY:** removed autonomous HTML/CSS delegation | [a5](agent1on1-a5-designer/report.md) |
| `@artist` (`gemini-4-neon#high`) | `2/2 ($0.002) -> 1/2 ($0.005, 0 kids)` | `2/2 ($0.043, 43s) -> 2/2 ($0.683, 285s)` | **EXPLICIT-ONLY + `xhigh -> high`:** eliminated 16× SVG cost explosion; reserved for explicit Blender/MCP & complex Inkscape craft | [a6](agent1on1-a6-artist/report.md) |
| `execute-end-to-end` *(core skill #3)* | `2/2 ($0.093) -> 2/2 ($0.125, 1x load)` | `0/2 ($0.793) -> 1/2 ($0.973, 3x load)` | **KEEP (polished: load once/session):** `5/5` (100%) non-nudged recall, `0/25` FPR, `+90` tok (`25/25` single-skill across all 5 kept skills) | [a7](agent1on1-a7-execute-end-to-end/report.md), [trig](agents-v1-trigger-eval/report.md) |

---

## 0D. Final `v1.0.0` Isolated 2×2 Skill Matrix (`Luna` vs. `Sol`) & Ruthless Prune

Full permanent rejection ledger: [`docs/SKILL_EVAL_LEDGER.md`](../../docs/SKILL_EVAL_LEDGER.md) & [`manifests/skill-decisions.json`](../../manifests/skill-decisions.json) (CI-enforced).

| Skill | Status | Luna (`Ctrl -> Skill`) | Sol (`Ctrl -> Skill`) | Luna+Skill vs Sol | Report |
| --- | --- | --- | --- | --- | --- |
| `skill-creator` *(core)* | **KEEP** | `0/2 -> 2/2` (`$0.008`, `74s`) | `0/2 -> 2/2` (`$0.209`, `182s`) | **26× cheaper**, beat Sol alone | [v1-k4](v1-k4-skill-creator-polished/report.md) |
| `agent-maintainer` *(core)* | **KEEP** | `0/2 -> 2/2` (`$0.007`) | `0/2 -> 2/2` (`$0.084`) | **12× cheaper**, beat Sol alone | [h-k5](hard2x2-k5-agent-maintainer/report.md) |
| `openchamber-extension` *(ext)* | **KEEP** | `0/2 -> 2/2` (`$0.004`) | `0/2 -> 2/2` (`$0.055`) | **14× cheaper**, beat Sol alone | [h-k3](hard2x2-k3-openchamber-ext/report.md) |
| `sciencejournal-safety` *(sci)* | **KEEP (CLI guard)** | `2/2` (`$0.002 -> $0.004`) | `2/2` (`$0.029 -> $0.048`) | Consolidated zero-side-effect CLI guard | [h2](hard2x2-h2-sciencejournal/report.md) |
| `research-handoff` | **REJECTED** | `1/2 -> 2/2` (`$0.004`) | `2/2` (`$0.024 -> $0.045`, `+88%`) | No lift on Sol | [h-k6](hard2x2-k6-research-handoff/report.md) |
| `skill-discovery` | **REJECTED** | `2/2` (`$0.001 -> $0.002`) | `2/2` (`$0.022 -> $0.037`, `+68%`) | Replaced by 1 line in `AGENTS.md` | [h7](hard2x2-h7-skill-discovery/report.md) |
| `diagnosing-bugs` | **REJECTED** | `2/2` (`$0.012 -> $0.016`, `+32%` time) | `2/2` (`$0.167 -> $0.173`) | Slower & pricier on both | [h1](hard2x2-h1-diagnosing-bugs/report.md) |
| `statistical-power` *(K-Dense)* | **REJECTED** | `2/2` (`$0.005 -> $0.006`) | `2/2` (`$0.049 -> $0.058`, `+18%`) | Even Luna aced CRT/ANOVA alone | [h4](hard2x2-h4-stat-power/report.md) |
| `statistical-analysis` *(K-Dense)* | **REJECTED** | Tied (`Exact sign test`) | Tied (`$0.055 -> $0.111`, `+102%`) | Doubled Sol cost, `+60%` slower | [h5](hard2x2-h5-stat-analysis/report.md) |
| `scientific-critical-thinking` *(K-Dense)* | **REJECTED** | `2/2` (`$0.004 -> $0.004`) | `2/2` (`$0.075 -> $0.112`, `+49%`) | Both models caught >=7/8 flaws alone | [h6](hard2x2-h6-crit-review/report.md) |
| `peer-review` *(K-Dense)* | **REJECTED** | `2/2 -> 0/2` (**BROKE**) | `2/2 -> 1/2` (`+116%`) | Prose template overrode `review.json` | [h6](hard2x2-h6-crit-review/report.md) |
| `token-economy` | **REJECTED** | — | `0/8` coding; `0/2` single-skill | Rules merged into `agent-maintainer` | [trig-r1](phase4-trigger-eval-realistic/report.md) |

- **Final `v1.0.0` Non-Nudged Activation ([`v1-trigger-eval/report.md`](v1-trigger-eval/report.md)):** **20/20 (100.0%) recall**, **20/20 (100.0%) exact single-custom-skill match**, **0/20 (0.0%) hard-negative FPR**.
- **Final Standing `<available_skills>` Prompt Tax:** Global `core` (2 skills) = **`+209` tokens** (`-52%` down from `+437`); `core + extensions` = **`+306`**; `core + science` = **`+319`** (`-73%` down from `+1,165`).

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
