# Third-Party Notices

This repository (`mv2sa/agent-toolkit`, MIT License) distills concepts from selected upstream projects recorded in `manifests/upstream.lock.json`. Original copyright notices and licenses are preserved below:

1. **Anthropic Skills (`anthropics/skills` — `skills/skill-creator`)**
   - Pinned commit: `c82f95bc9d46711013adb11f692bcd915f559ce0`
   - License: Apache License, Version 2.0 (Apache-2.0)
   - Usage: Progressive-disclosure and starter-eval concepts distilled into `skills/core/skill-creator/SKILL.md`.

2. **Superpowers (`obra/superpowers` — `writing-skills`, `verification-before-completion`)**
   - Copyright (c) Jesse Vincent
   - Pinned commit: `522986dabe61efd8bee711a6ffe30df679cf6195`
   - License: MIT License
   - Usage: TDD skill-authoring concepts distilled into `skills/core/skill-creator/SKILL.md`; fresh-evidence verification rule consolidated into `global/AGENTS.md`.

3. **OpenCode (`anomalyco/opencode` — `packages/ai/test/fixtures/recordings`)**
   - Copyright (c) 2025 opencode
   - Pinned commit: `3809c867fe88a22d8589b3d2a755f7f470db6f64`
   - License: MIT License
   - Usage: seven recorded provider replies in `benchmarks/readiness/runtime/recorded_replies.json`, shortened, replayed by offline tests.

4. **Evaluated & Removed Upstreams (NOT vendored)**
   - `mattpocock/skills` (`diagnosing-bugs`, `handoff`, MIT) and `K-Dense-AI/scientific-agent-skills` (`scientific-critical-thinking`, `statistical-analysis`, `statistical-power`, `peer-review`, MIT) were evaluated in Phase 4 2×2 benchmarks and removed after failing to beat no-skill control (see `docs/SKILL_EVAL_LEDGER.md` and `manifests/skill-decisions.json`).
   - `mksglu/context-mode` (Elastic-2.0) and `Tarquinen/opencode-dynamic-context-pruning` (AGPL-3.0) are referenced solely as optional external npm packages in `benchmarks/configs/arms.json` for isolated scoped-key evaluation; zero code from either project is vendored here.
