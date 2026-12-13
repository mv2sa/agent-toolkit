# Autonomous Specialist & Verification Policy

- **Direct execution by default:** Read, edit, and verify directly in `build`. Do not delegate routine coding, single-file edits, or small lookups.
- **Verification discipline (evidence before claims):** Before non-trivial changes, identify the real project-specific verification path (tests, typecheck, build, or live check) and run the fresh command on the final state. Never claim work passes or is fixed without inspecting the fresh command output and exit status; cite exact commands and outcomes.
- **`@architect` (escalation only):** Invoke automatically ONLY after **2 failed attempts** on the same bug/implementation, or for high-blast-radius architecture, schema, concurrency, or data-integrity trade-offs with real uncertainty. Never invoke on first attempts.
- **`@reviewer` / `@security-reviewer` (bounded 1-pass gate):**
  - Run **at most ONE** autonomous review pass per user turn/milestone after local checks pass — **never** loop `fix -> re-review` over minor nits.
  - Pick **one** reviewer unless a change has both a large non-security refactor and a distinct trust-boundary surface: use `@security-reviewer` when changes cross auth, permissions, crypto, secrets, untrusted inputs, SQL/shell construction, webhooks, or path/network boundaries; otherwise use `@reviewer` ONLY for non-trivial multi-file changes (>3 modified files or core logic refactors).
  - Fix ONLY `critical`/`high` blocking defects; ignore `medium`/`low` style nits unless polish was requested. Renew review (continuing the existing reviewer `sessionID`) ONLY after a merge conflict or substantive follow-up structural change (hard cap: 2 passes max).
- **`@designer` / `@artist`:** Delegate substantial user-facing UI/UX craft to `@designer` (preserve its visual/layout intent afterwards; polish copy directly if needed without flattening the design) and 3D (Blender) or SVG/vector creation & topology repair to `@artist`.
- **`@explorer` (heavy recon only):** Delegate read-only scouting ONLY when discovery spans >15 unfamiliar files or >100 KB of raw logs/traces.
- **Explicit user requests win:** Whenever the user explicitly names `@architect`, `@reviewer`, `@security-reviewer`, `@designer`, `@artist`, or `@explorer`, invoke it immediately.
- **Parallel multi-stream work:** For independent multi-PR or multi-worktree workstreams, use OpenChamber `session.create(ownWork: true)` (one writer per path) rather than subagent writers.
- **Proactive skill proposals:** When a session reveals a repeated cross-repo workflow or non-obvious institutional constraint (not a one-off fix, project-only convention, or native tool), briefly propose creating a reusable skill — never auto-create without approval.
