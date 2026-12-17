# Changelog

All notable changes to `mv2sa/agent-toolkit` are documented here.

## [Unreleased]
### Added
- **Shared `@mv2sa` PR intake & automatic `needs:benchmark` labelers (`.github/workflows/pr-intake.yml`, `.github/workflows/benchmark-label.yml`):** Wired up the pinned reusable `mv2sa/.github` PR intake workflow (`size:XS`–`size:XXL` with `extra-size-excludes` for `benchmarks/reports/` and `benchmarks/uv.lock` alongside code changes, `review:*`, `human:*`, `needs:issue`, `needs:remove-media`, and SHA-bound `mv2sa/review-gate` status provenance) alongside the checkout-free SHA-pinned `benchmark-label.yml` workflow (`needs:benchmark` / `benchmark:exempt`), enabled via a scoped repository Actions policy (`pull_request_target` + `workflow_dispatch`), with offline CI security and path-matching coverage in `tests/test_structure_and_security.py`.
- **`toolkit model` CLI (`list` / `set` / `clear`) & companion contract:** Added `bin/toolkit model` (`schema_version: 1`) to list dynamically discovered release agents and atomically set or clear default and per-agent model overrides in `0600` `~/.config/agent-toolkit/machine.local.jsonc` + `~/.config/opencode/opencode.json` (with drift preflight, symlink refusal, and transactional overlay rollback). Linked the OpenChamber UI companion repo [`mv2sa/agent-toolkit-companion`](https://github.com/mv2sa/agent-toolkit-companion) and added cross-repo sync governance in `AGENTS.md`, `CONTRIBUTING.md`, `.github/PULL_REQUEST_TEMPLATE.md`, and `.github/copilot-instructions.md`.

### Changed
- **Unbounded deep reviewers, parallel module read-batching & read-only Git parity (`agents/reviewer.md`, `agents/security-reviewer.md`, `tests/test_structure_and_security.py`, `benchmarks/reports/reviewer-unbounded-eval/report.md`):** Removed the fixed `steps: 40` frontmatter cap from `@reviewer` and `@security-reviewer` (matching native OpenCode V2 `build`/`plan` and preventing mid-audit truncation and OpenCode `#56250` final-step assistant-prefill 400s on large milestone diffs), added parallel per-module read-batching guidance, updated the fail-closed `INCOMPLETE` trigger wording for external limits, added strictly read-only `git rev-parse *` and `git branch --show-current` shell permissions plus direct-git (no pipes/non-git shell utility) guidance (eliminating false `Permission denied: shell` `INCOMPLETE` aborts when reviewers combine branch/ref checks or pipe to `head`/`tail`/`wc`), and enforced unbounded reviewer frontmatter alongside `[16, 40]` bounds on `@architect`, `@explorer`, and `@artist` in offline CI. Verified across a hardened 60-trial randomized interleaved benchmark (`0` infra errors, pinned control SHA `de6b5c14eb41`, allowlisted trial env, read-only coordinator permissions, path-stripped finding-local scoring): `treatment_unbounded_batched` scored **`21/24 (87.5%)`** pass / **`23/24 (95.8%)`** complete (`$0.228/pass`, `9.9` steps, `84.5s`) vs `13/24 (54.2%)` pass / `17/24 (70.8%)` complete (`$0.512/pass`, `16.5` steps, `110.5s`, `1` step-cap hit) for `control_steps40` (`-55%` overall $/pass, `-40%` steps, `-24%` time; 3-arm milestone ladder `50.0% -> 66.7% -> 83.3%`, dual-review `m3` `1/4 -> 3/4` with `4/4` complete & `-76%` $/pass, `0%` clean/routine FP). Users can still set local per-agent `agents.<id>.steps` caps in `machine.local.jsonc`.
- **Deep dual-pass milestone review & `steps: 40` reviewer caps (`global/AGENTS.md`, `agents/reviewer.md`, `agents/security-reviewer.md`, `skills/core/execute-end-to-end/SKILL.md`, `prompts/master-execution-prompt.md`):** Raised `@reviewer` and `@security-reviewer` V2 `steps` caps from `20` to `40` (within `[16, 40]` CI bounds), replaced the hard `<=30`-line truncation rule with concise one-block-per-defect reporting, switched to one complete merge-base candidate file list (including in-scope pending edits and untracked additions without silently falling back to `git diff HEAD`), added module-grouped reading + single-pass sibling-defect sweeps + explicit `COMPLETE`/`LGTM`/`INCOMPLETE` coverage confirmations, and enabled dual `@reviewer` + `@security-reviewer` (`2` calls) on large milestone PRs (`>1,500` LOC or `>10` changed files) while keeping routine diffs (`<=1,500` LOC and `<=10` files) at `0` calls (trivial) or `<=1` reviewer call.
- **Provider-agnostic defaults (`configs/base.jsonc` & `agents/*.md`):** Removed hardcoded `model:` fields from `configs/base.jsonc` and all 5 specialist agents (`architect`, `reviewer`, `security-reviewer`, `explorer`, `artist`) so subagents automatically inherit the user's active OpenCode session model out of the box. Optional cross-family model routing now lives in `configs/examples/` (`agents.<id>.model`) and user-local `~/.config/agent-toolkit/machine.local.jsonc`, while benchmark-pinned models live under `default_agent_models` in `benchmarks/configs/arms.json`.
- **Public-repo principles & governance:** Added root `AGENTS.md`, `.github/PULL_REQUEST_TEMPLATE.md`, expanded `CONTRIBUTING.md`, and CI guards in `tests/test_structure_and_security.py` enforcing provider-agnostic defaults and blocking third-party migration / personal-patch baggage in runtime code, configs, and `README.md`.
- **Made `skills/core/execute-end-to-end/SKILL.md` and `prompts/master-execution-prompt.md` fully cross-harness portable** (OpenCode, Claude Code, Codex, Copilot, Antigravity, and other Agent Skills clients), removing OpenCode/OpenChamber-only tool names and the stale `@designer` reference while preserving the exact verified trigger frontmatter.

### Fixed
- **Subagent `steps` cap headroom against OpenCode `#56250`:** Raised specialist V2 `steps` caps from `8/8/8/10/18` to `20/20/20/24/32` (`reviewer`, `security-reviewer`, `explorer`, `architect`, `artist`) and enforced the `[16, 40]` positive integer bounds in `tests/test_structure_and_security.py`. This keeps finite runaway protection intact while preventing normal reviews and escalations from hitting OpenCode's final-step `MAX_STEPS_PROMPT` assistant-prefill HTTP `400` crash on models that forbid assistant prefill (`anomalyco/opencode#56250`), with zero standing prompt token or permission changes.
- **Pure native OpenCode V2 configs & validated policy schema:** Migrated `configs/base.jsonc` (`agent` -> `agents` with `disabled: true`) and `configs/examples/` (`snapshots`, `update`, `mcp.servers.*.disabled`, valid V2 `policies`, `context7`, and global `blender_*` deny permission for 0-token `@artist` MCP isolation); added offline CI schema checks in `tests/test_structure_and_security.py`.
- **Bind-mount alias matching & Git worktree exclude resolution:** `attach`, `detach`, and `doctor --repo` now match repositories by canonical `(st_dev, st_ino)` in addition to resolved path string (fixing false-positive leak errors on bind mounts), and `_update_git_exclude` resolves `info/exclude` via `git rev-parse --git-path info/exclude` while preserving the union of managed paths across shared-gitdir worktrees.
- **Shadowing config detection & dry-run preflight:** `install --dry-run` now validates `machine.local.jsonc`, rendered-config drift, V2 policy syntax, and shadowing `opencode.jsonc`; `doctor` flags sibling `opencode.jsonc` and invalid V2 `policies` as blocking issues, warns on legacy `config.json`, and verifies `opencode debug config --standalone` loads the rendered `opencode.json` (stripped third-party migration hardcoding introduced briefly in #4).
- **Safer uninstall ergonomics:** Added `toolkit uninstall --detach-all` and surfaced `remaining_attachments` plus `rollback` guidance in `uninstall` output.

### Evaluated & Rejected
- **Round 5 Gaia 7-persona reviewer evaluation (`benchmarks/scripts/run_gaia_persona_eval.py`, `benchmarks/reports/gaia-persona-review-eval/report.md`, `312` live paired trials, `0` infra errors, `0/48` clean-diff FPs):**
  - Compared 4 arms across `claude-sonnet-5.5#high`, `gpt-6.2-sol#high`, and `gpt-6-luna#high` (`k=2`) on 10 frozen Gaia PR diffs (`41` blocking defects across all 7 domains + `2` clean FP controls) and 72 Track 2 End-to-End Review → Fix → Held-Out Gaia Jest + Semantic UI/Contract Verification trials.
  - **7-persona review prose (`arm_b_7personas`) failed to beat the adapted regular reviewer baseline (`arm_a_regular`):** `53/60 (88.3%)` vs `55/60 (91.7%)` at `2.1×` cost (`$0.141` vs `$0.065`/pass) and `+43%` latency (`60s` vs `42s`).
  - **Compact persona-free Gaia contract checklist (`arm_c_flat_checks`) won cleanly:** **`60/60 (100.0%)`**, **`98.8%` blocking recall** (`+50.0 pp` on `design` vs control), **`100.0%` precision**, **`$0.092`/pass** (`$0.044`/pass on Sonnet — cheaper than control; `$0.016`/pass on Luna beating both Sonnet and Sol controls), and **won Track 2 E2E (`13/18 = 72.2%`, `$0.367`/pass)**.
  - **Council prompted to delegate 7 persona subagents (`arm_d_7subagents`) rejected for routine PRs:** `60/60 (100.0%)` (`98.1%` recall; `48/48` on completed 7-persona panels at `$0.391`/pass, `12/12` when Sonnet skipped delegation) at **`3.5×` pooled cost (`$0.320`/pass)** and lower Track 2 E2E (`12/18 = 66.7%`, `$0.694`/pass).
- **Round 4 `lean-beam-mcp` (`v0.2.0`, Lean `v4.36.0` + Mathlib) workstation benchmark (`benchmarks/reports/round4-lean-beam-mcp/report.md`, [Issue #2](https://github.com/mv2sa/agent-toolkit/issues/2) closed `not planned`):**
  - Measured standing MCP token tax on `build`: unisolated legacy `+4,093`, Code Mode `+165` (`-96%`), isolated on `@scientist` `+0`.
  - Across 32 kernel-verified trials (`beam-1` multi-file repair, `beam-2` large calculus file, `beam-3` IMO 1988 P6 Vieta Jumping, `beam-4` IMO 2019 P1), `sol-direct` (`build` on `gpt-6.2-sol#high`) scored **8/8 (100%)** at **`$0.120`/pass** (`68s`), beating overall cost vs `scientist-beam-mcp` (`$0.125`, `67s`), `sol-beam-codemode` (`$0.125`, `74s`), and `sol-delegated-beam-mcp` (`$0.212`, `+76%`).
  - Permanently marked `@scientist` as **`rejected`** (CI-blocked) in `manifests/skill-decisions.json` & `docs/SKILL_EVAL_LEDGER.md`, discarded `benchmarks/configs/scientist-candidate.md` and `lean-beam-mcp`, and closed Issue #2.

## [1.2.1] - 2026-12-13
### Fixed
- **`bin/toolkit attach --profile` dynamic profile support:** Removed stale hardcoded `choices=["science", "extensions"]` so `vector` (`clean-vector-svg`), `blender` (`blender-modeling`), and future profiles under `skills/profiles/` attach cleanly; added path-traversal validation in `lib/toolkit/installer.py` and CLI regression coverage in `tests/test_toolkit_cli.py`.

### Added
- **All-7-skills non-nudged trigger eval (`benchmarks/reports/v1.2-trigger-eval-all7/report.md`):** Verified **35/35 (100.0%)** natural recall, **35/35 (100.0%)** exact single-custom-skill match, **0/35 (0.0%)** hard-negative FPR, and `0` errors across all 3 core + 4 profile skills (`+296` global core standing tokens).
- **Real Lean 4 `v4.33.1` + Mathlib workstation `@scientist` benchmark (`benchmarks/scripts/run_lean4_scientist_eval.py`, `benchmarks/reports/round3-lean4-scientist/report.md`, [Issue #2](https://github.com/mv2sa/agent-toolkit/issues/2)):** 32 kernel-verified trials (`#print axioms ⊆ {propext, Classical.choice, Quot.sound}`, zero web access) across 4 non-Mathlib-lookup theorems (`lean-1`–`lean-4`). `sol-direct` (`build` on `gpt-6.2-sol#high`) won every metric (`8/8`, `$0.138`/pass, `77s`, `11.4` steps) over `scientist-sol` (`8/8`, `$0.152`, `101s`, `19.4` steps), `sol-only-scientist-sol` (`8/8`, `$0.228`, `105s`, `27.1` steps), and `scientist-neon` (`8/8`, `$0.269`, `112s`); `@scientist` remains unshipped.

## [1.2.0] - 2026-12-13
### Added
- **Per-repo profile `skills/profiles/blender/blender-modeling/`** (headless `bpy`/`bmesh` pipeline + deterministic `scripts/verify_blend_mesh.py` + isolated stdio `scripts/blender_mcp_server.py`): proved **0 standing MCP token tax on `build`** (`10,982` vs `10,985`) via V2 `blender_*: deny` global + `allow` on `@artist`, and lifted `c1-blender-enclosure` **`1/2 -> 2/2`** on both `luna` (`$0.030`/pass) and `sol` (`$0.341`/pass, `-56%` cost, `-39%` faster).
- **Per-repo profile `skills/profiles/vector/clean-vector-svg/`** (pure-Python `scripts/audit_svg_topology.py` catching self-crossings, duplicate anchors, zero-length chords, unclosed fills, stray specks, duplicate shapes, out-of-viewBox clipping, palette drift, and forbidden elements): `-28%` faster on `c3`, `-31%` faster & `-18%` cheaper on `c4` on `sol`, and eliminated `sol-direct` self-crossing SVG authoring bugs.
- **CI-enforced rejected-agent ledger** in `manifests/skill-decisions.json` and `tests/test_structure_and_security.py`.

### Changed
- **Upgraded all 5 kept specialist agents (`agents/*.md`) to pure OpenCode V2 frontmatter** (`model: provider/id#variant`, ordered `permissions:` lists, native `steps:` caps):
  - `@reviewer`: switched to cross-family **`github-copilot/claude-sonnet-5.5#high`** (`steps: 8`), beating same-family `gpt-6.2-sol` by `-33%` time, `-41%` steps, and `-25%` cost.
  - `@security-reviewer` (`claude-opus-5.5#medium`, `steps: 8`): added exploit-chain contract (`212s` vs `223s` direct on `a3`).
  - `@architect` (`openai/gpt-6.3-astra#high`, `steps: 10`): added mandatory adversarial stress-test invariant + 3-line escalation brief.
  - `@explorer` (`gpt-6-luna#high`, `steps: 8`): added parallel search batching + strict 3-part handoff (`42s` vs `44s` direct on `a4`).
  - `@artist` (`gemini-4-neon#high`, `steps: 18`, `blender_*: allow`): explicit-only quality-first visual specialist with early deliverable export.

### Removed
- **Pruned `@designer` (`agents/designer.md`)** and permanently recorded in `manifests/skill-decisions.json` (`+134%` Sol cost on `a5` with `0` pass-rate lift; redundant with `sol`).
- Deferred `@scientist` in [Issue #2](https://github.com/mv2sa/agent-toolkit/issues/2) pending real Lean 4 + Mathlib workstation benchmarks.

## [1.1.0] - 2026-12-13
### Added
- **Core skill `skills/core/execute-end-to-end/`** (callable packaging of `prompts/master-execution-prompt.md` + `scripts/check_delivery_state.py` + `evals/triggers.json`), eliminating manual prompt copy-paste. Verified at **25/25 (100.0%) non-nudged exact single-skill recall** (`5/5` on `execute-end-to-end`), **0/25 (0.0%) hard-negative FPR**, `+90` standing tokens (3 global core skills = `+299` tokens total), and beat `sol` control (`0/2 -> 1/2`) on 3-turn `a7-execute-end-to-end` (polished to load once per session and always emit explicit Verified vs Limitations sections).
- **Isolated 1-on-1 individual specialist ablations (`a1`–`a6`, `Luna` & `Sol`, `agent_files` support in `opencode_bench.py`, 56 Harbor trials + 50 trigger evals, 0 infra errors):**
  - Caught a **16× cost / 6.6× latency explosion** on `@artist` (`gemini-4-neon#xhigh`: `$0.683` / `285s` vs `sol` direct `$0.043` / `43s` on SVGs) and **2.3× cost overhead** on `@designer` (`$0.498` vs `$0.213` on WCAG/ARIA/responsive dashboard).
  - `@architect` ran **14% faster** (`128s` vs `148s`) and in fewer steps on `sol`; `@security-reviewer` ran faster on both `luna` and `sol` (`+$0.048` on `sol`); `@explorer` beat `sol` direct on clean repeat (`$0.044` vs `$0.055`, `43s` vs `46s`).

### Changed
- **Made `@designer` and `@artist` explicit-request-only** in `global/AGENTS.md` (eliminating unrequested `$0.50–$0.68` Gemini delegations on routine HTML/SVG edits) and lowered `agents/artist.md` from `variant: xhigh -> high` (focusing `@artist` on explicit Blender 3D / isolated Blender MCP & complex Inkscape craft).
- **Refined `@explorer` in `global/AGENTS.md`:** trigger only when root `build` is on a frontier model (skip when `build` is already `gpt-6-luna`).

## [1.0.1] - 2026-12-13
### Added
- **End-of-run GitHub issue proposal governance for new agents & skills:**
  - Updated `global/AGENTS.md`, `skills/core/skill-creator/SKILL.md`, and `skills/core/agent-maintainer/SKILL.md` so sessions suggest new skills/agents at the end of a run with clear success criteria and concrete `luna`/`sol` benchmark targets, and ask before opening a GitHub issue in `mv2sa/agent-toolkit`.
  - Added `.github/ISSUE_TEMPLATE/new-skill-proposal.yml`, `.github/ISSUE_TEMPLATE/new-agent-proposal.yml`, `.github/ISSUE_TEMPLATE/config.yml`, `CONTRIBUTING.md`, and offline CI template verification in `tests/test_structure_and_security.py`.

## [1.0.0] - 2026-12-13
### Changed (Ruthless 2×2 Luna & Sol Skill Pruning + Permanent Rejection Ledger)
- **Isolated 2×2 skill benchmarks (`gpt-6-luna#high` vs `gpt-6.2-sol#high` × `control` vs `skill`, 84+ paired trials, 0 infra errors):**
  - Proved an empirical law: generic textbook/methodology skills do not beat control on either `luna` or `sol` (`+18%` to `+116%` cost; K-Dense `peer-review` broke structured JSON output `2/2 -> 0/2` on `luna`).
  - Proven skills encoding non-public institutional rules or strict engineering contracts all achieved **`0/2 -> 2/2` on BOTH `luna` AND `sol`** with **`12×–26×` Luna-vs-Sol price arbitrage**:
    - `skill-creator` (`core`, polished Step 4): `luna` `0/2 -> 2/2` (`$0.008`/pass, `74s`) vs `sol` control `0/2` (`$0.191`) and `sol + skill` `2/2` (`$0.209`, `182s`) — **26× cheaper, 2.5× faster**.
    - `agent-maintainer` (`core`): `luna` `0/2 -> 2/2` (`$0.007`/pass) vs `sol` control `0/2` (`$0.147`) and `sol + skill` `2/2` (`$0.084`) — **12× cheaper**.
    - `openchamber-extension` (`profiles/extensions`): `luna` `0/2 -> 2/2` (`$0.004`/pass) vs `sol` control `0/2` (`$0.079`) and `sol + skill` `2/2` (`$0.055`) — **14× cheaper**.
- **Pruned 8 unprofitable/redundant skills & logged permanently:** Removed `skill-discovery` (replaced by 1 bullet in `global/AGENTS.md`), `research-handoff`, `diagnosing-bugs`, `statistical-power`, `statistical-analysis`, `scientific-critical-thinking`, `peer-review`, and consolidated `sciencejournal-audit` + `sciencejournal-operator` into one lean per-repo guard `skills/profiles/science/sciencejournal-safety/`.
- **Permanent CI-enforced rejection ledger:** Added `manifests/skill-decisions.json` + `docs/SKILL_EVAL_LEDGER.md` and a CI guard (`tests/test_structure_and_security.py`) blocking silent re-introduction of rejected skills.
- **Final lean activation (`v1-trigger-eval`, 4 kept skills, zero meta-nudges):** **20/20 (100.0%) recall**, **20/20 (100.0%) exact single-skill precision**, **0/20 (0.0%) hard-negative FPR**, and **-52% core standing prompt overhead** (`+437 -> +209` tokens for 2 global core skills; science profile `-73%` from `+1,165 -> +319` tokens).

## [0.6.0] - 2026-12-13
### Changed (Data-Driven Skill Tuning & Proper No-Hint Skill Benchmarks)
- **Pruned `skills/core/token-economy` (global core skills reduced `5 -> 4`):** Folded its unique prompt-cache prefix and lean-output heuristics into `skills/core/agent-maintainer/SKILL.md` after non-nudged activation and `k5` outcome benchmarks proved `token-economy` had `0/8` activations on `b1`–`b4` and `0/2` single-skill specificity (co-firing with `agent-maintainer` on `3/3` `k5` trials). Reduced standing core `<available_skills>` overhead by **-15%** (`+437 -> +371` tokens) and lifted exact single-custom-skill match to **25/25 (100.0%)**.
- **Fixed `skills/core/skill-creator/SKILL.md` authoring loop:** Instructed skill authors to ship a starter `evals/triggers.json` (positive + negative cases) and forbade spawning nested live `opencode` LLM loops during authoring. On no-hint `k4-skill-creator-quality`, this cut steps **-92%** (`151 -> 12.7`), cost **-79%** (`$0.631 -> $0.135`), and lifted pass rate **`0/3 -> 3/3`** (vs `0/3` no-skill control).
- **Tightened `skills/profiles/science/sciencejournal-operator/SKILL.md` exclusions:** Eliminated co-activation with `sciencejournal-audit` (`p17` and `k2`).
- **Upgraded skill benchmarks (`k1`–`k6` + non-nudged `N=25/25` hard-negative trigger eval):** Removed prompt hints and meta-nudges; combined skill outcome pass rate across `k1`–`k6` reached **18/18 (100.0%) vs 7/18 (38.9%) control (+61.1 pp)** with **25/25 (100.0%) natural recall**, **25/25 (100.0%) exact single-skill specificity**, and **0/25 (0.0%) hard-negative FPR**.

## [0.5.0] - 2026-12-13
### Added
- **Phase 4 Empirical Validation (117 live first-party evaluations, 0 infra errors, 0 leaked artifacts):**
  - Multi-turn benchmark (`b1`–`b4`, `k=2`, 32 four-turn trials): `path-a-delegated` achieved **8/8 (100.0%)** and fastest avg runtime (`660s` vs `665s` `stock-sol` and `685s` `path-a-direct`), while `path-a-core-skills` showed zero unwanted skill calls and preserved `93.5%` cache hit (`92.8%` warm).
  - Specialist & prompt-vs-model factorial suite (`s1`–`s3`, `k=3`, 27 trials): **9/9 (100.0%)** on both `path-a-delegated` and `path-a-architect-copilot` vs `8/9 (88.9%)` on `path-a-direct`; **0/6** false-positive subagent spawns on routine single-file edits (`s2-clean-diff-fp`); **6/6** `@architect` escalations (`s1`) and **6/6** `@artist`+`@designer` invocations (`s3`).
  - Balanced skill trigger eval (`N=20 pos / N=20 neg`, `opencode v2.5.1`): **20/20 (100.0%) TPR** and **0/20 (0.0%) FPR**.
  - Matched skill outcome evals (`k1`–`k3`, `k=3`, 18 trials): **9/9 (100.0%)** live skill activation, validating opt-in `skills/upstream/` and per-repo `bin/toolkit attach` isolation.
  - Third-party plugin arms (`context-mode`, `@tarquinen/opencode-dcp@3.2.2`) verified under `--auth-mode mock --strict`; live runs held pending scoped API key (`BENCH_SCOPED_API_KEY`).
  - Consolidated summary in `benchmarks/reports/PHASE4_SUMMARY.md`.
- `--concurrency` support in `benchmarks/scripts/run_bench.py`, pinned `opencode v2.5.1` execution in `benchmarks/scripts/run_trigger_eval.py`, and stripped host paths from serialized `analyze.py` JSON reports.

## [0.1.0] - 2026-12-13
### Added
- Versioned OpenCode V2 native baseline (`global/AGENTS.md`, 6 specialist agents under `agents/`, `prompts/master-execution-prompt.md`, sanitized `configs/base.jsonc` and machine overlay examples).
- `bin/toolkit` CLI with immutable release staging (`chmod a-w`), atomic `0600` config rendering, symlink-preserving private backups, journaled per-repo profile `attach`/`detach`, read-only `telemetry` exporter, `doctor`, `uninstall`, and `rollback`.
- Hardened, self-contained Harbor 0.28.0 benchmark suite under `benchmarks/` with container-local runtime/credential isolation, unwritable aggregate-only collector, fail-closed `all_attempts_cost_per_pass` metrics, randomized interleaved paired execution, and deterministic mock-LLM CI smoke test.
- Core skills (`<=5`): `skill-creator` (with `validate_skill.py`), `skill-discovery`, `agent-maintainer` (with `summarize_telemetry.py`), `research-handoff`, `token-economy`.
- Per-repo domain profiles: `science` (`sciencejournal-audit`, `sciencejournal-operator` with runtime-enforced read-only/fixture guards, plus pinned K-Dense scientific skills) and `extensions` (`openchamber-extension` with repo/script guard).
- Pinned upstream manifest (`manifests/upstream.lock.json`) and `THIRD_PARTY_NOTICES.md`.
- Offline deterministic CI suite (`tests/` + `.github/workflows/ci.yml`).
