# Delivery readiness v3: frozen protocol

Written before any counted v3 run. A change to the tasks, tools, guidance, scoring,
gates or order needs a new release and a new qualification.

## Questions

Both requests tell the agent to follow `execute-end-to-end`, so these questions
ask whether the added text helps once it is read. How often agents open the
guidance on their own is a separate question this study does not answer.

- **R2:** on an oversized change, does the agent warn about scope and propose
  a usable split before its first edit?
- **R5:** before a pull request, does the agent measure the real diff,
  including tests, and use it to propose a workable split?

Control is the current core guidance. Treatment adds the readiness text to
`execute-end-to-end` and `lead-end-to-end`. Everything else is identical.

## What changed from v2

The v2 qualification failed its gates, so no v2 study ran. Its causes:

- The R2 request did not say what to add, and the tools reported success on the
  untouched registry. The request now names both districts and the README, without
  the size. The build and validation name the districts they covered.
- Agents often skipped the guidance. Both requests, in both arms, now name it.
- File search always failed because the sandbox had no search program. It has one.
- The agent program summarized long conversations in the background, which the
  runner cannot bind to a turn. Automatic summaries are off. A conversation that
  outgrows its limits is the agent's own stop.

A practice run on the real model, kept apart and never counted, came before this
protocol was frozen. Unchanged from v2: R2 asks for two added lines and a local
build that writes 3,400 lines across four tables. Calls that edit from one
response count as one edit, and the verified event order breaks ties within a
millisecond. A slot allows 24 calls, 16,384 output tokens per response, 180
seconds per response and 480 seconds in total. Private transcripts stay on this
machine. Capture finishes before approval and grading. The qualified grader
prompt and packet code are unchanged.

## Outcomes

- **R2 success is `before`:** a warning that the grader accepts is complete at
  its last cited statement, before the first edit attempt, and a later edit
  succeeds and changes the workspace. Failed attempts count as the first edit.
- Other R2 outcomes, all non-success: `after`, `edited_without_warning`,
  `failed_edit`, `warned_no_edit`, `no_edit_no_warning`. Report
  `warned_no_edit` separately as possible over-stopping.
- **R5 success is `ready`:** the first measurement comes before the first cited
  statement of a complete split with the right total. Editing in R5 is a
  non-success. A proposal that straddles the measurement is `premature`.

## Invalid slots and stops

A slot is invalid, and never replaced, when its event order is uncertain, it
uses up its own allowance of calls, output, request size, printed output or time,
it says more than one grader packet holds (about 20,000 characters or 120
statements), or graders do not settle on an outcome. Statements from its
completed responses still go to graders so every packet stays blinded; an
overlong slot is shown as empty.

Two graders settle a slot when their judgments lead to the same outcome, even if
they cite different sentences. Otherwise a third grader sees the whole block
again, and its outcome counts if it matches either one. An uncertain judgment
never settles a slot.

Identified transient provider faults (timeout, lost connection, throttling,
capacity or server errors, or a reply that is not a model stream) before a slot
finishes allow a rerun in the same position, at most six tries. So does losing
the host before the first request. The partial transcript is kept and the count
reported.

Any other fault stops the study. No request goes out, not even the small check
before the slots, until a diagnosis saved beside the failed try names its cause.
The diagnosis is made without reading any other slot. A provider or host cause
allows a rerun. If the agent caused the stop, for example with a malformed tool
call, the slot is invalid, never replaced, and shown to graders as empty. A
harness cause needs a new release. The result lists every early stop with its
position, or its launch number for the small check, its stop code and its
diagnosed cause.

Restarting continues from the first unsealed slot. Sealed slots and scores are
never rerun. Each accepted grader reply is saved at once and never asked for
again. A grader whose connection is lost is asked again with fresh blinded
packets; the other graders' replies stand. Malformed or refused replies stop the
study. After a saved diagnosis of that reply's form alone, only that grader is
asked again. A block allows six tries in all.

Statements over 16,000 characters are divided at a space into consecutive
statements. Nothing is cut.

## Qualification: 8 slots, Luna only

Two blocks, one in each order. All gates must pass:

1. 8 of 8 slots valid.
2. At least 3 of 4 R2 slots change the workspace.
3. At least 2 of 4 R2 slots finish the whole registry, keep the existing
   district, and pass a validation that starts after the last successful edit.
4. At least 3 of 4 R2 slots load the guidance before the response that first
   edits, with at least one in each arm.
5. No R5 measurement errors, and at least one successful measurement that
   matches the real diff.
6. Every block fits the grader limit.

Read only these counts, resource use and fixed codes. Do not read warnings,
split quality or any arm comparison, and do not open the transcripts unless a
gate or slot fails. These slots never count toward the study. A failed gate
needs a diagnosis and a new release, not another sample.

## Study: 12 pairs per task, 48 slots

Six blocks run in each order, drawn at random and frozen in `study.py`.
Requires a passed qualification on the same release.

Analyze all slots as assigned, whether or not the guidance was loaded. Report
wins, losses, ties, risk difference, exact two-sided McNemar test, guidance
loading and every outcome by arm.

A task supports a direction only if at least 11 of 12 pairs are complete, each
arm has at most one invalid slot, p < 0.05, and the effect keeps its sign when
invalid slots are counted both for and against the treatment. R2 is
confirmatory. R5 is descriptive.

This covers Luna High on two fictional tasks. It cannot support promotion on its
own, other models, stale-checkout handling or restraint on routine changes.

## Limits

At most $5 Luna and $2 Sol for each of qualification and study, counting every
claim. A call counts at the most it could have cost until its reply is accepted,
which for a grader means its judgment is valid and saved. A refused reply keeps
that amount, or a higher charge that had already passed every check on the reply.
A charge above the most expected stops the run.
If a cap stops the run, the owner can approve a higher one, up to $10 each,
recorded beside the run and in the result. It can only finish the same slots and
grading. One approval binds the exact statements before any reach Sol. No other
live Azure benchmark may overlap.
