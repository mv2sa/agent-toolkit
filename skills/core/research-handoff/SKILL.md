---
name: research-handoff
description: Use when handing off an active investigation, multi-step build, or research thread to a fresh session or colleague, or compacting session state before switching context. Do not use for routine single-turn status replies.
---

# Research & Session Handoff

Consolidates structured research handoff with Matt Pocock's `handoff` pattern (MIT, pinned in `manifests/upstream.lock.json`).

## Output Destination & Hygiene
- Unless the user names a repository artifact path, write the handoff file under `/tmp/opencode/handoff-<slug>-<YYYYMMDD-HHMM>.md` (never clutter a dirty workspace with throwaway handoff files).
- **Redact strictly:** Remove all API keys, OAuth tokens, passwords, private operator keys, private URLs with credentials, and PII before writing. Replace redacted spans with `<REDACTED>`.
- **Link, never duplicate:** Reference specs, PRs, commits, diffs, issues, and reports by exact path or URL instead of pasting large bodies.

## Required Handoff Structure
1. **Timestamp & Staleness Caveat:** Open with ISO-8601 UTC date/time and state explicitly: *"Every claim below was verified at this timestamp; re-check branches, PRs, test status, and file paths before acting."*
2. **Goal & Current State:** 2–4 bullets separating **verified facts** (with exact commands & exit codes) from **unverified assumptions or open questions**.
3. **Decisions & Constraints:** Settled owner decisions, active holds, and rejected alternatives (so the next session does not reopen them).
4. **Artifacts & Pointers:** Exact repo paths, branch/commit SHAs, PR/issue numbers, and report paths.
5. **Next Concrete Steps:** Ordered, actionable checklist with acceptance commands.
6. **Suggested Skills & Specialists:** Explicitly list which `skill(id)` or `@specialist` (`@reviewer`, `@security-reviewer`, `@architect`, `@explorer`) the next session should use (and which to avoid).
