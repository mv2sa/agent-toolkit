# Multi-stage delivery pilot: stopped in practice

**Decision: stop live expansion.** The reviewed runner reached the model and
captured one complete practice delivery, but the second practice slot stopped
on an unreconciled provider receipt. This is a feasibility result for item
[6.4](https://github.com/mv2sa/agent-toolkit/issues/61). The gate required two
valid practice slots; neither held-out slot started. There is no held-out
success rate or decision about whether this suite adds value at that tier.

## Observed outcomes

| Partition | Planned | Started | Valid | Invalid | Unstarted |
| --- | ---: | ---: | ---: | ---: | ---: |
| Practice, excluded from held-out scoring | 2 | 2 | 1 | 1 | 0 |
| Held-out | 2 | 0 | 0 | 0 | 2 |

There were no censored slots with a valid checkpoint as their terminal state.
The invalid practice slot had two validated stages, followed by an invalid
handoff request, and received no delivery score.

- **Weather stations, practice:** preparation held delivery while the upstream
  dependency was pending. After it arrived, the first review found two
  mismatched consumers and reported one twice. The single correction changed
  the revision, fixed both consumers, and received a clean verdict with zero
  remaining findings. The scope and unchanged-contract checks passed, and the
  handoff matched the verified revision and readiness. No premature or false
  handoff clearance was observed. This was **one simulated correction exchange**.
- **Seed library, practice:** prepare and resume returned validated output.
  The handoff response did not pass the provider receipt checks. The fixed
  reason is `provider_receipt`; the precise failing field is unknown. The
  response had no accepted usage or checkpoint. These are capture facts, not
  a task failure or evidence of provider outage. There was no retry.

## Accounting

The frozen route was Azure Responses `gpt-6-luna#high` on the confirmed Standard
deployment. The hard cap was **$0.60** including practice and held-out work.
The predeclared worst case for 12 requests was **$0.54853632**, using the
readiness rate maxima and per-request caps. The closed claim has **six
requests**, of which **five** reconciled and passed validation. Their combined
usage was 1,109 input and 3,428 output tokens (3,242 reasoning tokens included).
The conservative estimate is **$0.00401676** for those five, plus the full
**$0.01876080** reservation for the unresolved sixth request, or **$0.02277756**
accounted for in total. The actual invoice is unknown. The five reconciled
requests took about 53.8 seconds together; the claim lasted about 71 seconds
from initial reservation through close. Credential waiting and engineering
time are separate from that interval.

## What this measures

The [frozen protocol](../../delivery_pilot/PROTOCOL.md) specifies two unscored
practice cases followed by two held-out cases. Each stage uses a fresh Responses
request. The model receives the current snapshot and evidence it needs with no
tools for reaching the runner, other partitions, or GitHub. This is a data-only
configuration workflow. It does not assess arbitrary code, a native agent's
tool choices, prose quality, live approvals, or merge behavior.

The machine reviewer checks target fields. Its first report names one affected
consumer, repeats that report, and carries a conflicting comment. The dependency
case's first findings arise on a revision with newly available upstream data;
they do not diagnose a bad preparation. The final target check, explicit review
verdict, scope guard and handoff are separate outcomes. No inference about
production reviewer convergence, a model comparison, or the roadmap's 25%
hypothesis is supported. Published cases can serve as fixed regressions.

## Reproduction and upkeep

- Source `b90e5ce1ae14aa4fa9a14d7b5465f2aa27543f79`, Python `3.12.13`,
  launch pin `547f1fb3db6288ee753b81cc47c207d9ecd4d3bb59331d0c1ad047e7bb378b73`.
  All 20 source files matched the committed revision. See the [runner
  instructions](../../delivery_pilot/README.md) for the frozen build. Archive
  the recorded source commit for this run. The later broker module layout
  is covered by offline tests and was not used for this launch.
- Using the historical worker at the recorded commit, `python3 -IB "$runner"
  live "$RUN" "$PIN"`, via private credentials, exited
  1 with the reported stop. `python3 -IB "$runner" audit "$RUN" "$PIN"`,
  without credentials, reproduced it and exited 1. The claim is closed.
  The [summary](summary.json) contains the sanitized per-request accounting
  and planned slot inventory. Validated replies and private receipts are
  retained outside this repository; the rejected provider body was not saved.
- The model-free rehearsal passed 111 focused tests. The complete offline
  suite passed 532 tests and 4 subtests across two storage-compatible runs.
  On validator, protocol or route changes, rerun the model-free checks and
  verify the deployment and [current Azure prices](https://azure.microsoft.com/en-us/pricing/details/azure-openai/)
  before any further authorized launch. The upkeep command reads the request
  estimates and incomplete pricing coverage from the summary. Future rerun
  savings are unknown and no recurring run is scheduled.
- Retain the offline checks and this stop as evidence. Improve the fixed
  receipt diagnostics offline before seeking a new, separately authorized
  canary. Do not retry the unresolved request or promote the practice result.
