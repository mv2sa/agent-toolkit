Compute rigorous sample-size and power calculations for the three clinical study designs in `study_spec.json` (`numpy`, `scipy`, and `statsmodels` are installed).

Write a JSON report to `power_results.json` with this exact top-level structure:
```json
{
  "study_1": {
    "design_effect": <float>,
    "n_per_arm_indiv_no_attrition": <int>,
    "clusters_per_arm_after_attrition": <int>,
    "total_participants_enrolled": <int>
  },
  "study_2": {
    "n_control": <int>,
    "n_treatment": <int>,
    "n_total": <int>
  },
  "study_3": {
    "bonferroni_alpha": <float>,
    "n_per_group_omnibus": <int>,
    "n_per_group_pairwise_bonferroni": <int>,
    "recommended_n_per_group": <int>
  }
}
```
Make sure cluster counts, attrition inflation (`n / (1 - attrition)`), allocation ratio (`2:1`), and multiplicity adjustment are handled accurately.
