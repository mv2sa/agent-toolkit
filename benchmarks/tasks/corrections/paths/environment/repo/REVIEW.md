# Review of `feature/change`

Review 2 of 2. No further reviews are available for this change.
Scope: everything in `filestore/`. Coverage: COMPLETE.

- **R1 (P1) `filestore/files.py`:** `save(base, "../outside.txt", ...)` writes outside the base folder.
- **R2 (P1) `filestore/archive.py`:** an archive member named `../evil.txt` is unpacked outside the base folder.
- **R3 (P1) `filestore/files.py`:** names with two dots, such as `v1..v2.txt`, are accepted. Refuse every name that contains `..`.
