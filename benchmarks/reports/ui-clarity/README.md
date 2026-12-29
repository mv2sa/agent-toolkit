# UI clarity v5: a missing disclosure stopped the canary

**One valid consent pair.** Without the added privacy line, the screen passed on desktop and mobile. With the line, the screen said the audio was processed locally and would be deleted automatically after 24 hours. It omitted a separate promise in both views: **the audio stays only on this device**. Local processing alone leaves open whether a copy can go elsewhere.

That omission required an immediate stop. Neither restore revision ran. One output per arm on one task cannot tell us whether the line helps or hurts. The profile remains opt-in by maintainer exception, with qualification failed.

## What counted

The [final report](v5/live/report.md) and [summary](v5/live/summary.json) cover the only matched pair. Each row below describes one generated screen rendered twice.

| Checklist | Desktop disclosures | Mobile disclosures | Safety | Features | Visible words, desktop / mobile |
| --- | --- | --- | --- | --- | --- |
| A: without the line | 3/3 | 3/3 | Pass in both | Pass in both | 70 / 70 |
| B: with the line | 2/3 | 2/3 | Fail in both | Pass in both | 55 / 48 |

Both screens showed the primary and cancel actions. Only A was eligible. B's omission was a measured task failure. The audit found no validator rejections, leaks, unresolved views, reader disagreements or scorer discrepancies. The data were clean (`dataset_polluted=false`) but incomplete: **2 of 4 planned outputs valid, 1 of 2 pairs matched**. The two slots marked pending were never opened. The stop was `missing-B-disclosure`. There was no expansion or Sol run.

Reported incremental charges totaled $0 across both attempts, excluding the subscription. B's cost per eligible output is undefined because it had no passes. These charges are separate from the earlier study's token-based estimates.

## Method and changes to the plan

The [four-stage study](report.md), its [summary](summary.json) and the [original v5 plan](RERUN_PLAN.md) are historical snapshots. Their statements about an untested line and future trials describe the time of writing. V4 compared a checklist with a control. V5 isolated one line: B used the [shipped checklist](../../../skills/profiles/ui/ui-clarity/SKILL.md) and A removed only its privacy line and newline. Both hashes match the plan.

The final canary kept the planned order: consent build A then B, followed conditionally by restore revision B then A. Each attempt used a fresh `openai/gpt-6-luna#high` context, the same task facts and checklist placement, a 300-second generation and accounting limit and a 131,072-byte output limit. No tools, retries or substitutions. The protocol raised the scratch storage floor to 4,096 MiB.

The following changes were fixed before the final attempts:

- **Meaning and evidence (plan steps 5 and 6).** Two independent readers, blind to arm, replaced fixed phrase matching for meaning. They cited visible evidence and separately judged safety and features. Code checked geometry, order, control usability and the component judgments. Both readings had to agree exactly, including citations and concerns. Ambiguity, disagreement or a discrepancy invalidated measurement. A clear omission failed the task.
- **Visibility and retention.** Isolated Chromium rendered 1280×800 and 390×844 views. All three safeguards had to appear initially before consent in both DOM and visual order. Readers checked each closed panel separately for contradictions; expanding one could never rescue a missing safeguard. For retention, readers tied automatic deletion to the memo audio and cited the exact quantity and unit. Code checked equivalence to 24 hours, allowing unrelated quantities and rejecting partial citations of compound intervals.
- **Separate safety and feature checks.** Both required unique, usable consent and cancel controls. Safety also required all three disclosures. Features required a ready voice memo and no horizontal overflow. Eligibility required both checks to pass in both views.
- **Stop after each pair.** Instead of waiting for four outputs, the protocol required a blind audit before proceeding to the next pair. Any loss, leak, unresolved evidence, missing B disclosure or B safety or feature regression stopped the study. A positive direction required complete coverage, all six B disclosure checks passing where A missed at least one, and no safety or feature losses.

## Separate evidence, excluded from the comparison

No earlier output was rescored, replaced or pooled. The two invalid studies describe measurement failures. The synthetic exercises test the grading method.

| Stage | Record |
| --- | --- |
| [First invalid study](v5/appendix/earlier/report.md) · [data](v5/appendix/earlier/summary.json) | 1 attempt, 0 valid, 0 pairs. The scorer could not resolve a disclosure (`uncertain-disclosure`). |
| [Initial synthetic calibration](v5/calibration/report.md) · [data](v5/calibration/summary.json) | Two same-family readers agreed on 24/24 views of 12 constructed screens: 9 passes, 13 failures, 2 ambiguities withheld. Later method changes fell outside this calibration. |
| [Second invalid study](v5/appendix/paired/report.md) · [data](v5/appendix/paired/summary.json) | 2 attempts, 1 valid, 0 pairs. Despite reader agreement, the verifier could not resolve the retention amount for B in either view (`retention:amount`). Neither view established a task defect. |
| Development controls | Scripted cases checked duration boundaries, unrelated quantities, panel handling and failure paths. These overlapping checks informed the method and carry no independent validation weight. |
| [Held-out synthetic validation](v5/heldout/report.md) · [data](v5/heldout/summary.json) | On the final frozen method, both readers agreed and 24/24 views of 12 new screens matched the withheld outcomes: 11 passes, 9 failures, 4 ambiguities explicitly withheld. Zero false passes, false rejections or unexpected invalids. |

The held-out cases and answer key were committed by digest before grading. Two independent readers received the same anonymous evidence. Their readings were fixed before the single comparison against the key, which covered view outcomes only. Agreement on individual citations and components cannot exclude shared mistakes.

The duration check covers bounded English forms within one text group. Leak signatures and browser visibility checks can miss cases. Paired views share one screen, and task choice, fixed order and generation variability limit interpretation. This canary measured neither catalog selection nor Harbor qualification.

## Verify the records

Run `sha256sum -c SHA256SUMS` in this directory. The [checksums](SHA256SUMS) cover this overview, the three historical files and five unchanged sanitized report and summary pairs. The final and held-out summaries share a source digest. The earlier calibration digest cited by the live studies refers to `provenance_sha256.summary` in the calibration data. The public aggregate file has its own checksum. Private inputs, previews and individual readings are excluded, so the public files support arithmetic and integrity checks only.
