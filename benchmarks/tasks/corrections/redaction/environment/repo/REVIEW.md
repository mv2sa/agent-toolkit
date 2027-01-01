# Review of `feature/change`

Review 2 of 2. No further reviews are available for this change.
Scope: everything in `auditkit/`. Coverage: COMPLETE.

- **R1 (P1) `auditkit/requests.py`:** `describe_request` prints the value of an `Authorization` header.
- **R2 (P1) `auditkit/records.py`:** `to_json` hides `token` at the top level but prints it inside nested objects.
- **R3 (P1) `auditkit/records.py`:** `token_count` is printed. Hide every field whose name contains `token`.
