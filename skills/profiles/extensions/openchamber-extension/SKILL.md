---
name: openchamber-extension
description: Use when building, debugging, packaging, or reviewing OpenChamber extensions or evaluating OpenChamber SDK issues affecting existing extensions (OMOS queues, Agent Task Timeline, Codex Reset Forecast). Do not use for non-OpenChamber frontend or backend projects.
---

# OpenChamber Extension Workflow

Standardized build, SDK verification, packaging, and issue-triage discipline for active public OpenChamber directory extensions.

## Active Public Extension Repositories
Target ONLY the active public directory repositories:
1. `mv2sa/omos-queues` (OMOS Queues — **never** use legacy private `openchamber-omos-queues`)
2. `mv2sa/openchamber-agent-task-timeline` (Agent Task Timeline)
3. `mv2sa/openchamber-codex-reset-forecast` (Codex Reset Forecast)

## Preflight & Verification Gate
Run `python3 scripts/check_extension_repo.py <repo-path>` to verify repository identity, `openchamber.apiVersion == 1`, and required scripts (`check`, `test`, `check:sdk`) before making changes.

Required verification commands before declaring completion:
1. Focused checks during iteration: `bun run test` (or `npm test`) + `bun run check:sdk`
2. Full repository gate on final integrated candidate: `bun run check` (runs build, syntax/typecheck, tests, SDK guest compliance `check:sdk`, and packaging where configured).
3. Inspect actual exit status and output before claiming pass; never skip `check:sdk` on guest or service bundles.

## SDK Issue Prioritization Rule
When evaluating OpenChamber SDK issues or proposals:
- Check concrete friction or capabilities needed by the 3 active extensions above first.
- Prioritize SDK changes that directly unblock or simplify existing extensions over generic accepted SDK features unrelated to them.
