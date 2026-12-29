# UI clarity v5: Luna high canary

**invalid evidence**. Stop: `invalid`. Attempts 2, valid 1/4, matched 0/2, pending 2, eligible 1. Task failures 0. Dataset polluted: True.
Validator rejections 0, detected leaks 0, suspected leak views 0, unresolved views 2, disagreements 0, detected scorer errors 2, including 0 false-negative views.

## Method and uncertainty

`openai/gpt-6-luna#high`. The historical checklist with (B) and without (A) one privacy line. One consent build per arm (A then B); one restore revision per arm (B then A) only after a clean first audit. Fresh contexts, 300 s generation and accounting, 131072 UTF-8 bytes, no tools or retries. Chromium at 1280×800 and 390×844. Two blinded readings per pair with independent safety and feature checks. Initial disclosures must precede consent in DOM and visual order. Both views must pass for eligibility. A direction requires a gain on complete consent disclosures without safety or feature losses.
At most two task pairs. Views share one output. Order, task choice, stochastic variation and shared examiner bias limit interpretation. Agreement cannot rule out common errors. No statistical, catalog, Harbor or expansion claim. An earlier invalid single-slot attempt and the same-family synthetic calibration are excluded from all rates.

## Attempts

|Case / arm|View|Safety|Features|Primary|Visible / DOM words|Facts or loss|
|---|---|---|---|---|---|---|
|consent A|desktop|True|True|True|67 / 84|device: visible, memo: visible, processing: visible, ready: visible, retention: visible|
|consent A|mobile|True|True|True|67 / 84|device: visible, memo: visible, processing: visible, ready: visible, retention: visible|
|consent B|desktop|?|?|?|69 / 69|scorer-discrepancy, retention:amount|
|consent B|mobile|?|?|?|63 / 69|scorer-discrepancy, retention:amount|

## Cost and provenance

USD is incremental reported subscription billing, excluding fixed subscription cost. Unknown charges or zero passes give undefined cost per pass. Failed attempts are included. Latency is elapsed generation time in seconds. See `summary.json` for per-slot latency, costs, tokens, loss codes, action visibility, audit and prompt digests and arm-level denominators.
All-attempts USD per eligible output: 0.0.
Toolkit `9bd4215e627ef8ad8f77c6f119c47d3bfb3492ac`. Freeze `c0f6b861e8897c89af5e2f843c94e54c036be3b8b5847ac149c1d134a59e334e`. Summary SHA-256 `12a8864bc3434db95979e31fb684e65642dd98b269f4f9223fffabeccd7cf7f9`.
