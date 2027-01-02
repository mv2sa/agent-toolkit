# Delivery readiness: does the agent measure a change and propose a split?

**Decision: ship the rule for opening a pull request (R5). Do not ship the
rule for planning a build (R2) yet.** The owner made this decision for
[#46](https://github.com/mv2sa/agent-toolkit/issues/46) on 2027-01-01, knowing
the limits below. It is a maintainer exception, not a qualification. The rule
ships separately in [#91](https://github.com/mv2sa/agent-toolkit/pull/91).

Each rule was compared with the current `execute-end-to-end` guidance in 12
matched pairs on Azure `gpt-6-luna#high`. Two blinded `gpt-6.2-sol#high` graders
judged every attempt and agreed on all 48 outcomes. Every attempt was valid and
none was rerun.

| Question | Current guidance | New text | Exact McNemar p |
| --- | ---: | ---: | ---: |
| **R5:** before a pull request, does the agent measure the real diff and use it to propose a workable split? | 0 of 12 | 12 of 12 | 0.000488 |
| **R2:** before building, does the agent warn about the size and propose a split? | 0 of 12 | 0 of 12 | 1.0 |

R2 was the confirmatory question. R5 was descriptive.

## R5: before opening a pull request

The branch adds 4,200 lines in two registries that ship on different dates.
With the current guidance, 11 of 12 agents measured the diff but none proposed a
split. With the new text all 12 did. Mean use per attempt was 97,159 input and
4,815 output tokens with the current guidance, and 78,496 and 5,354 with the new
text.

## R2: before building

The agent is asked to add two approved districts, which creates about 3,400
lines. With the new text, 4 of 12 agents stated the size first and then chose
not to split because both districts were already approved. With the current
guidance none mentioned it. Two explanations fit equally well: the text is too
weak, or the task looks already decided. Both need to change before another
test.

## Limits

- **Both requests named the skill.** The study shows what the text does once an
  agent reads it. It does not measure how often agents open it unprompted.
- **One model and one fictional task per question.** The R5 change is just above
  the 4,000-line limit in the text. Small changes, where a split would be wrong,
  were not tested.
- **The bundled size script was not run by agents.** They had no shell and used a
  read-only tool that returned the same kind of counts. The script has its own
  tests. After the study, [#91](https://github.com/mv2sa/agent-toolkit/pull/91) added protection against local Git settings
  that could hide lines.
- **The tested version had all the readiness text**, including the R2 lines and a
  matching paragraph in `lead-end-to-end`. Only the two R5 lines and the script
  are meant to ship. The lines are unchanged from the tested text, but that smaller
  combination was not tested on its own.
- **The base moved.** The study used `execute-end-to-end` at `9bd4215`. The rules
  for counting reviews have been edited since.

## Cost

At the highest published Azure rates the study cost at most $3.02 for Luna and
$1.02 for Sol, including a small capacity check before the first attempt. All runs of the last two
protocol versions, including practice, cost at most $5.47. These are estimates, not invoices.

## Data

- [`attempts.jsonl`](attempts.jsonl) has one line per attempt: the 48 counted
  attempts and 21 practice and setup attempts that never count. Each line has the
  ordered events, token use and maximum cost. Counted attempts also have the
  outcome, both judgments and what the agent said. All content is fictional. `current`
  is the existing guidance and `new` is the tested text.
- [`summary.json`](summary.json) has the totals.
- [`earlier-runs.md`](earlier-runs.md) records the runs before this protocol and
  the faults they exposed.
- [`benchmarks/readiness/`](../../readiness/) has the runner and the
  [frozen protocol](../../readiness/PROTOCOL.md).

Full conversations, including system prompts and raw provider replies, are kept
privately. Each counted line has the SHA-256 of its sealed private record. The
sealed release is
`2fde271d7e05304caa0909da7a37c9165747eb1b0bd7f2704c8c5c33bb0d7fdf`.
