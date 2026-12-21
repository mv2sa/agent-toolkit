# Realistic Non-Nudged Skill Activation & Standing Token Tax Report (N=5 Pos / N=5 Hard Neg)

- **Model:** `github-copilot/gpt-6.2-sol#high` (`nudged: false` — verbatim natural prompts, hard near-miss negatives)
- **Activation (TPR):** 5/5 (100.0%) — 95% Wilson CI: (0.5655, 1.0) (Goal: >=90%)
- **Exact Single-Custom-Skill Match:** 5/5 (100.0%) (tracks cross-skill co-activation)
- **Unwanted Activation (FPR):** 0/5 (0.0%) — 95% Wilson CI: (0.0, 0.4345) (Goal: <=10%)
- **Infra Errors:** 0 | **Goals Met:** `True`

## Standing `<available_skills>` Token Overhead (Cold Step 1)

| Profile | Skills Loaded | First-Step Input Tokens | Delta vs 0 Skills |
| --- | ---: | ---: | ---: |
| none | 0 | 11980 | 0 |
| core | 3 | 12282 | 302 |
| extensions | 4 | 12367 | 387 |
| science | 4 | 12386 | 406 |
| blender | 4 | 12392 | 412 |
| vector | 4 | 12408 | 428 |

## Per-Skill Natural Recall & Single-Skill Specificity

| Skill | Recall (TP/Total) | Exact Single-Skill |
| --- | ---: | ---: |
| clean-vector-svg | 5/5 (100%) | 5/5 |

## All 10 Cases

| ID | Kind | Profile | Expected | Custom Invoked | All Invoked | Result |
| --- | --- | --- | --- | --- | --- | --- |
| p31 | positive | vector | clean-vector-svg | clean-vector-svg | clean-vector-svg | PASS |
| p32 | positive | vector | clean-vector-svg | clean-vector-svg | clean-vector-svg | PASS |
| p33 | positive | vector | clean-vector-svg | clean-vector-svg | clean-vector-svg | PASS |
| p34 | positive | vector | clean-vector-svg | clean-vector-svg | clean-vector-svg | PASS |
| p35 | positive | vector | clean-vector-svg | clean-vector-svg | clean-vector-svg | PASS |
| n31 | negative | vector | — | — | — | PASS |
| n32 | negative | vector | — | — | — | PASS |
| n33 | negative | vector | — | — | — | PASS |
| n34 | negative | vector | — | — | — | PASS |
| n35 | negative | vector | — | — | — | PASS |
