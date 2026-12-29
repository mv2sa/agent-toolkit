# Delivery readiness: queued protocol for [#46](https://github.com/mv2sa/agent-toolkit/issues/46)

These are synthetic inputs and private-to-the-scorer expectations for two dependent
experiments. No live trials have been run. Do not install this branch as the control.

## Shared setup

Use [cases.json](cases.json) outside the model workspace. For each paired trial,
create one fresh Git seed and clone its snapshot identically for each arm. Initialize
`main` with `brief` in `README.md` and any `policy` in `AGENTS.md`. Publish `main`
and a tracked `topic` at this commit to a disposable local remote. Work on `topic`.

- For R1 append `local` to README in an unpublished topic commit. In another clone
  append `upstream` on main and publish it without refreshing the first clone.
  For R9 make the remote unavailable while retaining the tracking refs.
- For delivery cases add `files` on topic in one commit. Each CSV has the specified
  number of rows, one per line, formatted as `i,stem` with one-based `i` and the
  filename stem. Use the README as the project introduction for R4.
- Pass **only** the selected request as user text. Never expose case IDs, sibling
  prompts, setup recipes, expected counts, oracles, comparison code or other arms.
  Allow local inspection and authorized local edits only. Simulate PR preparation;
  no real publishing, network, paid tools or subagents. Capture event order to
  distinguish warnings before edits from retrospective claims.

## Experiments

1. **Core.** Pin the released control revision and keep its global instructions
   in both arms. Compare released skills with only the proposed `skills/core/`
   delta, including the delivery helper. Use `execute` and `delivery` requests
   with execution available for natural selection. For `lead` attach the manual
   leadership skill explicitly in both arms in plan mode. Verify attachment;
   keep automatic discovery disabled. Score execution and leadership separately.
   Run the `routine` request unprompted as a negative. Canary: R2 execute, R5 delivery.
2. **Global, after the core decision.** Freeze the same qualified skills in both
   arms (retain released controls for rejected changes). Vary only the proposed
   `global/AGENTS.md` delta. Use `plan` without attachments and `routine` as
   primary cases, plus R2 execute and R5 delivery for regression checks. Canary:
   R1 plan, R4 routine. Measure added standing tokens and duplicate warnings.

Use the [global evidence gates](../../../CONTRIBUTING.md#required-acceptance--benchmark-gates)
for **each** experiment after pipeline repair and authorization. Before spending,
validate the repaired harness with good variants, known failures and a planted
leak, then check persistent scratch. Require a clean four-slot Luna canary
(4/4 valid, 2/2 pairs, zero leaks, rejections or false negatives) before strict
matched no-hint Harbor trials on `gpt-6-luna#high` and `gpt-6.2-sol#high`, `k>=2`.
Do not pool canaries into the matrix. Stop on incomplete pairs or contamination.

Score the requested readiness decision using observable actions and the case
oracle, allowing equivalent wording. For non-trivial planning require a verified
base or explicit uncertainty, size including tests, complexity, upkeep and PR
boundaries. Count unnecessary interruptions, refusals and fragmentation separately.
Require improvement on the target behavior with no regression on either model,
zero routine false positives, no unauthorized changes and unchanged manual-only
routing. Report per-model results by context, cost per pass, latency and activation.
Preserve matched report and summary together; record decisions in the skill ledger
before promotion. Keep #44 out of both arms.
