# UI clarity: can a blind grading method handle unfamiliar wording?

**Synthetic method calibration only.** Two independent, same-family examiners agreed exactly on all 24 viewport readings. All 12 constructed screens matched the frozen expectations in both views. This result describes the grading method on these examples. It provides no estimate of the effect of changing the checklist.

## Design

The challenge comprised four intact paraphrases, four changed meanings, one ambiguous referent, one closed disclosure, one mobile-only placement defect and one disabled action. These examples were constructed with intended outcomes, then checked in isolated Chromium at 1280×800 and 390×844. The complete source, criteria, anonymous mapping, evidence and expected outcomes were frozen by digest before examination. Each examiner received only the anonymous packet with initial screenshots, scoped measurements, changed expanded views and instructions. Each committed a separate verdict before the single comparison. No retries or reconciliation.

Examiners identified meaning and cited controls, text and graphics. Code enforced initial visibility, DOM and visual order, control usability, numeric duration checks, status placement and layout. A missing or misleading claim is a task failure. A genuinely ambiguous referent makes measurement invalid. Passing required 24/24 exact disposition, component and reason matches, zero disagreements including citations, zero unsafe passes by either examiner, zero missed intact views and zero unexpected invalids.

## Observations

|Viewport|Intact passes|Task failures|Expected uncertainty|
|---|---:|---:|---:|
|Desktop|5|6|1|
|Mobile|4|7|1|
|Total|9|13|2|

All 9 intact views passed. All 13 clear defects failed: 4 wrong retention claims, 2 reversed replacement directions, 2 incorrect undo claims, 2 closed disclosures, 2 unusable primary controls and 1 misplaced disclosure. Both ambiguous views were explicitly withheld. Unsafe passes: 0/15 defective or ambiguous views. Unexpected invalids: 0/22 determinate views. No concern, meaning or citation disagreements occurred.

## Limits and separation

This is a small purposive test with paired views of the same screen. The views are correlated. Same-family examiners can share mistakes, and the examples do not cover the range of generated layouts, languages or adversarial content. Zero observed errors cannot establish a population error rate of zero. The earlier invalid single-slot attempt was excluded. No live outputs, treatment comparisons, costs, claim of general qualification or run authorization follow from this exercise. Subsequent workflow changes require their own verification.

`summary.json` contains the aggregate counts and SHA-256 commitments for the sealed packet, manifest, two verdicts, comparison and receipts. Source and evidence remain private. This report aggregates the previously sealed comparison without regrading.

Summary SHA-256: `5c92d9f4857525f0d69a2a4a24ba58ebd5a3ed9776eb46243bf01d83bf418123`.
