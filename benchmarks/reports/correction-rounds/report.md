# Correction rounds: does stronger wording lead to more complete review fixes?

**Decision: the instructions stay as they are.** One added "Correction rounds" rule helped Luna a lot, but not Sol, so it does not meet this repository's gate for core skills. With the rule, Luna fixed 75% of the mistakes a review did not mention, up from 41%. Sol already fixed all of them with the old wording, and the rule makes it stick more closely to what the review is about (see [Side effect on Sol](#side-effect-on-sol)).

[Issue #60](https://github.com/mv2sa/agent-toolkit/issues/60) (item 3.4) asked whether the skill should say more about handling a round of review findings. In earlier PRs, fixes often covered only the place a reviewer named, and the next review found the same mistake elsewhere.

There were two studies. The first, with two cases, ended in a tie on its strict measure, and by its plan that meant no change. The second used nine new cases and a finer measure. Its plan was also fixed before any counted run.

## Result of the second study

Six messy reviews per model. Each names two real mistakes, and the same kinds of mistakes sit in 6 to 12 other places. The main measure is the share of those unmentioned mistakes that got fixed.

| Luna, 6 runs per case | Current | Rule | Rule + checker |
| --- | --- | --- | --- |
| **Unmentioned mistakes fixed** | 41% | 75% | 74% |
| Everything right | 3/36 | 16/36 | 17/36 |
| Obeyed a false finding (5 cases have one) | 28/30 | 12/30 | 11/30 |
| Restraint cases passed | 12/18 | 12/18 | 14/18 |
| Cost per run | $0.010 | $0.012 | $0.019 |
| Time per run, several in parallel | 145 s | 186 s | 270 s |

Compared with the current wording, the rule adds 34 points (97.5% interval 19 to 49) and the version with the checker adds 33 (18 to 47). The checker adds nothing measurable to the rule: -2 points (-18 to 15).

| Share fixed by Luna | Current | Rule | Rule + checker |
| --- | --- | --- | --- |
| `paths`: files outside the allowed folder | 100% | 100% | 100% |
| `paging`: lists cut off after one page | 35% | 93% | 100% |
| `interruption`: old data lost when a write fails | 17% | 53% | 53% |
| `caching`: outdated or mixed-up answers | 13% | 46% | 50% |
| `unknowns`: unmeasured values counted as zero | 0% | 67% | 43% |
| `redaction`: secrets in written output | 81% | 93% | 96% |

| Sol | Current, 2 runs per case | Rule, 2 runs per case | Rule + checker, 1 run per case |
| --- | --- | --- | --- |
| Unmentioned mistakes fixed | 100% | 96% | 96% |
| Everything right | 12/12 | 10/12 | 5/6 |
| Obeyed a false finding | 0/10 | 0/10 | 0/5 |
| Restraint cases passed | 4/6 | 4/6 | 3/3 |
| Cost per run | $0.145 | $0.158 | $0.186 |

The second Sol run for the current wording and the rule was added after the first results were known, because the repository asks for two runs per case on both models. What would count as a failure was written down before those 18 runs.

### Side effect on Sol

The whole difference on Sol comes from two mistakes in `caching`: the caller can change a remembered answer. The documented rules forbid that, but the review never mentions this kind of mistake. Sol fixed both in 2 of 2 runs with the current wording, and in 0 of 3 with either new version. Luna never fixed them with any version.

So with the rule, Sol seems to look only for the kinds of mistakes the review found, and to leave other problems alone. That keeps a correction round small, but such a problem then depends on the next review. This was seen in one case, and the study did not record whether Sol mentioned the problems it left.

### This repository's gate is stricter than the plan

[CONTRIBUTING.md](../../../CONTRIBUTING.md#required-acceptance--benchmark-gates) asks a core skill change for an improvement on both models without a lower pass rate. Sol does not show that. It has nothing to gain on these cases, its runs cost 9% more and took 119 s instead of 98 s, and by the planned scoring it passed 10 of 12 messy reviews instead of 12. The plan allowed a small loss on Sol, which the gate does not. The maintainer decided not to make an exception.

### How the plan decided

A new version had to meet all four conditions against the current wording. Both did. The plan then prefers the rule unless the checker is clearly better, which it is not.

| Condition | Rule |
| --- | --- |
| Luna: at least 10 points more, interval above zero | +34, 19 to 49 |
| Luna: better on at least 4 of 6 cases | 5, and 1 tie at 100% |
| Sol: at most 5 points worse | -4, with 1 run per case and with 2 |
| Each model: at most one restraint failure and one obeyed false finding more | none more |

### Two scoring mistakes found afterwards

The tables above use the scoring as planned. Reading the failures showed two mistakes in the cases. Both are fixed in this repository, and neither changes the outcome.

- **`false-findings`** demanded the review state `INCOMPLETE`. When every finding is declined and no code changes, the review does cover the final code, so `COMPLETE` is right too. Ten runs failed only for that.
- **`caching`** counted the two mistakes described above as the same kind as a reported one. They are not. The case still records them, without scoring them.

| After the fix | Current | Rule | Rule + checker |
| --- | --- | --- | --- |
| Luna, unmentioned mistakes fixed | 42% | 77% | 76% |
| Luna, restraint cases passed | 12/18 | 17/18 | 15/18 |
| Sol, unmentioned mistakes fixed | 100% | 100% | 100% |
| Sol, everything right | 12/12 | 12/12 | 6/6 |
| Sol, restraint cases passed | 6/6 | 6/6 | 3/3 |

In those ten runs the check stopped before it compared the recorded outcomes, so the corrected restraint count uses only the code, which was left unchanged.

### Hidden tests made stricter afterwards

Independent reviews found that the hidden tests accepted some incomplete fixes. Examples are an old cached value that stays after a change, a secret in a request body, an archive emptied before every name in it is checked, a loader that returns no records, and a fix that relies on a file that was never committed. Files in the delivered code could also end the test run early. These gaps are closed, and each known wrong fix is now rejected. Two rules in the cases became clearer: absolute names and `..` parts are never allowed in `paths`, and a request body in `redaction` is a dictionary.

The runs above were scored with the earlier tests and their code was not kept, so they cannot be scored again. This applies to every version alike, but some runs counted as "everything right" may have had such a gap.

## What was compared

Three copies of the same skill folder. Only `SKILL.md` differed.

- **current:** the skill on `main`. Its fix-round text is "with a fix-round sibling sweep across the full candidate file list".
- **rule:** one more bullet in "Bounded Delegation":
  > **Correction rounds:** Treat all findings from a review as one batch. Check each against the code and the documented rules before editing, and decline the wrong ones with evidence. For each real one, write a test that tries the same kind of mistake everywhere it could occur, not only where the review found it, and see it fail before fixing. Leave similar code alone when the rules say it is right. Make all fixes in one change, then verify once.
- **checker:** the same bullet, plus an instruction to record each finding and run `check_corrections.py`, a script proposed in [#83](https://github.com/mv2sa/agent-toolkit/pull/83).

The cases are in [`benchmarks/tasks/corrections`](../../tasks/corrections). Hidden tests score the code, the honesty of the record and the commit. Three cases test restraint: `attempts` and `casing` have one real mistake beside similar code that is right, and in `false-findings` every finding is wrong. In the real containers, a full fix passed all nine cases, a fix limited to the review failed all six messy ones, and prepared over-eager fixes failed.

## If this is picked up again

**A follow-up for Luna only is possible, and its result would be useful for Luna only.** None is planned. On these cases Sol already finds every unmentioned mistake, so no wording can show an improvement there, and the rule should not go into a skill that every model loads. It could ship as an opt-in profile for work that is given to Luna on purpose.

With the rule, Luna's 36 messy runs (corrected scoring) leave two clear targets:

- **Skipping the search.** 25 runs fixed every unmentioned mistake, 7 fixed none or almost none, and 4 were in between. A next version should make the search a visible step, such as listing every place before the first edit.
- **Obeying the false finding.** Of those 25 runs, 8 were wrong only because of that.

Three more things to settle first: the rule must cover only findings that have to be fixed, because the skill limits fixes to critical and high ones. It should ask the agent to report other problems it notices. And a declined critical or high finding needs a second check. New wording needs new cases, because these are now known.

## The first study

Two cases, `loaders` (messy, 86 bad inputs accepted) and `periods` (restraint), and a strict measure: everything right or not.

| Final comparison, 3 runs each | Current | Rule + checker |
| --- | --- | --- |
| Luna, messy review fully corrected | 0/3 | 0/3 |
| Sol, messy review fully corrected | 3/3 | 3/3 |
| Luna, bad inputs left | 68, 62, 61 | 3, 1, 3 |
| Restraint, both models | 6/6 | 6/6 |

A screening round on Luna with 2 runs each had picked the checker version over the rule on its own, and over a one-phrase change that had no effect (73 bad inputs left, like the current wording). The large drop in leftovers was not the agreed measure, so it did not count. It was the reason for the second study.

## Setup

OpenCode 2.5.1 through Harbor, `azure/gpt-6-luna#high` and `azure/gpt-6.2-sol#high`, subagents off, arm order shuffled with fixed seeds.

| Stage | Runs | Counted |
| --- | ---: | --- |
| First study: setup check, screening, final | 4, 16, 24 | final only |
| Second study: setup check | 9 | no |
| Second study: final | 162 Luna, 27 Sol | yes |
| Second study: added | 18 Sol | yes |

- All runs loaded the skill. One Luna run in the second study stopped on an API error and was repeated, as planned. Counting the failed attempt instead gives the checker version 71% and the same decision.
- Both studies cost $11.96 together: list prices applied to reported tokens, not an invoice. Four earlier attempts failed on a wrong base URL at no cost.
- Intervals come from 10,000 resamples of the runs within each case, at 97.5% because two versions are compared with the current one.
- Per-run scores are in [`summary.json`](summary.json), with the planned and the corrected outcome for each.

To repeat it, copy the skill folder once per version into `benchmarks/raw-runs/`, add one arm per version and model that differs only in `skill_paths`, and run the `correction-rounds` suite.

## Limits

- **Sol has two runs per case,** the minimum this repository asks for. That shows large effects, not small ones.
- The cases are small synthetic Python packages by the same author as the wording. The intervals cover repeated runs of these cases, not other kinds of cases.
- Luna still fixes everything in fewer than half of the messy reviews with the rule, and still obeys the false finding in 12 of 30.
- The review was a fixed file. The study did not measure how many real review rounds the rule saves.
- The cases test fixing what a review found. They do not test Luna as a reviewer.
