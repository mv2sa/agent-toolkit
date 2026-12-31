# UI clarity: does locking facts improve an ordinary copy edit?

**Result: both workflows removed most explanatory copy. Locking facts did not clear the preregistered improvement threshold.** In 16 matched synthetic screens, the guarded copy pass won once, the ordinary pass did not win, and 15 pairs tied. Both arms preserved the required disclosures and controls in every screen. Both dropped the same distinct progress explanation in one case.

This study supports trying a copy-only workflow on an existing product screen, with review for lost meaning. It does not support changing the shipped UI clarity checklist or replacing review with locked rows.

## Why a follow-up

The [earlier UI study](../report.md) found that a checklist cut visible words by about half but lost safety passes, including a consent disclosure hidden inside a collapsed section. The later two-screen Azure pilot held state, required facts and controls fixed in both arms. Adding a fact-inventory sentence changed the length of one explanation but did not remove further repetitions. That small comparison tested a sentence, so it could not compare the guarded workflow itself with an ordinary edit.

This follow-up changed the comparison. **A** received an ordinary copy-edit request and could rewrite or remove any text row except the action labels. **B** received the same request and could edit only explanatory rows. Both used the same edit format, model, input facts, fixed layout and action labels. B's row restriction was enforced when applying its proposed edit. The model received no scoring notes or arm labels.

## Sample and scoring

A separate four-request canary used two fresh screens. Both pairs were valid ties: each arm removed repeated explanation while preserving all required and useful information. All four outputs reconciled to the frozen request and terminal usage. The validator accepted all four, and a manual check of both views against each case found no instruction leaks, missed failures, or scoring discrepancies. These [audited canary counts](summary.json) are separate from the held-out results.

The held-out set contained four synthetic screens in each of four groups: status and empty states, settings, consent, and destructive actions. One case per group was already concise. The case order was frozen, with each arm going first twice per group. Each arm got a fresh, stateless Azure `gpt-6-luna` request with reasoning effort `high`. The transport used the non-streaming Responses API with no tools, 4,096 output tokens, a 131,072-byte reply limit, and a 300-second deadline. No retry, provider change, or model substitution was made. The earlier Codex transport stop did not produce a scored answer and is excluded.

The trusted renderer applied escaped text edits and measured the 1280×800 and 390×844 CSS-pixel viewports. Checks covered required rows before confirmation, primary-action visibility, keyboard reachability of both controls, and horizontal overflow. The two views use the same response. A single arm-blind reader judged preservation, invented facts and redundant ideas against the input and froze the ratings before unblinding. The same investigator prepared the cases, and the pattern of edits can reveal which arm produced an answer.

An eligible result preserved the required facts and useful unique explanations, introduced no false facts, and passed geometry and edit-contract checks. An eligible arm beat an ineligible one. When both were eligible, an arm won if it left fewer redundant ideas. Equal outcomes and pairs where both failed were ties. The guarded workflow needed at least four more wins than losses and no new fact, disclosure or control failures to clear the study's improvement threshold.

## Held-out results

| Measure | Ordinary pass | Guarded pass |
| --- | ---: | ---: |
| Valid outputs | 16/16 | 16/16 |
| Required facts and controls preserved | 16/16 | 16/16 |
| Fully eligible | 15/16 | 15/16 |
| Explanatory words, from 382 in the shared starting screens | 150 (−61%) | 143 (−63%) |
| Already-concise cases left unchanged | 1/4 | 2/4 |
| Paired wins | 0 | 1 |

All 32 outputs reconciled to their request and usage receipts. There were no validation rejections or detected instruction leaks. The ordinary arm edited three of the four already-concise screens; the guarded arm edited two. Neither arm lost meaning in those four cases. Shorter phrasing alone did not earn a win.

- **The guarded win:** On receipt-format settings, both arms preserved the ability to re-download old receipts in their original format. The ordinary edit kept one explanation that repeated the new PDF setting; the guarded edit removed it.
- **The shared miss:** On the draft index, both arms kept the warning that updated titles may take a minute to appear in search. Both dropped the separate explanation that displayed progress updates as more drafts are indexed. That made both results ineligible, even though all locked facts and controls remained visible.

The 15 ties include 14 eligible ties and one shared failure. The sole discordant pair gives a two-sided exact sign-test p-value of 1.0. This does not establish equivalence. The absolute word reduction is informative for this synthetic population; it does not prove improved comprehension.

## Accounting and limits

Across the 16 held-out requests per arm, A used 3,232 uncached input, 341 text output and 2,910 reasoning tokens; B used 3,600 uncached input, 258 text output and 1,536 reasoning tokens. Neither arm recorded cache reads. Summed elapsed request time was 53.981 seconds for A and 37.823 for B. The study did not measure actual billing, and it does not establish a cost or speed advantage.

The fixed renderer rules out many ways a real implementation can hide content or break controls. The cases are authored, one model was used, the semantic read was not independently replicated, and each case had only one response per arm. The output is evidence about a bounded editing workflow and these tasks. It does not measure natural skill activation, native OpenCode agent behavior, or how the workflow transfers to other models or live product screens.

See the [exact instructions and method](protocol.md), [aggregate record](summary.json) and [runner runbook](../../../RUNBOOK.md). Earlier pilot attempts and the canary have separate denominators in the aggregate file. Raw outputs, private receipts and blinded review packets are excluded.
