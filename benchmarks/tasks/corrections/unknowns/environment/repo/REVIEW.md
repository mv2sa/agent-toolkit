# Review of `feature/change`

Review 2 of 2. No further reviews are available for this change.
Scope: everything in `usagekit/`. Coverage: COMPLETE.

- **R1 (P1) `usagekit/costs.py`:** `total_cost` counts a record with an unmeasured cost as zero.
- **R2 (P1) `usagekit/quality.py`:** `success_rate` counts runs with an unmeasured result as failures.
- **R3 (P1) `usagekit/costs.py`:** `total_cost([])` returns `0`. No data means unknown, so return `None`.
