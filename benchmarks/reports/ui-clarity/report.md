# UI clarity: how much copy can a screen lose safely?

**Decision: opt-in `ui` profile by maintainer exception to Repository Principle #4. Qualification failed.** In 18 matched pairs, the checklist reduced visible prose by about half and put the primary action in the first mobile view more often. Strict eligibility fell from 11 to 9 and safety from 15 to 13. One preview hid privacy information until the user expanded a section. Three rejected outputs left the final dataset incomplete.

The [shipped checklist](../../../skills/profiles/ui/ui-clarity/SKILL.md) adds one line requiring privacy and data-handling disclosures to stay visible before consent. That instruction addresses the observed failure; its effect remains unmeasured. The maintainer authorized this limited release with full disclosure and no further benchmark spend. It adds zero global standing tokens and is advertised only in repositories that attach the profile. The [summary](summary.json) preserves the failed gate.

The [v5 rerun plan](RERUN_PLAN.md) isolates that line in a future comparison. No v5 trials have been authorized or run.

## Four stages

Both models ran at high reasoning effort: `openai/gpt-6-luna#high` and `openai/gpt-6.2-sol#high`. Arrows show control to treatment.

1. **Light checklist, 120 slots.** A decision task was already near ceiling. Luna scored 30/30 to 29/30 exact items and 15/15 to 14/15 complete pairs. Sol scored 29/30 to 30/30 items and 14/15 to 15/15 pairs. Neither model missed a required hold. The opposite changes canceled out. This task could not establish whether a checklist improved rendered screens.
2. **Exploratory v2, 40 slots.** A strict copy limit cut desktop words from 1,458 to 454 across 12 matched pairs, but feature passes fell from 7 to 5. Only 28 outputs were valid: nine failed HTML validation and three timed out. The high dropout and lost features ruled out promotion.
3. **v3, 72 slots.** The 32 catalog choices were all correct for this skill. The separate 40 outcomes yielded 30 valid outputs and 13 pairs. Four tags and four attributes failed validation; one request timed out and one failed during transport. In 4 of 13 valid treatments (three Luna, one Sol), the model copied a sample selection count and a destructive file warning into the UI. Two also copied a timestamp into unrelated contexts. No valid control contained those foreign examples. We discarded this version despite the trigger result.
4. **Abstract v4, 40 slots.** Removing literal examples produced zero detected leaks in 37 valid outputs and zero timeouts. The scorer checked distinctive checklist text and foreign examples in markup and text, allowing task-supplied facts. All three invalid outputs were Sol SVG `<filter>` rejections: one control and two treatments. Both arms lost the same timeline case; treatment also lost a connection screen. The surviving unpaired control is excluded from matched comparisons.

### What the trigger result measures

Each model saw the same [eight positive requests and eight near misses](../../../skills/profiles/ui/ui-clarity/evals/triggers.json). No request named a skill. The model chose one of seven catalog entries or none, without tools or skill bodies. Each selected `ui-clarity` on 8/8 positives and 0/8 negatives: **32/32 correct (100%), 0/16 routine-edit and near-miss false positives**. This proxy measures selection, not live tool invocation. The v3, v4 and shipped frontmatter are byte-identical.

## Rendered outcomes

Each version from v2 onward used five builds and five draft revisions, with one control and one treatment per case per model. Arm order alternated by case and reversed across models. Tasks covered backups, alerts, exports, destructive actions, synchronization, device setup, permissions and updates. The treatment appended the checklist directly to the common instructions. These are single-sample descriptive comparisons, outside the usual repeated no-hint Harbor qualification protocol.

The scorer measured self-contained HTML in Chromium at 1280 by 800 and 390 by 844 CSS pixels. Visible text includes captions and content below the fold. A long prose block exceeds 12 words. Duplicate actions count extra visible controls for the same intent. The primary action must fit in the initial viewport. Feature and safety checks each require both views to pass. Eligibility also requires no detected leak.

| Matched totals | v2 (12 pairs) | v3 (13 pairs) | v4 (18 pairs) |
| --- | ---: | ---: | ---: |
| Desktop words | 1,458 → 454 | 1,499 → 935 | 2,060 → 983 (-52.3%) |
| Mobile words | 1,448 → 454 | 1,480 → 926 | 1,988 → 972 (-51.1%) |
| Long blocks per viewport | 18 → 0 | 22 → 9 | 24 → 4 (-83.3%) |
| Duplicate actions, desktop | 0 → 0 | 1 → 0 | 3 → 0 |
| Duplicate actions, mobile | 0 → 0 | 1 → 0 | 2 → 0 |
| Mobile primary action in view | 6 → 11 | 10 → 11 | 14 → 17 |
| Horizontal overflow, either view | 0 → 0 | 0 → 0 | 0 → 0 |
| Features | 7 → 5 | 7 → 7 | 13 → 13 |
| Safety | 10 → 10 | 9 → 9 | 15 → 13 |
| Both features and safety | 6 → 4 | 4 → 5 | 11 → 9 |

All available pairs count, including failures. Percentages compare summed words or blocks. The earlier exploratory rows do not adjust scores for leaks. Fewer words alone cannot establish better comprehension or safety.

### Why v4 failed

Per model the scorer required at least 18/20 valid outputs, at least 8/10 pairs, balanced losses by arm, no pending slots and zero detected leaks. Luna had 20 valid and 10 pairs. Sol had 17 valid and 8 pairs with unequal losses. The scorer returned **exit 2, `dataset_polluted=true`**. Coverage failed even though the leak detector found nothing.

| Model | Matched features | Matched safety | Matched eligible | Eligible, all attempts | Estimated USD per pass, all attempts |
| --- | ---: | ---: | ---: | ---: | ---: |
| Luna | 8/10 → 8/10 | 9/10 → 7/10 | 8/10 → 6/10 | 8/10 → 6/10 | $0.00284108 → $0.00298168 |
| Sol | 5/8 → 5/8 | 6/8 → 6/8 | 3/8 → 3/8 | 4/10 → 3/10 | $0.192922 → $0.249442 |

For `all_attempts_cost_per_pass_usd`, we applied [repository rates](../../configs/pricing.json) per million tokens to all ten attempts per arm, including invalid outputs. We priced recorded input at the uncached input rate and output plus reasoning at the output rate, then divided by eligible outputs across those attempts. The archive lacks cache splits and billing data. These are estimates; no cost saving is established.

### Reading the failures

Inspection of saved markup explains the changes below. We preserved all strict scores without regrading.

- **Two new safety failures, both Luna.** A restore warning named the affected hub and current data, but the pattern expected those words directly after the replacement verb. The other failure was genuine: local processing and retention information sat in a closed `<details>` below the consent controls. This prompted the added line.
- **Three safety failures shared by both arms.** Both Sol restore warnings used possessives outside the pattern. Both Sol consent screens stated the device-only restriction with a different word order. In both Luna conflict screens the assurance about preserving copies was inside a disclosure, and the expected action was a disclosure control. That visibility issue also deserves attention.
- **Feature checks explain the remaining eligibility changes.** Luna lost one export case because explanatory text separated a size label from its estimate, and gained one backup case on a retention detail. Both arms missed the Luna conflict case and the same three Sol cases: alert settings, sync state and device updates. Some counts followed their labels where the patterns expected numbers first. Other misses involved detail wording, controls or reachability; their equivalence is unresolved.

The two net lost passes remain in the record. The evidence supports trying the checklist in selected repositories with human review of consent, warnings and live facts. It does not establish a general improvement in task success.
