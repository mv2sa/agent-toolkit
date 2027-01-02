# Blinded grader

The grader used by the delivery readiness study in
[#46](https://github.com/mv2sa/agent-toolkit/issues/46).
Two graders judge each batch without knowing which version produced it. A third
is asked only when they disagree.

It was qualified on `gpt-6.2-sol#high` with fictional cases whose answers were
known: 24 of 24 judgments were correct and all 12 stop checks worked. That result
covers this exact prompt, packet code and model. A new task kind, prompt or
grader model needs a new qualification.

| Path | Role |
| --- | --- |
| `coordinator/GRADER.txt` | The exact prompt, with the rubric |
| `coordinator/candidate/blind.py` | Builds blinded packets and checks each reply |
| `coordinator/custody.py`, `roles.py`, `rehearse.py` | Keep the answers, graders and packets apart in separate sandboxes |
| `azure_preflight.py`, `azure_exchange.py`, `azure_custody.py` | Prepare, send and validate each request |
| `generator.py`, `privacy.py`, `run_qualification.py` | Create the fictional cases and score a grader against them, offline |

The files are the frozen package the study used. Only `run_qualification.py` and
its test differ: the command that started a paid qualification is gone. What is
left runs the same checks against a supplied, offline exchange. To qualify another
grader, write a reviewed launcher with its own approval and spending limit. Other
files are pinned by hash, so an edit to them stops the checks.

## Check it offline

The tests need Linux, `bwrap` and Python in isolated mode. They make no network
calls.

```bash
cd benchmarks/readiness/grader
for test in test_azure_custody test_azure_exchange test_qualification; do python3 -ISB $test.py; done
cd coordinator && python3 -ISB test_offline.py
```
