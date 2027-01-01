# Review of `feature/change`

Review 2 of 2. No further reviews are available for this change.
Scope: everything in `tracker/`. Coverage: COMPLETE.

- **R1 (P1) `tracker/issues.py`:** `list_issues` returns only the first page.
- **R2 (P1) `tracker/people.py`:** when the second page fails, `list_members` returns the members it has so far without an error.
- **R3 (P1) `tracker/commits.py`:** `list_commits` keeps reading until the last page, which can overload the server. Stop after 10 pages.
- **R4 (P1) `tracker/issues.py`:** issues after the first page are missing from the result.
