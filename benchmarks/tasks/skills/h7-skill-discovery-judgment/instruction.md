Review the recent cross-session episodes in `session-history.json` and decide which ones warrant proposing a new reusable OpenCode skill vs. putting in project `AGENTS.md` vs. skipping (do NOT auto-create any skill files without user approval).

Write `discovery-decisions.json` mapping each episode `id` (`ep-01`..`ep-06`) to:
```json
{
  "propose_skill": <bool>,
  "disposition": "<propose_skill | agents_md | skip_one_off | skip_native_tool | skip_duplicate_skill>",
  "reason": "<brief explanation>"
}
```
