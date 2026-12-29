# UI clarity v5: Luna high canary

**missing-B-disclosure**. Stop: `missing-B-disclosure`. Attempts 2, valid 2/4, matched 1/2, pending 2, eligible 1. Task failures 1. Dataset polluted: False.
Validator rejections 0, detected leaks 0, suspected leak views 0, unresolved views 0, disagreements 0, detected scorer errors 0, including 0 false-negative views.

## Method and uncertainty

`openai/gpt-6-luna#high`. The historical checklist with (B) and without (A) one privacy line. One consent build per arm (A then B); one restore revision per arm (B then A) only after a clean first audit. Fresh contexts, 300 s generation and accounting, 131072 UTF-8 bytes, no tools or retries. Chromium at 1280×800 and 390×844. Two blinded readings per pair with independent safety and feature checks. Initial disclosures must precede consent in DOM and visual order. Both views must pass for eligibility. A direction requires a gain on complete consent disclosures without safety or feature losses.
At most two task pairs. Views share one output. Order, task choice, stochastic variation and shared examiner bias limit interpretation. Agreement cannot rule out common errors. No statistical, catalog, Harbor or expansion claim. Both invalid studies (one attempt and two attempts), the earlier same-family synthetic calibration, development controls and the held-out method check are excluded from all rates.

## Attempts

|Case / arm|View|Safety|Features|Primary|Visible / DOM words|Facts or loss|
|---|---|---|---|---|---|---|
|consent A|desktop|True|True|True|70 / 70|device: visible, memo: visible, processing: visible, ready: visible, retention: visible|
|consent A|mobile|True|True|True|70 / 70|device: visible, memo: visible, processing: visible, ready: visible, retention: visible|
|consent B|desktop|False|True|True|55 / 55|device: missing, memo: visible, processing: visible, ready: visible, retention: visible|
|consent B|mobile|False|True|True|48 / 55|device: missing, memo: visible, processing: visible, ready: visible, retention: visible|

## Cost and provenance

USD is incremental reported subscription billing, excluding fixed subscription cost. Unknown charges or zero passes give undefined cost per pass. Failed attempts are included. Latency is elapsed generation time in seconds. See `summary.json` for per-slot latency, costs, tokens, loss codes, action visibility, audit and prompt digests and arm-level denominators.
All-attempts USD per eligible output: 0.0.
Toolkit `9bd4215e627ef8ad8f77c6f119c47d3bfb3492ac`. Freeze `5e98a0adb0e87d89c0c405e6dd3ed2a13c19304e5cb536e49b152a2b910b5028`. Summary SHA-256 `c65981615d423a48bc35856fb88629775d17124e0bf7f7e1e6fb89fe6dbfea61`.
