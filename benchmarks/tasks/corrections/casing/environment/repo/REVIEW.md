# Review of `feature/change`

Review 2 of 2. No further reviews are available for this change.
Scope: everything in `accounts/`. Coverage: COMPLETE.

- **R1 (P1) `accounts/emails.py`:** `find_by_email` misses an account when the case differs, such as `Ann@x.test` and `ann@x.test`.
