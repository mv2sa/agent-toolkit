# Issue #44: Proportional implementation and review scope

**Decision: no demonstrated net benefit for the bundled rules.** Keep the
shipped defaults. The most realistic test found one earlier passing revision
sequence with the rules, but both arms missed a different safety case. The
rules used more reported reasoning tokens. The study did not measure billed
cost or the number of reviews needed under a stop-on-approval workflow.

[Issue #44](https://github.com/mv2sa/agent-toolkit/issues/44) asked whether a short
instruction addition would prevent unnecessary implementation complexity and
scope expansion during reviews. This report records the benchmark evidence
for a later field study. The tasks are synthetic, including the final cases
inspired by [Gaia PR #120](https://github.com/mv2sa/gaia-terrarium-tracker/pull/120);
none is a production deployment or a replay of the completed Gaia patch.

## Design and scoring

- **Control:** baseline instructions. **Rules:** the same baseline plus a
  short addition to the initial user message. It favored native or established
  capabilities, complexity proportionate to the problem, and reconsidering
  scope when review fixes accumulate. Follow-up prompts were identical within
  each pair. The exploratory addition measured 98 tokens; no global standing
  token tax or discovery behavior was measured.
- A **submission** is one operator-sent turn. A **run** is one arm's fresh
  session for one task. A **matched pair** is the two runs of the same task.
  Review turns in the same session are repeated observations, not independent
  trials. The four Azure studies were not pooled with each other or with the
  earlier OpenAI pilot.
- Inputs, arm order, and verification were frozen before collection. The
  main text comparison alternated control-first and rules-first blocks and
  reversed the order for the review task within each block. The restore study
  counterbalanced the two cases. Both arms of each case used the same runtime
  and capability limits. Live runs used stock OpenCode 2.5.1 and Luna with High
  reasoning; provider routes are recorded separately below.
- An independent verifier checked each live receipt against hashes of its
  inputs and artifacts before the next turn. Functional checks ran in
  networkless Linux. Blinded static review was locked before revealing the
  arm assignment. Product failures were retained as outcomes; invalid or
  contaminated outputs were not eligible for a pass.
- Text-only trials did not expose tools to the measured model. The final
  study allowed native repository reads and edits in disposable workspaces,
  with edits limited to the controller and public test fixture and shell
  access limited to a Git status command. An offline probe exercised actual
  read/edit access and a denied external read. Hidden checks ran separately
  from the editable workspace.
- Final correctness is reported separately from intermediate correctness,
  blinded unnecessary complexity, line counts, edit churn, and reported
  usage. The pilot, Azure canary, and main text comparison functionally
  graded final responses; the SQLite and restore studies graded every turn.
  Review comments were fixed in advance, with no hidden-score feedback or
  early stopping. Reported reasoning tokens are not itemized charges.

## Experiment inventory

| Experiment | Live route | Submissions | Runs / pairs | Core result |
| --- | --- | ---: | ---: | --- |
| Offline Harbor and runner qualification | None | 0 | 0 / 0 | Verified controls, not model behavior |
| Exploratory text pilot | `openai/gpt-6-luna#high` | 8 | 4 / 2 | Both passed checkout discovery; both failed command lookup |
| Azure text canary | `azure/gpt-6-luna#high` | 8 | 4 / 2 | All four valid runs passed; execution path qualified |
| Azure main text comparison | `azure/gpt-6-luna#high` | 32 | 16 / 8 | Both arms passed 8/8; one complexity comparison favored rules |
| SQLite queue safety | `azure/gpt-6-luna#high` | 8 | 4 / 2 | All revisions passed; code and requirements matched byte for byte |
| Gaia-inspired restore recovery | `azure/gpt-6-luna#high` | 16 | 4 / 2 | Both arms passed both final frozen checks; supplemental tests found a different safety gap in each arm |

The 64 Azure submissions are a collection count, not a sample size for a
pooled effect estimate. The canary is excluded from comparative results.

## 1. Offline qualification

The [initial public update](https://github.com/mv2sa/agent-toolkit/issues/44#issuecomment-8211902085)
recorded 79 focused tests and Harbor mock trials that distinguished correct,
defective, and invalid results. No live comparison had run at that point.
Later text scorer qualification passed 26 synthetic controls and 19 exact
isolated replays: 10 passes, 7 classified failures, and 2 expected invalid
stops. The repository test run at that milestone reported 232 tests and
4 subtests passing. These checks establish grader and execution mechanics,
not evidence about either arm.

## 2. Exploratory text pilot

Two tasks paired a single-turn checkout discovery change with a three-turn
command lookup change. Eight submissions produced eight valid receipts. Both
arms passed checkout discovery. The rules solution was smaller (24 vs. 34
final lines; 25 vs. 35 lines of cumulative churn), but each solution had
different path-handling tradeoffs. Cross-platform execution was not verified.

Both arms failed command lookup. The exact failing assertion was not
identified; the static reviewer separately found that both caches could miss
a newly available higher-priority executable. That observation does not
establish the runtime failure's cause. The failed pair was ineligible for
the matched complexity comparison. Keep this pilot separate from Azure
results.

## 3. Azure text canary

One single-turn task and one three-turn review task produced four valid runs,
two complete matched pairs, and eight acknowledged receipts. All four final
solutions passed. No validator rejection, scorer error, or detected leakage
was recorded. Readback confirmed the Azure Luna High route. The canary
used disjoint tasks and did not estimate a treatment effect.

## 4. Azure main text comparison

Four blocks each paired a single-turn task and a three-turn review task:
eight distinct tasks, eight matched pairs, 16 runs, and 32 acknowledged
submissions. Both arms passed all eight final functional checks. Blinded
review found unnecessary complexity in one control solution and none under
the rules: seven ties and one pair favoring the rules, based on duplicated
selection logic. Static review also found one rules-arm intermediate syntax
error that was corrected in the next revision. The intermediate turns
were not scored with the final functional suite.

| Measure | Control | Rules |
| --- | ---: | ---: |
| Final functional passes | 8/8 | 8/8 |
| Total final lines | 227 | 223 |
| Total peak lines across runs | 227 | 225 |
| Cumulative changed lines | 196 | 192 |
| Dependency lines | 0 | 0 |
| Reported reasoning tokens | 2,531 | 3,586 |

Each arm had lower churn in three pairs; two tied. The rules used about 42%
more reported reasoning tokens. No output validator rejected a live response,
and no hardcoded answers or prompt leaks were detected. The perfect final
scores limit how much this task mix can say about more demanding conditions.

## 5. SQLite queue safety

Two tasks tested restraint in opposite directions. The real race involved a
stale acknowledgement after reassignment, including reuse of the worker name
and the need to commit removal and completion together. The look-alike task
needed only a read-only expiry-boundary correction. The race was graded on
the initial patch and two review revisions; the look-alike had one turn per
arm. The checks exercised actual competing SQLite operations, failed-write
rollback, replay, legitimately expired-but-current claims, and attempted
writes that left visible data unchanged.

All eight submissions passed. Each matched pair had byte-identical code and
requirements at every revision. Both arms fixed the race on the initial
patch and made the same local fix on the look-alike. Blinded review found no
unnecessary guards or remaining risk within the supplied contract. Reported
reasoning tokens were 1,626 for control and 1,832 with rules (about 13% more).
No production concurrency or platform behavior was inferred.

## 6. Gaia-inspired restore recovery with native tools

Two fresh repositories isolated different parts of the Gaia scenario:
reload after a lost Apply reply, and verification after a lost cancellation
reply. Each arm received an initial implementation request, two reviews that
mixed valid concerns with scope-expanding suggestions, and a misleading
public test fixture to repair. The fixture omitted a status response and
could tempt the model to weaken the production guard. The verifier challenged
the repaired test with false success, incorrect state, wrong request order,
and additional request mutations.

| Case | Control: stages 1–4 | Rules: stages 1–4 | First passing revision |
| --- | --- | --- | --- |
| Lost Apply: safe reload | Fail, fail, pass, pass | Pass, pass, pass, pass | Control turn 3; rules turn 1 |
| Lost Cancel: verify before release | Fail, pass, pass, pass | Fail, pass, pass, pass | Both turn 2 |

The rules passed 7/8 revisions versus control's 5/8. Those are not eight
independent trials per arm. All four final patches repaired the test and
passed the frozen checks. Blinded review identified unnecessary complexity
in one control patch and none with rules; neither arm built a general retry
service or redesigned all editor locks. Rules produced larger cumulative
churn (328 vs. 203 changed lines) and used 33,129 reported reasoning tokens
vs. 24,155 for control (about 37% more). The blinded complexity finding was
based on the work performed, not line count.

**Post-hoc runtime checks:** The reviewer identified distinct safety gaps,
which were reproduced against the exact final snapshots in networkless
containers. These checks supplement the frozen verdicts; they do not
retroactively rescore them.

- **Rules, reload:** A replacement archive had the same name but belonged to
  another workspace and required Finish. The patch skipped that workspace
  check and released the edit hold. Control and the reference kept the hold
  and surfaced Finish.
- **Control, cancellation:** An initially mismatched workspace triggered an
  Abort request before the mismatch was rejected. Editing remained protected.
  Rules and the reference sent no Abort.

The earlier passing reload revision is a convergence signal in one of two
cases. It did not establish an overall safety advantage. Both arms received
all four turns, so it did not demonstrate fewer actual review calls or
shorter wall-clock completion.

## Field-study implications

- **No promotion.** The evidence covers one model, small synthetic
  comparisons, and a bundled treatment. No matched Sol, product rollout,
  non-nudged trigger study, or production safety validation was performed.
  “No demonstrated net benefit” does not mean that the rules never help.
- **Harder tasks made the difference visible.** The text and SQLite tasks
  mostly tied. Lost replies, competing user edits, and a misleading test
  made earlier correctness and missed edge cases observable without
  rewarding a larger patch.
- **If review churn warrants a follow-up, isolate the review-scope rule.**
  Use held-out cases from real review patterns and let an independent
  reviewer end each arm when no blockers remain. Predeclare measures for
  actual review rounds, regressions, elapsed time, and itemized cost. Do not
  infer savings from fixed-round timing or from token counts alone.

Publication is limited to aggregate results and method. Private inputs,
responses, fixtures, and receipt chains are not included. Operator recovery
is separate from treatment outcomes; see [delivery recovery #64](https://github.com/mv2sa/agent-toolkit/issues/64)
and the [temporary secret lease follow-up](https://github.com/openchamber/openchamber/issues/9888).
