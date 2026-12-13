# Third-Party Notices

This repository (`mv2sa/agent-toolkit`, MIT License) adapts or pins selected upstream skills recorded in `manifests/upstream.lock.json`. Original copyright notices and licenses are preserved below:

1. **Anthropic Skills (`anthropics/skills` — `skills/skill-creator`)**
   - Pinned commit: `c82f95bc9d46711013adb11f692bcd915f559ce0`
   - License: Apache License, Version 2.0 (Apache-2.0)
   - Usage: Progressive-disclosure and eval concepts distilled into `skills/core/skill-creator/SKILL.md`.

2. **Superpowers (`obra/superpowers` — `writing-skills`, `verification-before-completion`)**
   - Copyright (c) Jesse Vincent
   - Pinned commit: `522986dabe61efd8bee711a6ffe30df679cf6195`
   - License: MIT License
   - Usage: TDD skill-authoring concepts distilled into `skills/core/skill-creator/SKILL.md`; fresh-evidence verification rule consolidated into `global/AGENTS.md`.

3. **Matt Pocock Skills (`mattpocock/skills` — `diagnosing-bugs`, `handoff`)**
   - Copyright (c) Matt Pocock
   - Pinned commit: `7dd7987c1ed67ba8703b93955830fc755546ec21`
   - License: MIT License
   - Usage: `diagnosing-bugs` pinned and adapted in `skills/upstream/diagnosing-bugs/SKILL.md`; `handoff` patterns consolidated into `skills/core/research-handoff/SKILL.md`.

4. **K-Dense Scientific Agent Skills (`K-Dense-AI/scientific-agent-skills`)**
   - Copyright (c) K-Dense Inc.
   - Pinned commit: `06ce43d059369d7e1d7c3dad9f9df57c120f9368`
   - License: MIT License
   - Usage: `scientific-critical-thinking`, `statistical-analysis`, `statistical-power`, and `peer-review` (with their referenced markdown guides) pinned under `skills/profiles/science/`.

5. **External Benchmark Targets (NOT vendored)**
   - `mksglu/context-mode` (Elastic-2.0) and `Tarquinen/opencode-dynamic-context-pruning` (AGPL-3.0) are referenced solely as optional external npm packages in `benchmarks/configs/arms.json` for isolated evaluation; zero code from either project is vendored here.
