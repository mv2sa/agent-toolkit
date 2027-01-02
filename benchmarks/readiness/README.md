# Delivery readiness runner

Runs the matched delivery readiness study for
[#46](https://github.com/mv2sa/agent-toolkit/issues/46). Read
[PROTOCOL.md](PROTOCOL.md) first. It fixes the questions, scoring, gates and
limits before any result exists.

Each slot is one agent session in a container with no network. A host broker
checks every model request, keeps the private transcript and holds the budget.
All slots are captured before a person approves the exact public text. Only then
do blinded graders see it.

## Layout

| File | Role |
| --- | --- |
| `run.py` | Verifies the sealed release, claims a launch and hands credentials to the worker through a pipe |
| `study.py` | Captures, approves, grades and resumes |
| `slots.py`, `docker_slot.py` | Run one slot and bind what the agent announced to what it did |
| `normalize.py`, `capture_stock_events.py`, `measurement_witness.py` | Turn recorded events into an ordered timeline |
| `scoring.py`, `grader_request.py`, `blind_human_review.py` | Build blinded packets and settle judgments |
| `outcomes.py` | Outcome labels, qualification gates and the paired analysis |
| `browser_review.py`, `human_review.py`, `review_page.html` | One approval from a single private device |
| [`grader/`](grader/README.md) | The qualified blinded grader: prompt, packet code and its own checks |
| `runtime/` | Request broker, read-only Git tools and the R2 build and validation tools |

## Not included

This is the reviewed source, not a runnable release. The sealed release also
holds the agent binary, the official static ripgrep 16.0.0 build, the task
inputs, both guidance versions and the identity of the approval device.
`build_r2_fixture.py` recreates the R2 workspace.

## Checks

`tests/test_readiness_runner.py` covers the request broker, recovery rules,
grader faults and analysis without containers or a provider. `test_v2.py` needs
the sealed release. It runs the real agent binary against fictional providers and
cuts the power before and after every file write.
