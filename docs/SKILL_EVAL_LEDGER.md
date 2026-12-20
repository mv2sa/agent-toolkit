# Skill Evaluation & Rejection Ledger

Permanent empirical record of every skill evaluated for `mv2sa/agent-toolkit`. Machine-enforced by CI (`tests/test_structure_and_security.py::test_rejected_skills_cannot_be_reintroduced`) against [`manifests/skill-decisions.json`](../manifests/skill-decisions.json) so unprofitable skills are never silently re-added.

## Empirical Law of Profitable Skills (360+ Live Trials Across `gpt-6-luna#high` & `gpt-6.2-sol#high`)

1. **Generic textbook/methodology skills do NOT beat control on either cheap (`luna`, `$0.10/1M`) or frontier (`sol`, `$2.00/1M`) models.** Modern reasoning models already know repro-first debugging, statistical power/assumptions, critical thinking, and handoff redaction. Adding textbook prose increases cost `+18%` to `+116%` and can actively break structured output contracts (`peer-review`: `2/2 -> 0/2` on `luna`).
2. **Skills that encode non-public institutional rules, strict engineering contracts, or deterministic CLI guard scripts deliver `0% -> 100%` lift AND `12x–20x` model-downshift arbitrage** (`luna + skill` beats `sol` alone at `$0.004–$0.008` vs `$0.055–$0.161`).

## Kept Skills (7 Total — 3 Global Core = `+296` Standing Tokens, 4 Per-Repo Profiles = `0` Global Tokens; `35/35` Non-Nudged Exact Recall, `0/35` FPR)

| Skill | Scope | Luna (`Ctrl -> Skill`) | Sol (`Ctrl -> Skill`) | Why Kept |
| --- | --- | --- | --- | --- |
| `skill-creator` | `core` (global) | `0/2 -> 2/2` (`$0.008`, `74s`, **26× cheaper** than Sol+skill!) | `0/2 -> 2/2` (`$0.209`, `16.0` vs `17.0` steps) | Controls omit trigger boundaries, `scripts/` helpers, and `evals/triggers.json` 100% of the time; 26× Luna arbitrage! |
| `agent-maintainer` | `core` (global) | `0/2 -> 2/2` (`$0.007`, `11.5` vs `14.0` steps) | `0/2 -> 2/2` (`$0.084`) | Enforces redacted telemetry + matched A/B verification; 12× Luna arbitrage vs Sol. |
| `execute-end-to-end` | `core` (global) | `2/2 ($0.093) -> 2/2 ($0.125)` | `0/2 ($0.793) -> 1/2 ($0.973)` | Callable skill replacing manual copy-paste of `prompts/master-execution-prompt.md`; 5/5 (100%) non-nudged recall, 0/25 FPR, `+90` tok, beat Sol control. |
| `openchamber-extension` | `profiles/extensions` | `0/2 -> 2/2` (`$0.004`) | `0/2 -> 2/2` (`$0.055`) | Private institutional repo rules (`omos-queues` vs deprecated `openchamber-omos-queues`, `check:sdk`); 14× Luna arbitrage. |
| `blender-modeling` | `profiles/blender` | `c1: 1/2 -> 2/2` (`$0.030`); `c2: 2/2` | `c1: 1/2 -> 2/2` (`$0.341`, `-56%` cost, `-39%` faster); `c2: 2/2` | Deterministic headless `bpy`/`bmesh` verifier (`verify_blend_mesh.py`) + CPU Cycles rule + isolated stdio Blender MCP (`0` standing tokens on `build`). |
| `clean-vector-svg` | `profiles/vector` | `c3: -30%` cost, `-41%` time; `c4: 1/2 -> 2/2` (`$0.010`) | `c3: -28%` faster; `c4: -18%` cost, `-31%` faster, `0` self-crossings | Deterministic `audit_svg_topology.py` catches all 9 real brand-mark SVG pathologies and eliminated `sol-direct` self-crossing authoring defects. |
| `sciencejournal-safety` | `profiles/science` | `2/2` *(CLI guard)* | `2/2` *(CLI guard)* | Consolidated zero-side-effect deterministic Python guards (`sj_audit_guard.py` + `sj_operator_preflight.py`); 0 global token cost. |

## Agent Decisions (5 Kept V2 Specialists, 2 Rejected & CI-Blocked)

| Agent | Status | Model & Cap | Evidence / Rationale |
| --- | --- | --- | --- |
| `@architect` | **KEEP** | `openai/gpt-6.3-astra#high` (`steps: 24`) | 2-fail escalation only (`$0` routine tax); 14% faster & fewer steps on Sol `a1` MVCC, `6/6` on `s1`. |
| `@reviewer` | **KEEP** | `github-copilot/claude-sonnet-5.5#high` (`steps: unbounded`) | Cross-family Sonnet beat same-family Sol reviewer (`-33%` time, `-41%` steps, `-25%` cost); `0/6` routine FP; drove `8/8` multi-turn. Removed fixed `steps: 40` cap, added parallel module read-batching & direct read-only `git` parity (`git rev-parse *`, `git branch --show-current`, no pipes): `21/24 (87.5%)` pass / `24/24 (100%)` complete vs `16/24 (66.7%)` control across hardened 60-trial eval (`-39%` $/pass, `-40%` steps, `0%` clean/routine FP). |
| `@security-reviewer` | **KEEP** | `github-copilot/claude-opus-5.5#medium` (`steps: unbounded`) | Faster on `a3` (`212s` vs `223s`) & `b3` (`-18%` time) for `+$0.055`; `0/6` routine FP; drove `8/8` multi-turn. Removed fixed `steps: 40` cap, added parallel module read-batching & direct read-only `git` parity: lifted 56-file `m2` `1/4 -> 3/4` (`4/4` complete, `-78%` $/pass; Opus `0/2 -> 2/2`, `100%` recall, `$0.226/pass`) & clean Opus `m4b` `0/2 -> 2/2` (`0%` FP). |
| `@explorer` | **KEEP** | `github-copilot/gpt-6-luna#high` (`steps: 20`) | Frontier-root heavy recon (`>15` files / `>100 KB` logs); faster on `a4` (`42s` vs `44s`) with structured 3-part handoff. |
| `@artist` | **KEEP (explicit-only)** | `github-copilot/gemini-4-neon#high` (`steps: 32`) | Quality-first explicit visual specialist; hosts isolated `blender_*` MCP at **0 standing tokens on `build`**. |
| `@designer` | **REJECTED (CI-blocked)** | `gemini-4-neon#high` | `+134%` Sol cost (`$0.498` vs `$0.213`, up to `$0.694`) on `a5` WCAG/ARIA/responsive dashboard with `0` pass-rate lift; redundant with Sol. |
| `@scientist` *(+ `lean-beam-mcp`)* | **REJECTED (CI-blocked, Issue #2 closed)** | `github-copilot/gpt-6.2-sol#high` | **64 real Lean 4 + Mathlib kernel-verified trials (`0` infra errors):** `sol-direct` (`build`) scored **16/16 (100%)** and won total cost in both Round 3 (`v4.33.1`: `$0.138` / `77s` vs `scientist-sol` `$0.152` / `101s` and delegated `$0.228`) and Round 4 (`v4.36.0` + `lean-beam-mcp v0.2.0`: `$0.120` / `68s` vs `scientist-beam-mcp` `$0.125` / `67s`, `sol-beam-codemode` `$0.125` / `74s` / `+165` standing tokens, and delegated `$0.212` / `+76%`). Unisolated legacy `lean-beam-mcp` adds `+4,093` tokens/turn; only `beam-1` multi-file saw modest savings (`-9%` cost / `-10%` time), and Beam drops Lean `v4.33`. Both `@scientist` and `lean-beam-mcp` discarded ([Issue #2](https://github.com/mv2sa/agent-toolkit/issues/2)). |

## Permanently Rejected Skills (Do Not Re-Add Without New Control-Beating Evidence)

| Skill | Upstream / Origin | Luna (`Ctrl -> Skill`) | Sol (`Ctrl -> Skill`) | Why Rejected |
| --- | --- | --- | --- | --- |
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
| Built-in `websearch` + `webfetch` (`control_native_web`) | **DEFAULT (Recommended)** | `+0` tok | `luna`: `8/8` (`$0.0046/pass`, `26s`); `sol`: `8/8` (`$0.1716/pass`, `64s`) | 100% pass across Dec 2026 releases (`hono@5.0.3`, `zod@4.6.7`, `@cookbook/pathkit@2.0.0`) + `d4` restraint (`0` infra errors, `$0`, no keys/quotas). `control_offline` scored `1/6` (`luna`) and `3/6` (`sol`) on `d1–d3`. ([Issue #17](https://github.com/mv2sa/agent-toolkit/issues/17)) |
| `context7` (`mcp.context7.com`) | **DROPPED FROM DEFAULT EXAMPLES** | `+437` tok (`+1,500` legacy) | `luna`: `8/8` (`$0.0039/pass`, `30s`); `sol`: **`7/8`** (`$0.1634/pass`, `61s`, `d3` timeout) | Failed Issue #17 ship gate: only non-offline arm to fail a trial (`d3_niche_pathkit2` timeout on `sol`), inflated routine `d4` cost `+8.3%` (`luna`) / `+8.8%` (`sol`) above the `<= +5%` cap via `+437` standing tokens + blanket `MUST` prompt, and hit `79.7%` 7-day keyless failure rate in Stage 0 telemetry. |
| `@neuledge/context` (`arm_local_sqlite`) | **OPTIONAL (Offline / Private Docs)** | `+6` tok | `luna`: `8/8` (`$0.0060/pass`, `34s`, `0` calls); `sol`: `8/8` (**`$0.1453/pass`, `47s`**, `17` calls) | Fastest (`-27%`) and `-15.3%` cheaper on `sol` with `-0.4%` `d4` tax and full offline/private SQLite operation, but requires manual `context add` pre-indexing and `luna` never self-discovered it (`0` calls). Not enabled globally; recommended only for air-gapped or private library workflows. |
| `llmref` (`api.llmref.org`) | **NOT RECOMMENDED AS DEFAULT** | `+418` tok | `luna`: `8/8` (`$0.0070/pass`, `41s`); `sol`: `8/8` (`$0.1265/pass`, `57s`) | Dated snapshots lagged Dec 2026 releases (`hono@4.12.25`, `zod@4.4.3`, no `pathkit`), causing double lookups (`26` MCP + `49` web calls: `9` search + `28` direct fetch + `12` Code Mode fetch) and `+52%` cost / `+58%` latency regression on `luna`. |
| `gitmcp` (`gitmcp.io/docs`) | **NOT RECOMMENDED AS DEFAULT** | `-1` (~`0`) tok | `luna`: `8/8` (`$0.0049/pass`, `32s`, **`0` calls**); `sol`: `8/8` (`$0.1257/pass`, `52s`, **`0` calls**) | Zero `<mcp_instructions>` caused `0` tool calls on both models across all `16` GitMCP trials (`8` `luna` + `8` `sol`); `sol` savings came from shifting toward Code Mode `fetch` batching (`106` Code Mode fetches + `27` direct `webfetch` vs `control_native_web`'s `38` Code Mode fetches + `80` direct `webfetch`), not GitMCP. |
| `deepwiki` (`mcp.deepwiki.com`) | **EXCLUDED (Stage 0)** | `+891` tok | Excluded from Stage 1 API-reference matrix | More than 2× Context7's standing prompt tax (3× all 3 kept global core Toolkit skills combined) with no version/branch targeting. |
| `blender-mcp` (isolated on `@artist`) | **KEEP (Per-Repo Optional, Disabled Default)** | `+0` tok on `build` | Verified isolated (`-3` tok vs baseline) | Global `blender_*` deny permission isolates all standing tokens to explicit `@artist` sessions (`benchmarks/reports/creative-mcp-isolation/summary.json`). |
| `lean-beam-mcp` | **REJECTED (Issue #2)** | `+165` Code Mode (`+4,093` legacy) | `sol-direct` `8/8` (`$0.120`) beat `codemode` (`$0.125`) & delegated (`$0.212`) | Zero pass-rate lift over plain `build` on 32 kernel-verified Lean 4.36 trials and drops Lean v4.33 support ([Issue #2](https://github.com/mv2sa/agent-toolkit/issues/2)). |
