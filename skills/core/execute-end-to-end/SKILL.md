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
- **Bounded review & escalation gates:** Keep review independent from implementation (use dedicated review subagents where available, a fresh read-only independent context on hosts without subagents, or leave the gate blocked if the host cannot provide an independent review). Capture the exact patch for the snapshot being delivered (`<merge-base>..HEAD`, `--cached <merge-base>`, or working-tree `<merge-base>`, passing separate diffs whenever both staged and unstaged in-scope edits exist) and build one candidate file list from those diffs plus untracked additions counted without staging (use the empty tree only on an initial delivery with no base, and block as `INCOMPLETE` if an existing PR's base and patch are unavailable). **Pass 1 cap:** skip trivial routine diffs (`0` calls); on routine `<=1,500`-LOC / `<=10`-file changes meeting trigger criteria (`>3` files, core refactor, or trust-boundary surface) run **1** reviewer call (security review on trust-boundary changes, otherwise code review); on large milestone PRs (`>1,500` LOC or `>10` changed files) run **both** code and security review (**2** calls total). Fix `critical`/`high` blocking defects only (with a fix-round sibling sweep across the full candidate file list). Require explicit `COMPLETE`/`LGTM` confirmation from each reviewer; treat `INCOMPLETE` or missing confirmation as uncleared. **Pass 2 retry/renewal cap (hard cap 2 passes total):** at most `1` extra call per required reviewer role (`<=2` total calls routine / `<=4` total calls milestone across both passes), re-evaluating required roles against the final snapshot (resuming matching sessions only for modified/uncovered modules, or invoking a newly required role if fixes crossed a trust boundary or milestone threshold) after merge conflicts, substantive follow-up changes, or an `INCOMPLETE`/unconfirmed Pass 1. **Post-Pass-2 coverage & hosted review credit:** preserve Pass 1 independent review and local invocation caps; when Pass 2's cap prevents a newly required local review or post-Pass-1 follow-up paths remain locally uncovered, verifiable independent hosted review may clear those remaining paths ONLY when it covers every uncovered path through the exact final revision (`HEAD`, full diff or follow-up delta) with required scope and expertise, zero unresolved blockers or open threads, passing required CI, and no stricter project gate or mandatory human, specialist, or owner decision remaining (never credit generic green status, author self-review, stale approvals, missing/partial coverage, unrelated deltas, or wrong-scope reviews). When Pass 2's cap leaves paths locally uncovered and a planned PR can provide that eligible hosted review, allow it to occur without manufacturing an owner approval request — keep unverified coverage explicitly pending and never claim the gate passed. Otherwise leave the gate uncleared and report `INCOMPLETE` with the exact revision, uncovered paths and missing independent review (`@reviewer` for code, `@security-reviewer` for security). A cap or coverage gap alone never warrants extra local calls, human, specialist or manual escalation, or requests for reviewer identity, owner approval or a waiver. Honor separately mandated human, specialist and owner gates, including owner-only product or policy decisions. After **2 failed attempts** on the same bug, stop patching and run a structural root-cause diagnosis (via an architect specialist if available) before attempt 3. Use domain/recon specialists when available and justified.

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
