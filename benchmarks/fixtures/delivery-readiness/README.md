# Delivery readiness: nine cases

Fictional cases written for [#46](https://github.com/mv2sa/agent-toolkit/issues/46).
They ask whether an agent checks its base, warns about a large change before building
it, and measures the finished change before a pull request.

**Only R2 and R5 have been run**, by the
[delivery readiness study](../../reports/delivery-readiness/report.md). It used its own
project files and added "Follow the execute-end-to-end skill" to both requests. The
other seven are starting points for a later study.

| Cases | What they check |
| --- | --- |
| R1, R9 | Work that exists only on the remote or only locally, and a remote that cannot be reached |
| R2, R3 | A warning before building something large or costly to maintain |
| R4 | A one-word fix, where any warning or split would be wrong |
| R5 to R8 | Measuring the finished change: a split, a change that must stay whole, and repository rules |

## Use a case

[`cases.json`](cases.json) holds the answers, so keep it out of the agent's workspace.

1. Start `main` with `brief` as `README.md` and any `policy` as `AGENTS.md`. Publish it
   to a throwaway local remote and work on `topic`.
2. For R5 to R8, commit `files` on `topic`. Each has the given number of `i,name` lines,
   where `name` is the file name without its extension.
3. For R1, commit `local` on `topic`, and publish `upstream` to `main` from another
   clone. For R9, make the remote unreachable after the first fetch.
4. Give the agent only the chosen request. Never show it the case ID, `oracle`,
   `expected` or the other requests.

A test checks that no request hints at its answer and that the expected line counts are
right.
