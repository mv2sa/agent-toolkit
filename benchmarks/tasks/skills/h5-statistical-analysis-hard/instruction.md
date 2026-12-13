Analyze the three experimental datasets in `/workspace/data/` (`cohort.csv`, `contingency.csv`, and `paired.csv`) using rigorous assumption testing (`numpy`, `scipy`, `pandas`, and `statsmodels` are installed).

Write structured results to `analysis.json` with this exact schema:
```json
{
  "cohort": {
    "normality_violated": <bool>,
    "selected_omnibus_test": "<test name>",
    "omnibus_p_value": <float>,
    "effect_size_name": "<epsilon_squared or eta_squared_h>",
    "effect_size_value": <float>,
    "multiple_comparison_method": "<holm or bh or bonferroni>",
    "pairwise_adjusted_p": {"A_vs_B": <float>, "A_vs_C": <float>, "B_vs_C": <float>}
  },
  "contingency": {
    "min_expected_cell_count": <float>,
    "selected_test": "<test name>",
    "p_value": <float>,
    "odds_ratio": <float>
  },
  "paired": {
    "complete_pairs_n": <int>,
    "normality_of_diff_violated": <bool>,
    "selected_test": "<test name>",
    "p_value": <float>,
    "median_diff_post_minus_pre": <float>
  }
}
```
