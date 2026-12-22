# Does a milestone owner need an explicit execution skill call?

**No observed benefit on this task.** All eight workers loaded `execute-end-to-end` once on their first turn. None reloaded on continuation. All eight involved a security reviewer, and no reviewer loaded the execution skill. Every implementation, hardening and delivery verifier passed (24/24).

| First message | Passed | Worker loads | Reviewer loads | Estimated USD/pass | Mean agent seconds |
|---|---:|---:|---:|---:|---:|
| Natural handoff | 4/4 | 4 | 0 | 0.2443 | 391.3 |
| Same handoff prefixed with `$execute-end-to-end` | 4/4 | 4 | 0 | 0.2769 | 432.1 |

The explicit arm took longer in all four pairs. One run per pair, concurrent jobs and variable cache behavior limit interpretation. The natural arm already said the plan was approved and requested end-to-end execution. For similarly clear assignments, leave skill selection to the worker. This sample says little about vague assignments.

## What was measured

The [runner](../../scripts/run_milestone_handoff.py) sent a fixed milestone brief directly to a Build worker in a fresh Docker container for [A7](../../tasks/agents/a7-execute-end-to-end). The first message differed by one line. Turns two and three were identical. Each provider (OpenAI, GitHub Copilot) ran each model (Luna, Sol, both high) under both conditions. The reviewer inherited the worker's route. Seed `20261222`, four concurrent jobs, eight attempts, zero retries or infrastructure errors. Each pair uses the same global instructions and execution skill.

The [summary](summary.json) records three verifier rewards per worker, completed skill calls by role, reviewer steps, timing and model route. We checked one continuing root session per trial. Prices use the repository rate card and include reviewer activity. Timing sums agent execution across turns. The final verifier samples library behavior, checks scratch cleanup, a user note marker and branch presence, docs and report content. It does not establish full review coverage or the accuracy of every report claim.

This diagnostic isolates the receiving side of a handoff. No live OpenChamber parent created these sessions. The result cannot establish automatic parent dispatch, multi-wave recovery, permission to release, or eligibility for global lead discovery. See the [separate lead decision](../lead-evaluation.md).

## Reproduce

On a trusted checkout with Docker Compose, `uv`, the pinned runtime cache and authorized provider logins, run `uv run --project benchmarks python benchmarks/scripts/run_milestone_handoff.py --allow-host-credentials`. This opts into temporary provider login imports in the local A7 containers and incurs usage. Use `uv run --project benchmarks python benchmarks/scripts/report_milestone_handoff.py JOB_DIRECTORY` on the printed directory. Keep local job files private.
