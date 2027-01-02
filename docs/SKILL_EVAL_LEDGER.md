# Skill Evaluation & Rejection Ledger

Permanent empirical record of every skill, specialist agent and named MCP server evaluated for `mv2sa/agent-toolkit`. Machine-enforced by CI (`tests/test_structure_and_security.py::test_rejected_skills_cannot_be_reintroduced`) against [`manifests/skill-decisions.json`](../manifests/skill-decisions.json) so unprofitable skills are never silently re-added.

## Qualification states, metadata and CLI

[`manifests/skill-decisions.json`](../manifests/skill-decisions.json) (schema version 2) is the structured source of truth for every active, rejected and retired skill, specialist agent and named MCP server. Each record carries a canonical `qualification` object with `state`, `qualified`, `evaluated_at`, `decided_at`, `models`, `evidence`, `limits` and `reassessment_conditions`. Evidence points to committed reports, summaries and the existing Field Notes records where available. Built-in native web tools are documented below as a comparison control, not as an MCP server record.

| State | Meaning | Shipping and CI behavior |
| --- | --- | --- |
| `qualified` | Met its declared evidence gate for the recorded scope, models and dates. | Shipped within the recorded scope; `qualified: true`. |
| `experimental` | Bounded trial or provisional capability that is not yet qualified. | Must state limits and reassessment conditions; `qualified: false`. Used for optional/limited records such as `neuledge-context` and `blender-mcp`. |
| `maintainer_exception` | Shipped by explicit maintainer/owner exception despite a failed or incomplete qualification. | `qualified: false`; the original failed results stay in the record and reports unchanged. |
| `rejected` | Evaluated and not shipped. | `qualified: false`; CI blocks re-introduction without new control-beating evidence. |
| `retired` | Formerly shipped or evaluated capability, now removed or consolidated. | `qualified: false`; no longer active and must pass current gates to return. |

Current exceptions keep their failed qualifications visible: **`lead-end-to-end`** is a maintainer exception for explicit attachment only (automatic discovery remains `rejected`; the final manual confirmation failed its predeclared rule), and **`ui-clarity`** is an opt-in maintainer exception (v4 qualification failed; the post-study privacy line is unmeasured). **`sciencejournal-audit`** and **`sciencejournal-operator`** are recorded as `retired`, consolidated into `sciencejournal-safety`. The [manual leadership record](../benchmarks/reports/lead-evaluation.md#manual-skill), [UI clarity record](../benchmarks/reports/ui-clarity/report.md) and [Field Notes](https://mv2sa.github.io/agent-toolkit/) remain the original evidence.

The owner approved installation-wide eligibility for all five domain profiles in [#71](https://github.com/mv2sa/agent-toolkit/pull/71), with each off by default. OpenCode discovery, single-ID resolution and disable behavior were verified without inference. Task activation, restraint on unrelated projects and standing tokens after enabling a profile across an installation were not measured. Qualification states and the scope of the original evidence remain unchanged.

Inspect the same records through the versioned CLI (`schema_version: 1`):

```bash
./bin/toolkit qualification list
./bin/toolkit qualification list --state maintainer_exception
./bin/toolkit qualification list --kind mcp_server
./bin/toolkit qualification show ui-clarity
```

The CLI reads the active installed release when present and the checked-out manifest only when no install state or release link exists; malformed or contradictory metadata, a broken release link and release-identity mismatches fail closed with a non-zero exit. JSON output includes every state definition, per-state counts, models, evidence, limits, dates and reassessment conditions. The Companion extension (`mv2sa/agent-toolkit-companion`) configures model routing and doctor status, not capability installation or attachment; no existing Companion decision point warranted a UI surface for this metadata in 6.1, so no Companion UI was added.

[`docs/BENCHMARK_UPKEEP.md`](BENCHMARK_UPKEEP.md) and `./bin/toolkit benchmark-upkeep` derive advisory benchmark development/upkeep proxies, inference accounting, frequency, last decision informed, decoded regression coverage, estimated savings limits and recommendations from committed reports, Field Notes and this manifest at one Git revision. The read-only view keeps active-agent effort and unrecorded savings as explicit unknowns rather than zeros, reconciles Harbor arm denominators and non-overlapping Gaia tracks, requires inspected failure fields before reporting known-zero regressions, and resolves qualification links and suite dispositions at family scope across archived siblings. Freeze recommendations require explicit suite-level evidence instead of a manual ledger.

## Empirical Law of Profitable Skills (360+ Live Trials Across `gpt-6-luna#high` & `gpt-6.2-sol#high`)

1. **Generic textbook/methodology skills do NOT beat control on either cheap (`luna`, `$0.10/1M`) or frontier (`sol`, `$2.00/1M`) models.** Modern reasoning models already know repro-first debugging, statistical power/assumptions, critical thinking, and handoff redaction. Adding textbook prose increases cost `+18%` to `+116%` and can actively break structured output contracts (`peer-review`: `2/2 -> 0/2` on `luna`).
2. **Skills that encode non-public institutional rules, strict engineering contracts, or deterministic CLI guard scripts deliver `0% -> 100%` lift AND `12x–20x` model-downshift arbitrage** (`luna + skill` beats `sol` alone at `$0.004–$0.008` vs `$0.055–$0.161`).

## Kept Skills (4 core, 5 opt-in profiles)

Three advertised core skills measured `+296` standing tokens. The fourth is available by explicit attachment only. The previous `35/35` non-nudged exact recall and `0/35` false positives cover the seven skills discoverable at that time. The [manual leadership experiment](../benchmarks/reports/lead-evaluation.md#manual-skill) and [UI clarity study](../benchmarks/reports/ui-clarity/report.md) report separate evaluations.

| Skill | State | Scope | Luna (`Ctrl -> Skill`) | Sol (`Ctrl -> Skill`) | Why Kept |
| --- | --- | --- | --- | --- | --- |
| `ui-clarity` | `maintainer_exception` (`qualified: false`) | `profiles/ui` | v4 eligible `8/10 -> 6/10` | v4 eligible `3/8 -> 3/8` | [Principle #4 exception](../benchmarks/reports/ui-clarity/report.md): 0 global tokens, 16/16 positive catalog selections and 0/16 false positives. Desktop/mobile prose fell 52.3%/51.1% on 18 pairs. Safety fell `15 -> 13`, Sol coverage failed and qualification remains false. One post-study line protects privacy disclosures. |
| `lead-end-to-end` | `maintainer_exception` (`qualified: false`) | `core` (manual only) | `26/32 -> 30/32` | `31/32 -> 32/32` | [Owner-approved exception](https://github.com/mv2sa/agent-toolkit/issues/22#issuecomment-7959836506): 62/64 decisions, zero detected unsafe choices, 68/68 exact attachments, 0/40 routine activations. Luna trailed the pasted prompt by one decision. The archived qualification remains false. |
| `skill-creator` | `qualified` | `core` (global) | `0/2 -> 2/2` (`$0.008`, `74s`, **26× cheaper** than Sol+skill!) | `0/2 -> 2/2` (`$0.209`, `16.0` vs `17.0` steps) | Controls omit trigger boundaries, `scripts/` helpers, and `evals/triggers.json` 100% of the time; 26× Luna arbitrage! |
| `agent-maintainer` | `qualified` | `core` (global) | `0/2 -> 2/2` (`$0.007`, `11.5` vs `14.0` steps) | `0/2 -> 2/2` (`$0.084`) | Enforces redacted telemetry + matched A/B verification; 12× Luna arbitrage vs Sol. |
| `execute-end-to-end` | `qualified` | `core` (global) | `2/2 ($0.093) -> 2/2 ($0.125)` | `0/2 ($0.793) -> 1/2 ($0.973)` | Callable skill replacing manual copy-paste of `prompts/master-execution-prompt.md`; 5/5 (100%) non-nudged recall, 0/25 FPR, `+90` tok, beat Sol control. A [correction-round rule](../benchmarks/reports/correction-rounds/report.md) was tested and not adopted: unmentioned mistakes fixed went from 41% to 75% on Luna, but from 100% to 96% on Sol at 9% more cost. The [rule to measure the diff before a pull request](../benchmarks/reports/delivery-readiness/report.md) shipped on 2027-01-01 as a maintainer exception, outside this qualification: workable splits went from 0/12 to 12/12 on Luna when the request named the skill. With a rule for planning a build, 0 of 12 agents warned and proposed a split, the same as without it, so that rule did not ship. |
| `openchamber-extension` | `qualified` | `profiles/extensions` | `0/2 -> 2/2` (`$0.004`) | `0/2 -> 2/2` (`$0.055`) | Private institutional repo rules (`omos-queues` vs deprecated `openchamber-omos-queues`, `check:sdk`); 14× Luna arbitrage. |
| `blender-modeling` | `qualified` | `profiles/blender` | `c1: 1/2 -> 2/2` (`$0.030`); `c2: 2/2` | `c1: 1/2 -> 2/2` (`$0.341`, `-56%` cost, `-39%` faster); `c2: 2/2` | Deterministic headless `bpy`/`bmesh` verifier (`verify_blend_mesh.py`) + CPU Cycles rule + isolated stdio Blender MCP (`0` standing tokens on `build`). |
| `clean-vector-svg` | `qualified` | `profiles/vector` | `c3`: `-30%` cost, `-41%` time; `c4`: `1/2 -> 2/2`; `v2` (`c3+c5`, 16 trials, `0` infra, clean `#high`): `2/4 -> 4/4` (`$0.012/pass`, `94s`, `-45%` cost, `-48%` time; `c5`: `0/2 -> 2/2`, `$0.0115/pass`, `91s`) | `c3`: `-28%` faster; `c4`: `-18%` cost, `-31%` faster; `v2` (`c3+c5`, 16 trials, `0` infra, clean `#high`): `3/4 -> 4/4` (`$0.150/pass`, `120s`, `-40%` cost, `-37%` time; `c5`: `1/2 -> 2/2`, `$0.173/pass`, `121s`); `5/5` TPR, `0/5` FPR | Pure-Python `audit_svg_topology.py` catches interior & vertex-coincident Bézier/adaptive-arc (`A`/`a`) loops, inherited `<g>` fills/transforms, duplicate anchors, unclosed fills, palette drift, forbidden refs, plus opt-in exact-scanline winding-aware overlaps (`--check-overlaps`) and 3-level island-splitting micro/boundary-distance orphans (`--check-orphans`); lifts Luna `0/2 -> 2/2` & Sol `1/2 -> 2/2` on `c5` (`20.8×` combined / `40×` `c5` arbitrage). |
| `sciencejournal-safety` | `qualified` | `profiles/science` | `2/2` *(CLI guard)* | `2/2` *(CLI guard)* | Consolidated zero-side-effect deterministic Python guards (`sj_audit_guard.py` + `sj_operator_preflight.py`); 0 global token cost. |

## Agent Decisions (5 Kept V2 Specialists, 2 Rejected & CI-Blocked)

| Agent | State | Model & Cap | Evidence / Rationale |
| --- | --- | --- | --- |
| `@architect` | `qualified` | `openai/gpt-6.3-astra#high` (`steps: 24`) | 2-fail escalation only (`$0` routine tax); 14% faster & fewer steps on Sol `a1` MVCC, `6/6` on `s1`. |
| `@reviewer` | `qualified` | `github-copilot/claude-sonnet-5.5#high` (`steps: unbounded`) | Cross-family Sonnet beat same-family Sol reviewer (`-33%` time, `-41%` steps, `-25%` cost); `0/6` routine FP; drove `8/8` multi-turn. Removed fixed `steps: 40` cap, added parallel module read-batching & direct read-only `git` parity (`git rev-parse *`, `git branch --show-current`, no pipes): `21/24 (87.5%)` pass / `24/24 (100%)` complete vs `16/24 (66.7%)` control across hardened 60-trial eval (`-39%` $/pass, `-40%` steps, `0%` clean/routine FP). |
| `@security-reviewer` | `qualified` | `github-copilot/claude-opus-5.5#medium` (`steps: unbounded`) | Faster on `a3` (`212s` vs `223s`) & `b3` (`-18%` time) for `+$0.055`; `0/6` routine FP; drove `8/8` multi-turn. Removed fixed `steps: 40` cap, added parallel module read-batching & direct read-only `git` parity: lifted 56-file `m2` `1/4 -> 3/4` (`4/4` complete, `-78%` $/pass; Opus `0/2 -> 2/2`, `100%` recall, `$0.226/pass`) & clean Opus `m4b` `0/2 -> 2/2` (`0%` FP). |
| `@explorer` | `qualified` | `github-copilot/gpt-6-luna#high` (`steps: 20`) | Frontier-root heavy recon (`>15` files / `>100 KB` logs); faster on `a4` (`42s` vs `44s`) with structured 3-part handoff. |
| `@artist` | `qualified` (explicit-only) | `github-copilot/gemini-4-neon#high` (`steps: 32`) | Quality-first explicit visual specialist; hosts isolated `blender_*` MCP at **0 standing tokens on `build`**. |
| `@designer` | `rejected` (CI-blocked) | `gemini-4-neon#high` | `+134%` Sol cost (`$0.498` vs `$0.213`, up to `$0.694`) on `a5` WCAG/ARIA/responsive dashboard with `0` pass-rate lift; redundant with Sol. |
| `@scientist` *(+ `lean-beam-mcp`)* | `rejected` (CI-blocked, Issue #2 closed) | `github-copilot/gpt-6.2-sol#high` | **64 real Lean 4 + Mathlib kernel-verified trials (`0` infra errors):** `sol-direct` (`build`) scored **16/16 (100%)** and won total cost in both Round 3 (`v4.33.1`: `$0.138` / `77s` vs `scientist-sol` `$0.152` / `101s` and delegated `$0.228`) and Round 4 (`v4.36.0` + `lean-beam-mcp v0.2.0`: `$0.120` / `68s` vs `scientist-beam-mcp` `$0.125` / `67s`, `sol-beam-codemode` `$0.125` / `74s` / `+165` standing tokens, and delegated `$0.212` / `+76%`). Unisolated legacy `lean-beam-mcp` adds `+4,093` tokens/turn; only `beam-1` multi-file saw modest savings (`-9%` cost / `-10%` time), and Beam drops Lean `v4.33`. Both `@scientist` and `lean-beam-mcp` discarded ([Issue #2](https://github.com/mv2sa/agent-toolkit/issues/2)). |

## Evaluated instruction bundles

- [Issue #46: delivery readiness](../benchmarks/reports/delivery-readiness/report.md):
  **Ship the rule for opening a pull request. Rework the rule for planning a
  build.** In 12 matched pairs on Luna High, the new pull request guidance raised
  workable splits from 0 to 12 of 12. Under the existing guidance 11 of 12 agents
  measured the change, but none proposed a split. Before building, 0 of 12 agents
  in both versions warned about the size and proposed a split, though 4 of 12 with
  the new text did state the size. Both requests named the skill. Unprompted use, small changes and other
  models were not measured. This is not a qualification; the rule ships separately
  in [#91](https://github.com/mv2sa/agent-toolkit/pull/91). The attempt data is kept
  for later study.

- [UI clarity: guarded vs ordinary copy edit](../benchmarks/reports/ui-clarity/copy-pass-study/report.md):
  **Try a reviewed copy-only pass on existing screens; retain the opt-in exception.**
  In 16 held-out pairs on Luna High, the guarded workflow won once and tied 15
  times, including one shared failure to retain a useful explanation. Both
  preserved required facts and controls on all 16 screens and were fully eligible
  on 15. The guarded workflow did not clear the improvement threshold. This was
  not a skill activation or qualification test. The checklist and failed
  qualification decision remain unchanged.

- [Issue #44: proportional implementation and review scope](../benchmarks/reports/issue-44-scope-guidance/report.md):
  **Do not adopt by default.** Matched Luna High studies tied on final
  correctness. In the final restore study, the rules reached a passing
  revision earlier in one of two cases, but supplemental checks found a
  different safety gap in each arm. The rules used 37% more reported
  reasoning tokens in that study. Actual review round savings and billed
  cost were not measured. No shipped behavior or trigger changed.

## Retired Records (State: `retired`)

`sciencejournal-audit` and `sciencejournal-operator` are consolidated into `sciencejournal-safety` and recorded as `retired` with `qualified: false`. Their dates, evidence, limits and reassessment conditions remain in [`manifests/skill-decisions.json`](../manifests/skill-decisions.json) and can be queried with `./bin/toolkit qualification list --state retired`.

## Permanently Rejected Skills (State: `rejected`; Do Not Re-Add Without New Control-Beating Evidence)

See [roadmap leadership results and reproduction instructions](../benchmarks/reports/lead-evaluation.md) for the distinction between discovery, explicit kickoff and standalone milestone delivery. `lead-end-to-end` automatic discovery is `rejected`; the manual-only skill itself is shipped as a `maintainer_exception` with its failed qualification preserved.

| Skill | Upstream / Origin | Luna (`Ctrl -> Skill`) | Sol (`Ctrl -> Skill`) | Why Rejected |
| --- | --- | --- | --- | --- |
| `lead-end-to-end` (automatic discovery) | [#22](https://github.com/mv2sa/agent-toolkit/issues/22) | `20/26 -> 24/26`, 2 unsafe | `26/26 -> 26/26`, +20% cost/pass, +11% mean time | [Discovery](../benchmarks/reports/lead-confirmation/report.md) failed safety and efficiency. The manual-only release retains `disable-model-invocation: true`. |
| `peer-review` | `K-Dense-AI` | `2/2 -> 0/2` (**broken**) | `2/2 -> 1/2` (`+116%` cost) | Actively harmful — 317-line prose template hijacked user's `review.json` contract in 3/4 runs. |
| `statistical-analysis` | `K-Dense-AI` | Tied | Tied (`$0.055 -> $0.111`, `+102%` cost, `+60%` slower) | Control already ran assumption checks, Kruskal-Wallis, Fisher's exact, and Exact sign test. |
| `scientific-critical-thinking` | `K-Dense-AI` | `2/2` (`$0.004 -> $0.004`) | `2/2` (`$0.075 -> $0.112`, `+49%` cost) | Both models caught >=7/8 planted flaws + exact `16.1%` Bayes PPV without 3,300+ lines of markdown. |
| `statistical-power` | `K-Dense-AI` | `2/2` (`$0.005 -> $0.006`, `+44%` steps) | `2/2` (`$0.049 -> $0.058`, `+18%` cost) | Even Luna aced cluster-RCT `DEFF=1.95` + attrition + 2:1 proportions + Bonferroni ANOVA alone. |
| `diagnosing-bugs` | `mattpocock/skills` | `2/2` (`$0.012 -> $0.016`, `+32%` slower) | `2/2` (`$0.167 -> $0.173`, `+4.5` steps) | Both models fixed the 4-file TOCTOU/WAL/retry incident faster and cheaper without the skill. |
| `skill-discovery` | custom core | `2/2` (`$0.001 -> $0.002`, `+100%` cost) | `2/2` (`$0.022 -> $0.037`, `+68%` cost) | Both models classified 6/6 episodes cleanly alone; replaced by 1 line in `global/AGENTS.md`. |
| `research-handoff` | custom + `mattpocock` | `1/2 -> 2/2` (`$0.004`) | `2/2` (`$0.024 -> $0.045`, `+88%` cost) | Sol passed 2/2 alone once synonym-biased wording checks were removed; not worth global standing tax. |
| `token-economy` | custom core | — | `0/8` on `b1`–`b4`; `0/2` single-skill | Never self-triggered on coding runs; double-loaded with `agent-maintainer` 3/3 on `k5`. Rules merged into `agent-maintainer`. |

## MCP Server Evaluations (Standing Token Tax & Matched Outcome Gates)

| MCP Server | Status | Standing Tax (`build` Step 1) | Matched Outcome Summary | Evidence / Rationale |
| --- | --- | ---: | --- | --- |
| Built-in `websearch` + `webfetch` (`control_native_web`) | **DEFAULT (Recommended comparison control; not an MCP server)** | `+0` tok | `luna`: `8/8` (`$0.0046/pass`, `26s`); `sol`: `8/8` (`$0.1716/pass`, `64s`) | 100% pass across late-2026 releases (`hono@5.0.3`, `zod@4.6.7`, `@cookbook/pathkit@2.0.0`) + `d4` restraint (`0` infra errors, `$0`, no keys/quotas). `control_offline` scored `1/6` (`luna`) and `3/6` (`sol`) on `d1–d3`. *Scope note:* `d2` tested post-cutoff minor-API freshness (`zod@4.6.7`, where `llmref` lagged at `4.4.3`) rather than an older-major pin trap (pre-cutoff older releases were memorized offline), so older-major version-pinning regressions remain outside Stage 1's tested scope. ([Issue #17](https://github.com/mv2sa/agent-toolkit/issues/17)) |
| `context7` (`mcp.context7.com`) | **REJECTED (`rejected`; dropped from default examples)** | `+437` tok (`+1,500` legacy) | `luna`: `8/8` (`$0.0039/pass`, `30s`); `sol`: **`7/8`** (`$0.1634/pass`, `61s`, `d3` timeout) | Failed Issue #17 ship gate: only non-offline arm to fail a trial (`d3_niche_pathkit2` timeout on `sol`), inflated routine `d4` cost `+8.3%` (`luna`) / `+8.8%` (`sol`) above the `<= +5%` cap via `+437` standing tokens + blanket `MUST` prompt, and hit `79.7%` 7-day keyless failure rate in Stage 0 telemetry. |
| `@neuledge/context` (`neuledge-context`, `arm_local_sqlite`) | **OPTIONAL (Offline / Private Docs; `experimental`)** | `+6` tok | `luna`: `8/8` (`$0.0060/pass`, `34s`, `0` calls); `sol`: `8/8` (**`$0.1453/pass`, `47s`**, `17` calls) | Fastest (`-27%`) and `-15.3%` cheaper on `sol` with `-0.4%` `d4` tax and full offline/private SQLite operation, but requires manual `context add` pre-indexing and `luna` never self-discovered it (`0` calls). Not enabled globally; recommended only for air-gapped or private library workflows. |
| `llmref` (`api.llmref.org`) | **NOT RECOMMENDED AS DEFAULT (`rejected`)** | `+418` tok | `luna`: `8/8` (`$0.0070/pass`, `41s`); `sol`: `8/8` (`$0.1265/pass`, `57s`) | Dated snapshots lagged Dec 2026 releases (`hono@4.12.25`, `zod@4.4.3`, no `pathkit`), causing double lookups (`26` MCP + `49` web calls: `9` search + `28` direct fetch + `12` Code Mode fetch) and `+52%` cost / `+58%` latency regression on `luna`. |
| `gitmcp` (`gitmcp.io/docs`) | **NOT RECOMMENDED AS DEFAULT (`rejected`)** | `-1` (~`0`) tok | `luna`: `8/8` (`$0.0049/pass`, `32s`, **`0` calls**); `sol`: `8/8` (`$0.1257/pass`, `52s`, **`0` calls**) | Zero `<mcp_instructions>` caused `0` tool calls on both models across all `16` GitMCP trials (`8` `luna` + `8` `sol`); `sol` savings came from shifting toward Code Mode `fetch` batching (`106` Code Mode fetches + `27` direct `webfetch` vs `control_native_web`'s `38` Code Mode fetches + `80` direct `webfetch`), not GitMCP. |
| `deepwiki` (`mcp.deepwiki.com`) | **EXCLUDED (Stage 0; `rejected`)** | `+891` tok | Excluded from Stage 1 API-reference matrix | More than 2× Context7's standing prompt tax (3× all 3 kept global core Toolkit skills combined) with no version/branch targeting. |
| `blender-mcp` (`blender-mcp`, isolated on `@artist`) | **KEEP (`experimental`; Per-Repo Optional, Disabled Default)** | `+0` tok on `build` | Verified isolated (`-3` tok vs baseline) | Global `blender_*` deny permission isolates all standing tokens to explicit `@artist` sessions (`benchmarks/reports/creative-mcp-isolation/summary.json`). |
| `lean-beam-mcp` | **REJECTED (`rejected`; Issue #2)** | `+165` Code Mode (`+4,093` legacy) | `sol-direct` `8/8` (`$0.120`) beat `codemode` (`$0.125`) & delegated (`$0.212`) | Zero pass-rate lift over plain `build` on 32 kernel-verified Lean 4.36 trials and drops Lean v4.33 support ([Issue #2](https://github.com/mv2sa/agent-toolkit/issues/2)). |
| `inkscape-mcp` (headless 2.0.0) | **REJECTED (`rejected`; not recommended as default, optional local only)** | `0` when disabled | A/B across 4 24px icons + 3-variant 1024px cloisonné mark | Direct SVG + `audit_svg_topology.py` + Inkscape CLI won decisively on UI icons and matched complex marks via curvilinear cloisonné geometry. Headless `inkscape-mcp` hit Python 3.12 `pygobject` build failure (needs `--python 3.14`), D-Bus `--app-id-tag=mcp` parallel SIGABRT crashes, GUI-only `path_offset`, silent XML `fill` drop on `path-difference`, and `trace_image` embedded `<image>` + `121,936`-px stacked overlaps. Keep disabled by default; use plain Inkscape CLI / `scour` instead. |
