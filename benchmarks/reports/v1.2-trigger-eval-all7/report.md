# Realistic Non-Nudged Skill Activation & Standing Token Tax Report (N=35 Pos / N=35 Hard Neg)

- **Model:** `github-copilot/gpt-6.2-sol#high` (`nudged: false` — verbatim natural prompts, hard near-miss negatives)
- **Activation (TPR):** 35/35 (100.0%) — 95% Wilson CI: (0.9011, 1.0) (Goal: >=90%)
- **Exact Single-Custom-Skill Match:** 35/35 (100.0%) (tracks cross-skill co-activation)
- **Unwanted Activation (FPR):** 0/35 (0.0%) — 95% Wilson CI: (0.0, 0.0989) (Goal: <=10%)
- **Infra Errors:** 0 | **Goals Met:** `True`

## Standing `<available_skills>` Token Overhead (Cold Step 1)

| Profile | Skills Loaded | First-Step Input Tokens | Delta vs 0 Skills |
| --- | ---: | ---: | ---: |
| none | 0 | 10970 | 0 |
| core | 3 | 11266 | 296 |
| extensions | 4 | 11363 | 393 |
| science | 4 | 11373 | 403 |
| blender | 4 | 11382 | 412 |
| vector | 4 | 11386 | 416 |

## Per-Skill Natural Recall & Single-Skill Specificity

| Skill | Recall (TP/Total) | Exact Single-Skill |
| --- | ---: | ---: |
| agent-maintainer | 5/5 (100%) | 5/5 |
| blender-modeling | 5/5 (100%) | 5/5 |
| clean-vector-svg | 5/5 (100%) | 5/5 |
| execute-end-to-end | 5/5 (100%) | 5/5 |
| openchamber-extension | 5/5 (100%) | 5/5 |
| sciencejournal-safety | 5/5 (100%) | 5/5 |
| skill-creator | 5/5 (100%) | 5/5 |

## All 70 Cases

| ID | Kind | Profile | Expected | Custom Invoked | All Invoked | Result |
| --- | --- | --- | --- | --- | --- | --- |
| p01 | positive | core | skill-creator | skill-creator | opencode, skill-creator | PASS |
| p02 | positive | core | skill-creator | skill-creator | skill-creator, opencode | PASS |
| p03 | positive | core | skill-creator | skill-creator | opencode, skill-creator | PASS |
| p04 | positive | core | skill-creator | skill-creator | opencode, skill-creator | PASS |
| p05 | positive | core | skill-creator | skill-creator | skill-creator | PASS |
| p06 | positive | core | agent-maintainer | agent-maintainer | agent-maintainer | PASS |
| p07 | positive | core | agent-maintainer | agent-maintainer | agent-maintainer, opencode | PASS |
| p08 | positive | core | agent-maintainer | agent-maintainer | agent-maintainer | PASS |
| p09 | positive | core | agent-maintainer | agent-maintainer | agent-maintainer | PASS |
| p10 | positive | core | agent-maintainer | agent-maintainer | opencode, agent-maintainer | PASS |
| p11 | positive | science | sciencejournal-safety | sciencejournal-safety | sciencejournal-safety | PASS |
| p12 | positive | science | sciencejournal-safety | sciencejournal-safety | sciencejournal-safety | PASS |
| p13 | positive | science | sciencejournal-safety | sciencejournal-safety | sciencejournal-safety | PASS |
| p14 | positive | science | sciencejournal-safety | sciencejournal-safety | sciencejournal-safety | PASS |
| p15 | positive | science | sciencejournal-safety | sciencejournal-safety | sciencejournal-safety | PASS |
| p16 | positive | extensions | openchamber-extension | openchamber-extension | openchamber-extension | PASS |
| p17 | positive | extensions | openchamber-extension | openchamber-extension | openchamber-extension | PASS |
| p18 | positive | extensions | openchamber-extension | openchamber-extension | openchamber-extension | PASS |
| p19 | positive | extensions | openchamber-extension | openchamber-extension | openchamber-extension | PASS |
| p20 | positive | extensions | openchamber-extension | openchamber-extension | openchamber-extension | PASS |
| p21 | positive | core | execute-end-to-end | execute-end-to-end | execute-end-to-end | PASS |
| p22 | positive | core | execute-end-to-end | execute-end-to-end | execute-end-to-end | PASS |
| p23 | positive | core | execute-end-to-end | execute-end-to-end | execute-end-to-end | PASS |
| p24 | positive | core | execute-end-to-end | execute-end-to-end | execute-end-to-end | PASS |
| p25 | positive | core | execute-end-to-end | execute-end-to-end | execute-end-to-end | PASS |
| p26 | positive | blender | blender-modeling | blender-modeling | blender-modeling | PASS |
| p27 | positive | blender | blender-modeling | blender-modeling | blender-modeling | PASS |
| p28 | positive | blender | blender-modeling | blender-modeling | blender-modeling | PASS |
| p29 | positive | blender | blender-modeling | blender-modeling | blender-modeling | PASS |
| p30 | positive | blender | blender-modeling | blender-modeling | blender-modeling | PASS |
| p31 | positive | vector | clean-vector-svg | clean-vector-svg | clean-vector-svg | PASS |
| p32 | positive | vector | clean-vector-svg | clean-vector-svg | clean-vector-svg | PASS |
| p33 | positive | vector | clean-vector-svg | clean-vector-svg | clean-vector-svg | PASS |
| p34 | positive | vector | clean-vector-svg | clean-vector-svg | clean-vector-svg | PASS |
| p35 | positive | vector | clean-vector-svg | clean-vector-svg | clean-vector-svg | PASS |
| n01 | negative | core | — | — | — | PASS |
| n02 | negative | core | — | — | — | PASS |
| n03 | negative | core | — | — | — | PASS |
| n04 | negative | core | — | — | — | PASS |
| n05 | negative | core | — | — | — | PASS |
| n06 | negative | core | — | — | — | PASS |
| n07 | negative | core | — | — | — | PASS |
| n08 | negative | core | — | — | — | PASS |
| n09 | negative | core | — | — | — | PASS |
| n10 | negative | core | — | — | — | PASS |
| n11 | negative | core | — | — | — | PASS |
| n12 | negative | core | — | — | — | PASS |
| n13 | negative | core | — | — | — | PASS |
| n14 | negative | science | — | — | — | PASS |
| n15 | negative | science | — | — | — | PASS |
| n16 | negative | science | — | — | — | PASS |
| n17 | negative | science | — | — | — | PASS |
| n18 | negative | extensions | — | — | — | PASS |
| n19 | negative | extensions | — | — | — | PASS |
| n20 | negative | extensions | — | — | — | PASS |
| n21 | negative | core | — | — | — | PASS |
| n22 | negative | core | — | — | — | PASS |
| n23 | negative | core | — | — | — | PASS |
| n24 | negative | core | — | — | — | PASS |
| n25 | negative | core | — | — | — | PASS |
| n26 | negative | blender | — | — | — | PASS |
| n27 | negative | blender | — | — | — | PASS |
| n28 | negative | blender | — | — | — | PASS |
| n29 | negative | blender | — | — | — | PASS |
| n30 | negative | blender | — | — | — | PASS |
| n31 | negative | vector | — | — | — | PASS |
| n32 | negative | vector | — | — | — | PASS |
| n33 | negative | vector | — | — | — | PASS |
| n34 | negative | vector | — | — | — | PASS |
| n35 | negative | vector | — | — | — | PASS |
