# Running a matched benchmark

Use this runbook for short matched studies before considering a larger Harbor run. The [benchmark gates](../CONTRIBUTING.md#keeping-benchmark-tests-simple-and-valid) define the evidence and approval requirements. Each study should have one private run directory and one operator.

## 1. Set up and freeze the study

1. Create a mode-0700 directory on writable, persistent scratch. Check free space for the actual volume and expected peak use. Keep live run evidence off tmpfs.
2. Write down the hypothesis, A and B, slot order, exact model and effort, maximum attempts, output and time caps, success criteria, and stop rules. State which steps require separate authorization. Use fresh fixtures and separate model-visible inputs from scoring keys.
3. Pin the runner and runtime, prompt bytes, fixtures, scorer, and any browser or other measurement dependencies. Record their digests. Give both arms identical settings and facts except for the intended treatment. Start a fresh context per slot unless the study is explicitly multi-turn.

Example scratch check from the repository root, for an isolated UI pilot:

```sh
RUN_PARENT=${RUN_PARENT:-/var/tmp}
umask 077
RUN_DIR=$(
  uv run --offline --project benchmarks python -c '
import sys
sys.path.insert(0, "benchmarks/scripts")
from benchmark_preflight import check_scratch
check_scratch(sys.argv[1], required_mib=4096)
' "$RUN_PARENT" &&
    mktemp -d "$RUN_PARENT/benchmark.XXXXXXXX"
)
```

## 2. Connect one provider route

Treat the route as `provider/model#variant`. Keep provider and deployment selection, authentication, quota, and metering at the execution boundary. Prompt assembly, receipts, rendering, and scoring should work the same way when the route changes. A provider swap is a new qualification for that route and a new frozen run, never a fallback in a matched pair.

- **Scoped API connection:** The [existing Harbor adapter](adapters/opencode_bench.py) supports `scoped_env` with a selected base URL and scoped credentials. Use the provider's supported endpoint, constrain credential access to the required deployment where supported, and enforce the study's spending limit at the execution boundary. In OpenChamber, use the private secret card. For Azure, use a read-only inventory check to verify the deployment before sending a prompt. Inventory access confirms the route; it does not establish a spending limit. Keep credential values out of arguments, manifests, logs, and Git.
- **Included subscription:** Use the native provider integration with a dedicated, verified profile and the same account as the quota source. Confirm the exact route is included, paid fallback is off, and all applicable windows are observable. A configured model or a zero credit display alone does not prove that a request is included.
- **Both:** Pin the runtime. Start in an empty isolated workspace with no inherited history, unrelated settings, skills, plugins, MCP or tools exposed to the model. Require one exact request per slot, with retries and alternate models rejected at the request boundary. A check after the response cannot prevent an extra submission.

Before adding an adapter, try the existing route configuration. If a new boundary is needed, keep it responsible for one request and one normalized receipt. Verify it with a synthetic request and response before attaching an account.

For bounded text-only pilots, prefer a provider's non-streaming response when it supports the required model and settings. The Azure copy pilot sent one stateless `POST /openai/v1/responses` per slot, using `stream: false`, `store: false`, no tools, and a server-side output token cap. It kept the same prompt-building and browser audit as the subscription pilot. This route measures direct Azure responses; it does not measure the behavior of a native OpenCode session.

The shipped [Harbor runner](scripts/run_bench.py) lists its supported options with `uv run --project benchmarks python benchmarks/scripts/run_bench.py --help`. It retries infrastructure failures by default and can dispatch later slots without waiting for a pair audit. `--max-retries 0` disables its outer retries; it does not add an audit gate. For a study with the dispatch rules below, use a driver that submits only the next authorized pair after the preceding pair passes its audit. The [UI copy study](reports/ui-clarity/copy-pass-study/report.md) used a separate local text adapter and renderer, which are not shipped. Keep provider access, spending approvals, and scheduling in the calling runtime.

## 3. Rehearse the complete path without inference

Exercise the same request construction, worker, receipt parser, validator, leak detector, and scorer planned for the live run. Use known-good responses, expected task failures, malformed inputs, and a planted instruction leak. For a rendered study, use the actual isolated browser and both viewports. Record the commands and results.

Test transport fixtures for the selected provider, including normal optional events or fields, a complete response with usage, missing terminal usage, interrupted responses, request retry vetoes, and a case that must be refused. A passing synthetic response validates the path it exercises; it does not establish the provider's current wire format.

If the adapter needs to diagnose a rejected stream, record the first failure stage from a fixed set of labels, such as `content-type`, `sse-framing`, `event-shape`, `terminal-status`, `usage`, or `sdk-readback`. Keep provider text, headers, identifiers and payloads out of diagnostic output. Preserve integrity checks for response identity, exact model, single answer, completion and reconciled usage.

## 4. Run and reconcile the authorized slots

1. Confirm this exact stage is authorized and scratch still meets the floor. When studies share a quota or budget, reserve capacity through scoring and evidence preservation. Read fresh quota at handoff and immediately before dispatch. Use the study's declared start threshold and hard reserve in every applicable window.
2. Recheck the manifest, quota, route and slot order. Reserve the slot once, record when the request is granted and forwarded, and use the provider's normal response path. Run serially. Do not silently replace a slot after a provider or validation failure.
3. Observe quota again after every attempt, even after an error. Verify matching request and output digests, exact route and context, worker outcome, terminal usage and provider/runner counts. Record tool, model, retry or cost discrepancies. A successful HTTP status or a forward marker alone is not a valid result.
4. Check each pair before starting the next. Classify valid outputs with lost facts or features as **task failures**; classify malformed outputs, leaks, transport failures and unverifiable accounting as **invalid evidence**. Stop on the frozen rule. Retain attempted, invalid, valid, matched and unused counts separately.

For the next provider failure, start from the recorded stage. Fix setup offline when no request was forwarded. When a request was forwarded and could not be reconciled, preserve that attempt as uncertain. A corrected live canary needs a fresh freeze and separate authorization; it does not replace the old slot.

## 5. Close and preserve the run

Lock semantic ratings from anonymous pair packets before unblinding. Verify receipt digests, compare arms, and clear temporary credentials. Record the final decision, stop reason, measured counts, unverified costs, limits and exact commands. Keep raw payloads and private receipts out of Git. Publish only sanitized results and the evaluation method. Separate conclusions about the runner from conclusions about the treatment: a transport stop establishes neither a benchmark win nor a loss.

## 6. Track upkeep and retire evidence suites

Before proposing another run, inspect the derived inventory with `./bin/toolkit benchmark-upkeep --format markdown` (see [`docs/BENCHMARK_UPKEEP.md`](../docs/BENCHMARK_UPKEEP.md)). It reuses committed reports, Field Notes and the qualification manifest from one Git revision; it is not a dashboard or manual ledger and makes no live calls. Recommendations are advisory. A capability rejection alone cannot establish suite retirement and leaves a family at `assess_suite`; `freeze_evidence` requires explicit suite-level evidence (`suite_disposition = "freeze"` on the Field Notes family/study) and preserves reports and runners without scheduled paid reruns unless new evidence reopens them through the normal gates. Bounded exceptions/experimental families follow their recorded reassessment conditions; `needs_decision_link` families need a recorded decision before more spend. Active agent effort and unrecorded savings stay explicit unknowns, never zeros; incomplete Git history is marked explicitly.
