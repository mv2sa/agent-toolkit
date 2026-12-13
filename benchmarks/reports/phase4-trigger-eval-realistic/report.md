# Realistic Non-Nudged Skill Activation & Standing Token Tax Report (N=25 Pos / N=25 Hard Neg)

- **Model:** `github-copilot/gpt-6.2-sol#high` (`nudged: false` — verbatim natural prompts, hard near-miss negatives)
- **Activation (TPR):** 25/25 (100.0%) — 95% Wilson CI: (0.8668, 1.0) (Goal: >=90%)
- **Exact Single-Custom-Skill Match:** 21/25 (84.0%) (tracks cross-skill co-activation)
- **Unwanted Activation (FPR):** 0/25 (0.0%) — 95% Wilson CI: (0.0, 0.1332) (Goal: <=10%)
- **Infra Errors:** 0 | **Goals Met:** `True`

## Standing `<available_skills>` Token Overhead (Cold Step 1)

| Profile | Skills Loaded | First-Step Input Tokens | Delta vs 0 Skills |
| --- | ---: | ---: | ---: |
| none | 0 | 10723 | 0 |
| core | 5 | 11160 | 437 |
| extensions | 6 | 11257 | 534 |
| science | 11 | 11888 | 1165 |

## Per-Skill Natural Recall & Single-Skill Specificity

| Skill | Recall (TP/Total) | Exact Single-Skill |
| --- | ---: | ---: |
| agent-maintainer | 2/2 (100%) | 1/2 |
| diagnosing-bugs | 2/2 (100%) | 2/2 |
| openchamber-extension | 2/2 (100%) | 2/2 |
| peer-review | 1/1 (100%) | 1/1 |
| research-handoff | 2/2 (100%) | 2/2 |
| sciencejournal-audit | 2/2 (100%) | 2/2 |
| sciencejournal-operator | 2/2 (100%) | 1/2 |
| scientific-critical-thinking | 2/2 (100%) | 2/2 |
| skill-creator | 3/3 (100%) | 3/3 |
| skill-discovery | 2/2 (100%) | 2/2 |
| statistical-analysis | 1/1 (100%) | 1/1 |
| statistical-power | 2/2 (100%) | 2/2 |
| token-economy | 2/2 (100%) | 0/2 |

## All 50 Cases

| ID | Kind | Profile | Expected | Custom Invoked | All Invoked | Result |
| --- | --- | --- | --- | --- | --- | --- |
| p01 | positive | core | skill-creator | skill-creator | opencode, skill-creator | PASS |
| p02 | positive | core | skill-creator | skill-creator | opencode, skill-creator | PASS |
| p03 | positive | core | skill-creator | skill-creator | opencode, skill-creator | PASS |
| p04 | positive | core | skill-discovery | skill-discovery | skill-discovery | PASS |
| p05 | positive | core | skill-discovery | skill-discovery | skill-discovery, opencode | PASS |
| p06 | positive | core | agent-maintainer | agent-maintainer | agent-maintainer | PASS |
| p07 | positive | core | agent-maintainer | token-economy, agent-maintainer | token-economy, agent-maintainer, opencode | PASS |
| p08 | positive | core | research-handoff | research-handoff | research-handoff | PASS |
| p09 | positive | core | research-handoff | research-handoff | research-handoff | PASS |
| p10 | positive | core | token-economy | token-economy, agent-maintainer | opencode, token-economy, agent-maintainer | PASS |
| p11 | positive | core | token-economy | token-economy, agent-maintainer | opencode, token-economy, agent-maintainer | PASS |
| p12 | positive | upstream | diagnosing-bugs | diagnosing-bugs | diagnosing-bugs | PASS |
| p13 | positive | upstream | diagnosing-bugs | diagnosing-bugs | diagnosing-bugs | PASS |
| p14 | positive | science | sciencejournal-audit | sciencejournal-audit | sciencejournal-audit | PASS |
| p15 | positive | science | sciencejournal-audit | sciencejournal-audit | sciencejournal-audit | PASS |
| p16 | positive | science | sciencejournal-operator | sciencejournal-operator | sciencejournal-operator | PASS |
| p17 | positive | science | sciencejournal-operator | sciencejournal-operator, sciencejournal-audit | sciencejournal-operator, sciencejournal-audit | PASS |
| p18 | positive | science | scientific-critical-thinking | scientific-critical-thinking | scientific-critical-thinking | PASS |
| p19 | positive | science | scientific-critical-thinking | scientific-critical-thinking | scientific-critical-thinking | PASS |
| p20 | positive | science | statistical-analysis | statistical-analysis | statistical-analysis | PASS |
| p21 | positive | science | statistical-power | statistical-power | statistical-power | PASS |
| p22 | positive | science | statistical-power | statistical-power | statistical-power | PASS |
| p23 | positive | science | peer-review | peer-review | peer-review | PASS |
| p24 | positive | extensions | openchamber-extension | openchamber-extension | openchamber-extension | PASS |
| p25 | positive | extensions | openchamber-extension | openchamber-extension | openchamber-extension | PASS |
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
| n13 | negative | upstream | — | — | — | PASS |
| n14 | negative | upstream | — | — | — | PASS |
| n15 | negative | upstream | — | — | — | PASS |
| n16 | negative | science | — | — | — | PASS |
| n17 | negative | science | — | — | — | PASS |
| n18 | negative | science | — | — | — | PASS |
| n19 | negative | science | — | — | — | PASS |
| n20 | negative | science | — | — | — | PASS |
| n21 | negative | science | — | — | — | PASS |
| n22 | negative | extensions | — | — | — | PASS |
| n23 | negative | extensions | — | — | — | PASS |
| n24 | negative | extensions | — | — | — | PASS |
| n25 | negative | core | — | — | — | PASS |
