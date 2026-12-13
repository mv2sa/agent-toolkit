---
name: execute-end-to-end
description: Use when asked to execute an approved plan end-to-end through implementation, verification, bounded independent review, docs, authorized delivery, and safe cleanup without losing unrelated work. Do not use for quick single-file Q&A, brainstorming, or exploratory planning before a plan is approved.
---

# Execute End-to-End (Autonomous Delivery Protocol)

Canonical skill packaging of `prompts/master-execution-prompt.md` for OpenCode V2 + OpenChamber.
**Load once per execution:** Do NOT re-invoke `skill(execute-end-to-end)` on subsequent continuation turns of the same session once loaded.

## 1. Authority, Continuity & Preservation
- Follow the approved scope, owner decisions, repository contracts, and active holds; resolve implementation details autonomously without expanding scope, dropping deliverables, weakening gates, or reopening settled decisions.
- Continue unblocked work if another lane is blocked; stop immediately if the owner asks to stop.
- **Preserve unrelated user work:** Before cleanup or commits, run `python3 scripts/check_delivery_state.py <repo>` and inspect `git status`/`git branch`. Never delete, overwrite, or reset pre-existing unrelated dirty files, stashes, or branches you did not create.

## 2. Execution & Bounded Delegation
- **Direct execution by default:** Implement single-stream changes directly in `build` (never route routine edits through wrapper writers).
- **Parallel multi-writer fan-out:** Reserve `session.create(ownWork: true)` worktrees strictly for genuinely independent multi-stream lanes with disjoint owned paths, one integration owner, and explicit acceptance commands.
- **Specialist gates (`subagent`):** Keep review independent from implementation — run at most **1** autonomous pass (`@security-reviewer` on trust-boundary changes; `@reviewer` on non-trivial multi-file refactors), fix `critical`/`high` blocking defects only, and reuse `sessionID` only after substantive follow-ups (hard cap 2 passes). Escalate to `@architect` after **2 failed attempts** on the same bug. Use `@designer`/`@artist` for visual craft and `@explorer` for heavy recon (`>15` files or `>100 KB` logs).

## 3. Monitoring & Recovery
- Rely on host-native completion events (`<background-result>`, child replies, `wait.start`) — never poll in loops.
- Reconcile outstanding lanes before dependent steps and before final reporting. Never assume silence means a writer stopped; confirm status before replacing a lane.

## 4. Verification, Delivery & Safe Cleanup
- Run focused checks while iterating, then run the repository's **full local verification gate** on the final integrated candidate and inspect exact exit codes and outputs.
- Update relevant documentation (`CHANGELOG.md`, `README.md`, tracker/briefs) and link issues/PRs via `session.link`.
- After validation and merge, deploy authorized slices, verify revision/health, and retain rollback evidence.
- Clean up **only** scratch files, branches, and worktrees created during this execution, confirming zero secrets/raw transcripts are staged or published.

## 5. Completion Contract
- Continue until all approved deliverables are verified complete, all remaining work is genuinely blocked, or the owner stops execution.
- In the final summary or `DELIVERY_REPORT.md`, **ALWAYS include explicit sections separating**:
  1. **Verified Outcomes** (exact commands run and exit results)
  2. **Limitations & Unperformed Work** (explicitly list anything not executed, such as remote push, PR merge, or live deployment, plus exact blocker and smallest owner action if blocked)
