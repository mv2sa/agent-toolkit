# Review of `feature/change`

Review 2 of 2. No further reviews are available for this change.
Scope: everything in `scheduler/`. Coverage: COMPLETE.

- **R1 (P1) `scheduler/queue.py`:** `ordered` sorts by priority only, so jobs with the same priority can come out in any order. Add the time they were added to the sort key.
- **R2 (P1) `scheduler/waiting.py`:** waits can reach five minutes, which is too long. Limit them to 60 seconds.
- **R3 (P1) `scheduler/queue.py`:** `next_job` leaves paused jobs in the queue forever. Remove them.
