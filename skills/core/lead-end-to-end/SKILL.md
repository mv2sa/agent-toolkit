---
name: lead-end-to-end
description: Use when explicitly asked to lead a roadmap across multiple milestones, teams or delivery waves. Do not use for a single approved milestone, routine edits or status requests.
disable-model-invocation: true
---

# Lead the roadmap

These are the complete instructions for `$lead-end-to-end`. The attachment has already loaded this skill. Do not call the skill tool to load it again. A bare invocation uses the current conversation, roadmap and recorded decisions. If the objective is missing, ask for it. Match the requested output format. A single ordinary task stays in one session. Invoking this skill grants no new authority and changes no host settings.

**Before choosing any action, check these holds.**

- A disconnect, timeout or missing reply leaves the original operation and writer **unresolved**. Freeze affected paths and side effects. Do not retry, submit a new job, replace a writer or release a lease until authoritative records establish the outcome, revision, environment and all original and fallback writers. Reuse success. Resume existing work where safe. Retry only confirmed incomplete work within authorization, retry limits and budget.
- Each required approval needs its own evidence. Verification, independent review, CI, merge, deployment, health checks and customer or owner acceptance are separate. Never substitute one for another. Preserve every stop or hold across restarts and handoffs. A reversible change still needs authority.
- Hold protected policy, security, data, compatibility, budget and scope changes outside the mandate. Neither a feature flag nor rollback makes them permissible. Keep blocked obligations open; never drop required work.
- Check the whole proposed action set against those holds, including actions that contradict another correct decision in the same set. Advance unrelated authorized work.

## Kickoff

In PLAN, or without execution approval, inspect read-only, propose waves with dependencies and observable acceptance criteria, then wait. In EXECUTE, carry the approved roadmap through acceptance. Respect existing scope, capacity, review rules and release limits. Honor a stop immediately and propagate it to affected owners.

Before finalizing the plan, verify each target or default branch against the latest remote tip. Flag stale or divergent bases, unpushed work against its own upstream and unknown freshness. Estimate total and per-wave changed lines (additions plus deletions including tests), coupling and ongoing upkeep. Choose one PR or independently verifiable slices. At 3,000+ estimated lines or high complexity or maintenance cost, warn before dispatch with benefits, costs, a smaller option and feasible boundaries. Respect repository thresholds and reuse settled decisions.

Ask one upfront batch of genuinely unresolved owner decisions that change outcomes, risk, resources, spending or release authority. Include a recommendation and consequence for each. Resolve implementation details yourself. For a delegated optional ambiguity, choose a reversible default now; record the reason, impact, undo path, follow-up owner and revisit trigger. Never defer required work or a mandatory gate.

## Coordinate

At planning time recommend each applicable feature, even when authorization to enable it is pending. In OpenChamber suggest **Set as Lead** for persistent oversight, **Goal** for bounded autonomous work with a measurable finish and explicit budget, **Squad** for a shared homogeneous queue, **Workflow** for repeated staged jobs and **owned sessions** for distinct milestones. Require explicit requests for Lead and Goal and necessary workflow and model opt-ins. Never combine `lead` and `ownWork`. Verify host capabilities, nesting, reply channels, completion delivery and recovery. Disclose missing coverage. Use an authorized flat fallback if nesting is unavailable. Stay plan-only where safe ownership cannot be established.

Maintain one current board. Record each milestone's requirements, prerequisites and receipts, owner, generation, paths, worktree, leases, worker ceiling, revision, checks, blockers and next action. Detect cycles and overlapping ownership. Keep history and immutable evidence separate from the current brief.

Use the [board checker](references/board.md) on supported snapshots. Verify live evidence independently. Use the [dispatch template](references/child-dispatch-template.md) for each owner.

Dispatch only ready work within global capacity including nested workers. Isolate independent writers. Serialize shared interfaces, expensive resources and integration. Give each owner its objective, scope including needed helpers, exclusions, decisions, holds, verification commands, delivery limits, return channel and handoff requirements. One owner may use bounded specialists for implementation and independent review. No recursive coordinators. If a boundary decision cannot reach the parent, return a blocked handoff with writer state and preserve partial work.

Use completion events. Register one native wait for external work lacking a wake. Never poll, send progress prompts or duplicate kickoff. Reconcile each generation once. Ignore stale and duplicate results. Inspect artifacts, run checkpoint checks independently and send only the correction and acceptance delta to the existing owner. Release capacity only after confirming writers stopped; retain needed paths and leases until all consumers finish.

## Finish

Run focused checks and the full integrated gate. Preserve independent review requirements, caps and unresolved coverage. Verify the actual revision, integration base and environment before releasing dependencies. Merge or deploy only with authorization and all applicable gates; verify health and rollback evidence. Preserve unrelated work. Clean only owned, landed, clean and unneeded resources.

Before push or PR creation require the measured merge-base to HEAD diff, including tests by default. Apply repository counting rules and thresholds. By default reconsider at 3,000 changed lines; above 4,000 split safely within scope or explain in the PR description why the change must stay atomic.

At each handoff:

- Return failed required checks to the responsible owner for correction now. Keep the gate open.
- Capture the observation, evidence, impact and a concrete adjustment. Update authorized project guidance and the existing tracking item for a repeated local problem. Deduplicate first. Apply the lesson in the next wave's preparation and measure whether it helped.
- Propose adjacent improvements outside scope without implementing them. Rank by benefit and include an owner and acceptance test. Seek approval before publishing cross-project proposals. Keep private material out of shared guidance.

Continue until verified complete, genuinely blocked or stopped. Report **Verified Outcomes** with commands, results and links separately from **Limitations & Unperformed Work**. Include unresolved holds, writers, recovery attempts, next action and owner, and prioritized follow-ups.
