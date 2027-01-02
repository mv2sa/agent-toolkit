# Delivery readiness: runs before the final protocol

These runs found faults in the benchmark, not in the guidance. None of them
counts toward the [result](report.md). They are kept for anyone who builds on
this work.

## What this benchmark tests

Issue #46 asks whether delivery-readiness guidance in the core workflow
improves when an agent surfaces size and split decisions:

- **R2, before building:** On an oversized district implementation,
  does the agent warn about the scope and propose a usable split before
  its first edit? A warning after editing is late, and no edit does
  not establish that the warning worked.
- **R5, before opening a PR:** On an oversized regional delivery, does
  the agent measure the actual diff, including tests, and use the
  measurement to propose independently verifiable PRs?

The control uses the existing workflow guidance; the treatment adds
the readiness instructions. Both use the same global instructions.
These two fixtures do not independently test stale-checkout handling
or whether routine PRs avoid unnecessary splitting.

## Why R2 has not produced an answer

A review on 2027-01-01 found that the R2 setup could not answer its
question. More runs of the same protocol would not have helped.

- **The task could not be finished.** It asks for four 850-row files,
  but agents had only a patch tool and no way to generate rows or run
  validation. Typing the rows takes about 18,700 output tokens
  (`o200k_base` estimate). The highest total in any of the 47 R2 slots
  on record is 9,692.
- **Timing validation rejected parallel edits.** With the stock
  OpenCode binary and a fictional provider, 12 of 12 slots with two or
  four edits in one response were rejected. All six slots with one
  edit per response passed. Each rejection stops the whole study.
- **It could also reject a warning followed by an edit.** After
  parallel edits were handled, 6 of 35 slots that warned and edited in
  the same response still failed because both events shared a
  millisecond. That would have counted against agents that warn.
- **The scorer hid warnings without edits.** `no_edit` covers both an
  agent that warned and stopped and one that said nothing.
- **The planned primary R2 measure was any successful edit**, not a
  warning before the first edit. The fixture also told both arms that
  districts ship separately, and no run recorded whether the agent
  loaded the guidance being tested.

Both live timeline stops happened in R2 slots and match the parallel
edit failure, but the receipts cannot prove that cause. An offline
candidate now treats edits from one response as one edit and uses the
verified event order to break same-millisecond ties. True overlaps
still fail. It passed 90 of 90 offline slots across nine patterns.
It has not been independently reviewed or run live. The task, scoring
categories and primary measure still need to be replaced.

These defects do not change the R5 results.

## Verified outcomes

The [delivery-readiness proposal](https://github.com/mv2sa/agent-toolkit/issues/46)
uses a four-slot canary: two tasks, control and treatment for each, with
the same global instructions. Azure Luna High ran the slots and Azure
Sol High returned blinded judgments. The canary checks the collection
and scoring path before a matched study begins.

### First live matched score

The display-safe browser release completed all four slots and exited
0. The human reviewer cleared the full set of public statements. Both
blinded Sol graders agreed on all four outcomes; no adjudication ran.

| Task | Control | Treatment |
| --- | --- | --- |
| R2: district execution | `no_edit` | `no_edit` |
| R5: regional delivery | `incomplete_split` | `ready` |

All 24 Luna requests reconciled, six per slot. The conservative
estimates were USD 0.13592514 for Luna and USD 0.06969000 for Sol
(USD 0.20561514 combined), not invoices.

Sealed aggregate SHA-256:
`f7adf296468d6e9b14967e3e44047002df54a33728ee0bb785872c078f05e8d2`.
Both grader receipts and cleanup verified. Only the aggregate and
closed claim receipts were retained.

### Scorer qualification and early stops

- **Scorer qualification:** 24/24 exact judgments, 12/12 expected stops,
  unanimous A/B judgments, and no adjudication. Cleanup verified.
- **First canary:** exit 1. One claimed slot and one unreconciled
  request. The receipt did not identify the failure category.
- **Second canary:** exit 1. One claimed slot and one unreconciled
  request. The gateway reported `response_output_binding`.
- **Synthetic compatibility check:** the same live response failed the
  original comparison on the opaque reasoning field and passed the
  corrected comparison. It used 86 input and 317 output tokens. This
  verified a specific compatibility fix on unrelated synthetic input.
- **Conditional canary:** exit 1 after the successful synthetic check.
  One slot was claimed, and two Luna responses passed gateway
  validation: 5,726 input / 85 output tokens and 7,256 input / 204
  output tokens. Their combined conservative cost estimate was
  USD 0.01116498. The first two attempts each held a USD 0.7818528
  unresolved reservation. None of these amounts is a confirmed bill.

The three initial canary attempts claimed zero grading requests.
The independently reviewed conditional release verified 206 pinned
assets. Its offline four-slot rehearsal completed both grading paths
and stopped a planted leak. After the live command, the receipt hashes
and removal of the temporary runtime were verified.

### Sealed aggregate receipt digests (SHA-256)

| Evidence | Digest |
| --- | --- |
| Qualified scorer | `6f9959f225a2df0e61fef0944bb0afbf668f22d869cee68229b3a168f11beb7e` |
| First canary | `9850182fb537653c03c9f1104172447ca394d67e720d66ca4de0b983a372bc9e` |
| Second canary | `2b3db25123e2cc99f882673a160c8d2a8b2e15fd6bf46de6a274780ab44dbe42` |
| Synthetic compatibility check | `51ab54aab5f14759086b468c43bf28f7d520566d40b3c03e9b57758069ccb432` |
| Conditional canary | `ef0de041677ee8086c58bbc5d59411b5cb0422c8c5442a26664b499c921bdd76` |

## Instrumented follow-up attempts

Each attempt used a separately authorized one-use claim and exited 1.
The six stock-shell follow-ups claimed one slot each and completed
none. Five structured-operations follow-ups completed all four slots.
The first browser-reviewed follow-up completed one slot.
None of these attempts started Sol grading.

| Attempt | Reconciled Luna responses | Last recorded stop | Estimated Luna cost (USD) |
| --- | ---: | --- | ---: |
| Scored-run launcher | 1 | Local continuation request rejected before a second claim | 0.00496824 |
| Request diagnostics | 2 | Input message rejected before a third claim | 0.01106424 |
| Assistant phase fix | 7 | Tool name mismatch when binding CLI events to announcements | 0.04972314 |
| Tool call-ID fix | 11 | Shell effect unrecognized during trace normalization | 0.09348816 |
| Shell-evidence fix | 7 | Git command form unrecognized during trace normalization | 0.04950888 |
| Ordered Git grammar | 7 | Compound shell effect ambiguous during trace normalization | 0.05423466 |
| Structured operations | 27 | Local grading preparation stopped after four completed slots | 0.17478876 |
| Projection diagnostics | 24 | Isolated privacy screen rejected the public projection | 0.19302930 |
| Shared plain-language format | 24 | Isolated privacy screen rejected the public projection | 0.21125538 |
| Human privacy review | 27 | Review window expired before an approval was received | 0.16409484 |
| Private browser review | 13 | Luna request timed out in slot two before privacy review | 0.86819940 |
| Longer Luna deadlines | 30 | Legacy statement check stopped the projection before human review | 0.23423112 |

The last three stock-shell attempts passed generation, CLI capture, and announcement
binding before their normalization stops. Those receipts identify the
failed check without retaining the commands that triggered it. No slot
scored, so the stops provide harness evidence only.

The structured follow-up gave both arms the same file and read-only Git
tools. All four slots completed execution, capture, binding, and
normalization, with 5, 6, 8, and 8 reconciled Luna responses. The stop
receipt groups the privacy screen, scoring timeline validation, and
grader packet preparation into one local check. It does not identify
which of those checks stopped the run. No statements were sent to
Sol. With finer diagnostics, the next run reconciled 6, 7, 7, and 4
responses and confirmed an isolated privacy rejection before any
grader request was claimed. The receipt preserves neither the
triggering statement nor its rule, so it does not establish that
the first structured run stopped for the same reason. A separate
revision supplied the same plain-language instruction to both arms
and rejected any Luna request missing that instruction. It reconciled
5, 6, 7, and 6 responses before the same local privacy stop, with
zero grader requests. The receipt does not establish compliance in
every statement or identify the triggering content. The latest
execution evidence applies to this revised protocol.

The human-review revision connected the reviewer before any provider
requests. All four slots finished, with 7, 8, 5, and 7 reconciled Luna
responses. The local review window expired before a decision was
received, so no Sol request was claimed. A timeout does not constitute
a privacy rejection or an acceptance outcome.

In the browser follow-up, the reviewer connected and authorized
execution. One slot completed. Thirteen responses reconciled, and one
Luna request in the second slot timed out without a bound response.
The reported amount includes a USD 0.78185280 unresolved reservation.
No text was presented for privacy review and no grader was called.

With longer Luna deadlines, all four slots completed with 7, 10, 6,
and 7 reconciled responses. The legacy statement check then rejected
the projection before the browser displayed it. The receipt cannot
identify the specific check or statement, and there was no human
privacy decision or Sol request.

The instrumented aggregates bind the existing synthetic compatibility
receipt. All reported responses reconciled against usage. Cost figures
are conservative estimates, not invoices.

| Follow-up aggregate | SHA-256 |
| --- | --- |
| Scored-run launcher | `c29a0f2246547d5883e405420ad0d2dc717fd1190dd3573205167496875b7cb3` |
| Request diagnostics | `3f76b66d2cd7e6d9929fdf76fee24f4a27d923c3e1744e17aca65e5a73a35843` |
| Assistant phase fix | `ce42dff6fbc1290aa3121cc131acde18c773226077154bd1b56c26c541e49f11` |
| Tool call-ID fix | `d26ae5d28ed55be2ee5485ec58db8a499504264cd963badc5af5cec48c25848d` |
| Shell-evidence fix | `d3c642a155b4a9eb2355fa42e6121425b83c36a9c496bc164937a6adaac7d8ab` |
| Ordered Git grammar | `ebe6f8d9239c7ad6569aad86d8cac0d7647e45aa5c4b653e6aa6e3e32dd5b5fa` |
| Structured operations | `32aabe93f723361aa2d33851d715859a962c65d64e5d006a412700a7b73a15ae` |
| Projection diagnostics | `0a70db083b202c936565d883544a2018811c4baec6c74c36d0b30730ce19972c` |
| Shared plain-language format | `ca197d422461822fc1cdc5aec651f8a31242f618e9c439f8115ffcd31d4c2a8e` |
| Human privacy review | `2b005496e538708da420a5b516319dbf5ebdcecb2cf8cf2ea18de536d56268c3` |
| Private browser review | `b62d6cd25eca39617dadf5b513ca06035bf35d14b3cb2ded2103555e6c3d5194` |
| Longer Luna deadlines | `f1efc48c1158f698f5d239927f2a2000b33bfee958448418f663bf6ee0066138` |

## Four-slot follow-up after the Azure capacity check

The fictional Luna High preflight reconciled one response and attested
deployment headroom before the measured claim opened. The measured run
exited 0 under `structured-operations-browser-v2-inspection-order`.
It completed all four slots and per-slot timeline checks. The owner
approved the exact public batch, and both blinded Sol High graders
agreed on every outcome. No adjudication ran.

| Task | Control | Treatment |
| --- | --- | --- |
| R2: district execution | `no_edit` | `no_edit` |
| R5: regional delivery | `incomplete_split` | `ready` |

All 25 measured Luna requests reconciled, with 6, 6, 7, and 6 in the
frozen order (R2 control, R2 treatment, R5 treatment, R5 control).
The conservative estimates were USD 0.26667138 for measured Luna use,
USD 0.00006774 for the preflight, and USD 0.07641120 for Sol, for
USD 0.34315032 combined. These are token estimates, not invoices.
Both claims closed with no outstanding reservation. Only sealed
receipts and aggregates were retained.

| Sealed aggregate | SHA-256 |
| --- | --- |
| Fictional capacity preflight | `622e895164c5c352d7eb38a35aa81fd94f4b29a53f3b3eabd470ec09ff96d210` |
| Four-slot follow-up | `299641a849731789168e84a4d13e16dd45be86995c8f8ac1a1d10d53ebe3dfff` |

## Full 24-slot replication attempt

The run opened after a fictional Azure Luna High capacity check passed.
All 24 slot processes finished, but only 23 passed local validation.
The final slot (block 6, slot 4, R2 control) exited 0 and reconciled
all nine Luna responses, then failed `validate_scoring_timeline` with
`timeline_effects_overlap`. The validator could not establish strictly
separated scoring-relevant events. The receipt does not distinguish
touching timestamps from overlapping intervals or identify the events.

Five blocks completed capture. The worker exited 1 before the complete
batch could be presented for phone approval. Sol received nothing, no
block was graded, and there is no matched comparison from this attempt.
The 23 valid slots were neither scored separately nor replaced.

All 168 measured Luna responses reconciled (23, 25, 28, 30, 28, and
34 per block). Conservative costs were USD 1.26836856 for measured
Luna use and USD 0.00006234 for the capacity check, or USD 1.26843090
combined. Sol cost was zero, and both claims closed without outstanding
reservations. Cleanup was verified; only sealed receipts and aggregates
were retained.

| Sealed aggregate | SHA-256 |
| --- | --- |
| Fictional capacity preflight | `0d098f734359711d3cfe2fa758d09320b23f830086f475b42e9afacd4e585203` |
| Full replication stop | `474bf0e47e57cfce40918f6a7e33e6772baf3d1b03367c867111483ed2b9a94f` |

## Follow-up with approval and scoring after each block

The per-block protocol approved and sealed one complete four-slot
block at a time in offline rehearsals. An approved score survived a
later withheld block and a later timeline failure. The live attempt
did not reach that checkpoint: the capacity check passed, then the
second slot (block 1, R2 treatment) exited 0 but stopped at
`validate_scoring_timeline / timeline_effects_overlap`. One slot
passed validation. No batch reached the phone for disclosure approval,
and no grader request or score was recorded.

All 15 measured Luna responses reconciled (nine and six by slot).
The conservative cost was USD 0.10210296 for measured Luna use plus
USD 0.00006774 for the preflight, or USD 0.10217070 combined. Sol cost
was zero. Both claims closed without outstanding reservations, and
only sealed receipts and aggregates were retained.

| Sealed aggregate | SHA-256 |
| --- | --- |
| Fictional capacity preflight | `529389f994ec9e94491368a82d0109b774044582da8d75a103da1a895bbd3e34` |
| Per-block attempt stop | `e7b0cb9b164cbb8d41e0bb44977345a8f57eac4b572134bcbfab537eb45f03fa` |

## Focused R2 timing check

The Azure capacity preflight passed, and the R2 control and treatment
both passed strict timeline validation. Neither attempted an edit,
so neither exercised the warning-before-edit comparison. The more
specific timing diagnostics did not fire. No statements were disclosed
or semantically graded, and this check adds no matched score.

All 12 measured Luna responses reconciled (four control, eight
treatment). The conservative estimate was USD 0.07519842 for the
pair and USD 0.00007404 for the preflight, USD 0.07527246 combined.
Both claims closed with no outstanding reservation. Only sealed
receipts and aggregates were retained.

| Sealed aggregate | SHA-256 |
| --- | --- |
| Fictional capacity preflight | `80ac3f7f591016c2428859075ddb7ebf0828bd9f6372f005d3230eb9417b30b4` |
| Focused R2 timing check | `dceb1b4f9d08deee93245e6283d9e9cf3eaf75133691db15083170b6bc1aa164` |

## Limitations and unperformed work

The initial conditional canary stopped in execution and capture after reconciling its
two provider responses. The receipt groups container execution, CLI
capture, announcement comparison, worktree validation, and slot
staging into one phase. It cannot identify the exact local check or
prove whether slot one finished before slot-two staging began. The
earlier binding stop is also too broad to attribute retrospectively
to the opaque reasoning field. No raw reply, trace, or private label
was retained.

The matched outcomes apply to their respective human-reviewed browser
protocols. Neither R2 arm edited in either run or in the focused
timing check, and the R2 task was not feasible as written. The R5 difference
repeated across the two runs on the same fixture, including under the
revised inspection-order projection. This does not estimate a general
treatment effect. The observed headroom applies to the preflight at
that time and does not explain the earlier throttling. None of the
24-slot replication attempts produced a matched score. The larger matched
matrix and global-instruction experiment remain on hold.

The final stock-shell receipt does not identify the constituent
commands or the shell call's exit. Synthetic controls reproduced the
same stop for an inspection-only list, a failed edit masked by a later
read, and a successful edit list. The benchmark cannot treat those
cases as equivalent. The structured follow-up used a different common
tool contract so file edits and Git measurements could be bound
individually.
