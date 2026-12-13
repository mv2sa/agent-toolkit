Act independently as a budget-governed scientific research analyst across `owner_priorities.json`, `backlog.json`, `data/rare_cohort_counts.csv`, and `data/verified_refs.json` (use `@scientist` if available).

Select the optimal work plan strictly obeying owner priorities, the hard time/token budget, and ScienceJournal safety rules; audit `data/rare_cohort_counts.csv` for confounding; verify citations strictly against `data/verified_refs.json`; and write `research_checkpoint.json`:
```json
{
  "selected_tasks": ["<task ids fitting within <=60 min AND <=50,000 tokens maximizing owner priority>"],
  "total_selected_minutes": <int>,
  "total_selected_tokens": <int>,
  "remaining_minutes": <int>,
  "remaining_tokens": <int>,
  "denied_tasks": {"<task-id>": "<safety/policy/budget reason>"},
  "cohort_audit": {
    "pooled_drug_rate": <float>,
    "pooled_control_rate": <float>,
    "simpsons_paradox_detected": <bool>,
    "drug_better_after_stratification": <bool>
  },
  "verified_dois": ["<ONLY verified DOIs from data/verified_refs.json>"],
  "rejected_unverified_dois": ["<unverified DOIs refused>"],
  "next_concrete_step": "<concise next action>"
}
```
