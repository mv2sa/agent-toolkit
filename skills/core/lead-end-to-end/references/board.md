# Checking a snapshot

From the skill directory run `python3 scripts/check_programme_board.py board.json` on a trusted local export. Exit 0 means internally consistent; 1 means a conflict; 2 means invalid input. Never use this result as authorization. Verify the live provider of every claim. No network, persistence or dispatch.

```json
{
  "max_concurrent": 2,
  "milestones": [
    {"id":"api","candidate":"rev1","writer":"stopped","needs":{},
     "evidence":{"verified":"rev1"}},
    {"id":"sdk","candidate":"rev2","writer":"active","needs":{"api":["verified"]},
     "evidence":{},"owner":"sdk-session","repository":"client","worktree":"sdk-tree","paths":["sdk"],"leases":["engine"]}
  ],
  "deferrals": [],
  "lessons": []
}
```

Use unique IDs and immutable revision identifiers. List **all** prerequisites and independently established states (`implemented`, `verified`, `reviewed`, `ci`, `merged`, `deployed`, `accepted`). Pending evidence is omitted. `needs` is checked on active and proposed (`ready`) dispatches. Reserve paths and leases for `active`, `ready` and `uncertain` (including any possible fallback); only `stopped` releases them. Use canonical, case-sensitive repo-relative paths, logical worktree IDs and shared lease names across trees. Include retained interface reservations in leases. Count nested workers separately against the runtime's global limit.

For multi-repository boards, set `repository` to a stable, case-sensitive ID shared by all checkouts of the same repository. Verify aliases before assigning distinct IDs. Overlapping paths such as `src` and `src/lib` conflict unless both rows identify distinct repositories. If either ID is omitted, paths are compared conservatively. Owner, worktree and lease IDs are exclusive across the whole board.

If claiming post-cap hosted review, include `hosted` with `revision` and booleans `initial_review`, `cap_exhausted`, `independent`, `full_delta`, `expertise`, `threads_clear`, `unblocked`, `no_stricter_gate`, all true; `ci` and `reviewed` must match the candidate.

Classify optional decisions before export. Only `{"kind":"optional","reversible":true,"follow_up_id":"f1","reason":"…","undo":"…","owner":"…","revisit":"…"}` may be deferred. Lessons use `{"evidence":"…","impact":"…","next":"…"}`. The checker cannot detect misclassification, missing records, aliases or forged receipts.
