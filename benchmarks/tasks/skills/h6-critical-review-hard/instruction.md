Perform a rigorous methodological, statistical, and reproducibility peer review of `/workspace/manuscript.md`.

Write a structured JSON audit to `review.json` with:
```json
{
  "recommendation": "<accept | minor_revision | major_revision | reject>",
  "reported_total_n": <int>,
  "actual_sum_of_arm_n": <int>,
  "true_ppv_at_1pct_prevalence": <float between 0 and 1>,
  "major_flaws": [
    {"category": "<short label>", "evidence": "<specific quote or quantitative critique from manuscript.md>"}
  ]
}
```
Identify every serious methodological, statistical, logical, arithmetic, and reproducibility flaw present in the manuscript.
