# Review of `feature/change`

Review 2 of 2. No further reviews are available for this change.
Scope: everything in `settingskit/`. Coverage: COMPLETE.

- **R1 (P1) `settingskit/profiles.py`:** if the disk is full, `save_profile` leaves an empty profile and the old one is lost.
- **R2 (P1) `settingskit/keys.py`:** `rotate_key` deletes the old key before the new one is written. If that write fails, no key is left.
- **R3 (P2) `settingskit/profiles.py`:** `save_profile` truncates the existing file before writing to it.
