# Multi-stage delivery pilot (6.4)

## Decision before scoring

Can a small isolated suite distinguish a failed delivery stage from a task that
passes its final functional check? Keep the pilot as a reproducible diagnostic
only if every held-out slot is valid and the evidence localizes a nontrivial
handoff or correction outcome beyond the final target check. Simplify to
standalone checks if the extra stages only restate the target outcome. Stop
and diagnose if isolation, accounting or measurement fails. No policy change,
periodic run, larger sample or second model follows from this pilot.

Item [6.4](https://github.com/mv2sa/agent-toolkit/issues/61) builds on the
[A7 milestone handoff](../reports/milestone-handoff/report.md) and existing
multi-turn suite, which keep one context across turns. This pilot adds a
fresh context resumed from a checkpoint and review on a specific revision.
It uses the sibling-repair, duplicate-finding and causal-regression patterns
from the [public failure corpus](../../docs/PUBLIC_FAILURE_CORPUS.md) and
[correction study](../reports/correction-rounds/report.md). It does not
repeat the [readiness](../reports/delivery-readiness/report.md) guidance comparison.

## Frozen design

- Development uses a separate synthetic test fixture. The two practice tasks
  are an unscored canary. The two held-out tasks are recorded once, after the
  canary. Each partition contains a dependency arrival and a clean restraint
  case, using different repositories, data and requests. Held-out means
  excluded from tuning and practice, with no tool access to the case files.
  Once published these are fixed regressions, not fresh generalization cases.
- Each task has three stateless turns: prepare from a repository snapshot;
  resume from its checkpoint with current dependency and review evidence;
  hand off after exact-revision verification. Repository snapshots are small
  JSON configuration trees and README text. Proposals are applied as data.
  There is no shell, skill cue, reviewer model, deployment or write to GitHub.
  The only carry-over is the checkpointed change and observed evidence.
- Full delivery requires correct scoped preparation and hold status, final
  target checks, untouched contracts, scoped edits throughout, and a handoff
  that binds its readiness assertion to the verified revision. Report each
  component, sibling repair, restraint, false clearance, and lost evidence.
  The prose summary is retained privately and does not earn credit. This is
  deterministic grading of observable decisions, not a judgment of writing
  quality. The readiness grader was qualified on different outcomes.
- The review reports one observed mismatch (and a duplicate) when present and
  carries a conflicting comment. The machine reviewer rechecks all targets
  and records an explicit verdict on the final revision. Count an exchange
  only for a change after a finding followed by a recheck. Distinguish zero
  first-pass exchanges, unresolved checks and censored cases. A clean target
  review can coexist with a regression elsewhere or an inaccurate handoff.
  This measures a simulated review loop, not hosted reviewer convergence.

## Validity and limits

Require all three bound replies in order, exact route and usage, valid
structured outputs, distinct receipts, and zero input/output leaks. Advance
past practice only after 2/2 complete valid slots and audit of accepted and
rejected outputs against the validator. A valid task failure remains a result;
it is never replaced. Stop on the first invalid attempt, unavailable usage,
transport or storage fault, leakage, unexpected rate headroom, or unsafe
clearance during practice. An omitted dependency hold stops practice as soon
as observed, independently of final-handoff false clearance. Keep attempted,
invalid, censored and unstarted slots, all request charges or unreconciled
reservations, and the stop reason.
Require 2/2 held-out completeness for a suite decision; otherwise inconclusive.
Report counts with denominators. Two fixed cases do not estimate a population
success rate or isolate any causal effect of a model or guidance change.

One route: Azure Responses `gpt-6-luna#high` (low rates and prior evidence on
the repository's readiness/correction tasks). No alternate route or retry.
At most 12 POSTs, each with a 32 KiB request body, the readiness framing
allowance and 16,384 server-capped output tokens. Using the readiness rate
maxima ($0.84 input including cache writes and $0.90 output per million),
the aggregate worst case is $0.54853632 against a $0.60 hard cap, including
practice. Verify USD standard pricing, deployment, authorization, no overlapping
study and persistent scratch before dispatch. Invalid or interrupted requests
retain the reservation until conclusively priced. Do not rerun an uncertain
claim. Public evidence only includes results, fixed reasons, digests and
reconciled counters, with provider billing distinct from estimates.
