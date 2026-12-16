---
name: execute-end-to-end
description: Use when asked to execute an approved plan end-to-end through implementation, verification, bounded independent review, docs, authorized delivery, and safe cleanup without losing unrelated work. Do not use for quick single-file Q&A, brainstorming, or exploratory planning before a plan is approved.
---

# Execute End-to-End (Autonomous Delivery Protocol)

Portable execution protocol for coding agents (OpenCode, Claude Code, Codex, Copilot, Antigravity, and other Agent Skills clients); canonical skill packaging of `prompts/master-execution-prompt.md`.
**Load once per execution:** Do NOT reload this skill on subsequent continuation turns of the same session once active.

## 1. Authority, Continuity & Preservation
- Follow the approved scope, owner decisions, repository contracts, and active holds; resolve implementation details autonomously without expanding scope, dropping deliverables, weakening gates, or reopening settled decisions.
- Continue unblocked work if another lane is blocked; stop immediately if the owner asks to stop.
- **Preserve unrelated user work:** Before cleanup or commits, run `python3 scripts/check_delivery_state.py <repo>` and inspect `git status`/`git branch`. Never delete, overwrite, or reset pre-existing unrelated dirty files, stashes, or branches you did not create.

## 2. Execution & Bounded Delegation
- **Direct execution by default:** Implement single-stream changes directly in the primary coding agent (never route routine edits through wrapper writers).
- **Parallel multi-writer fan-out:** Reserve parallel workers strictly for genuinely independent lanes using isolated worktrees/branches with disjoint owned paths, one integration owner, and explicit acceptance commands (one writer per path at a time).
- **Bounded review & escalation gates:** Keep review independent from implementation — run at most **1** autonomous pass over the merge-base candidate patch (committed + in-scope pending edits): on routine diffs use 1 independent reviewer (security review on trust-boundary changes; code review on non-trivial multi-file refactors), and on large milestone (`>1,500` LOC / `>10` files) or safety-critical PRs run both code and security review (or up to 4 disjoint per-module code-review workers replacing the monolithic pass + 1 security review on `>4,000`-LOC milestones). Fix `critical`/`high` blocking defects only (with a fix-round sibling sweep across the candidate patch), treat `INCOMPLETE` outputs as uncleared until remaining paths are checked, and renew review (reusing matching reviewer sessions for edited modules; hard cap 2 passes) only after merge conflicts or substantive follow-up changes. After **2 failed attempts** on the same bug, stop patching and run a structural root-cause diagnosis (via an architect specialist if available) before attempt 3. Use domain/recon specialists when available and justified.

## 3. Monitoring & Recovery
- Rely on host-native completion events or notifications for background and parallel lanes — never poll in loops.
- Reconcile outstanding lanes before dependent steps and before final reporting. Never assume silence means a writer stopped; confirm status before replacing a lane.

## 4. Verification, Delivery & Safe Cleanup
- Run focused checks while iterating, then run the repository's **full local verification gate** on the exact integrated candidate and inspect exact exit codes and outputs.
- Update relevant documentation (`CHANGELOG.md`, `README.md`, trackers/briefs) and link relevant issues/PRs where the host supports it.
- After validation and merge, deploy authorized slices, verify revision/health, and retain rollback evidence.
- Clean up **only** scratch files, branches, and worktrees created during this execution, confirming zero secrets/raw transcripts are staged or published.

## 5. Completion Contract
- Continue until all approved deliverables are verified complete, all remaining work is genuinely blocked, or the owner stops execution.
- In the final summary or `DELIVERY_REPORT.md`, **ALWAYS include explicit sections separating**:
  1. **Verified Outcomes** (exact commands run and exit results)
  2. **Limitations & Unperformed Work** (explicitly list anything not executed, such as remote push, PR merge, or live deployment, plus exact blocker and smallest owner action if blocked)
