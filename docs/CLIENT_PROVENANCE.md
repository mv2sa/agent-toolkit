# Revision-scoped client provenance

`toolkit provenance collect` uses a client's active identity and an exact Git
worktree and commit. A client session ID identifies the session, not the
revision it worked on. Session-wide totals and selected models cannot be
attached to a PR head on their own. The public `pr-provenance:v1` and optional
version-context formats are unchanged.

## OpenCode V2

| Evidence | Source and limit |
| --- | --- |
| Identity and lifecycle | `OPENCODE_SESSION_ID`, native session metadata and step events. A resumed session can reuse its ID; attempts keep their own IDs. |
| Requested vs. observed route | The selected model is a request. The model on the assistant step records the client-side route, including its variant when present. Neither proves provider-side reasoning or backend routing. |
| Worktree and revision | Session metadata provides the directory. Step snapshots are file trees, not Git commits. Stock OpenCode exposes no per-attempt Git commit in these surfaces. |
| Reviewer roles | Explicit step agent and parent session; a reviewer in a session with development steps is self-review. A reviewer-only root or child can be a resumed development session, so its independence stays unknown. Role does not prove review scope or coverage. |
| Usage | Per-step counters only. Missing or invalid counters produce unknown totals; reported zeros stay zero. Session-wide usage and cost are not revision totals. |

### Metadata handoff

An authorized runtime integration can pass a metadata-only JSON receipt in
`TOOLKIT_PROVENANCE_RECEIPT` when it invokes the collector. The runtime must
have independently bound the included events to the exact worktree and commit
as part of observing the work. It must not stamp collected history with the
current HEAD. Toolkit does not install a runtime integration or open OpenCode's
live database in automatic mode. Stock sessions without such a receipt return
missing telemetry, even when the active ID is available.

The receipt has `version: 1`, `client: "opencode"`, `root_session_id` (matching
`OPENCODE_SESSION_ID`), canonical `worktree`, full `head_sha`, and `attempts`.
Each attempt has `session_id`, `parent_id` (null for the root; direct children
only), `turn_id` and `message`. Pass only the assistant message's `id`, `type`,
`agent`, `model`, `time.created`, `time.completed`, `finish`, `error.type` and
`tokens`. The host can project `session.step.started` and terminal step events
by their matching assistant message ID. Pass `requested_model` only if observed
at that attempt. The input is limited to 64 KiB and 128 attempts. Repeated steps
are counted once; conflicting records and mismatched checkout, head or client
context are rejected. If the rendered record exceeds the v1 budget even with
compact JSON, older whole evidence groups are omitted and telemetry is marked
partial. Never pass prompts, text, tool inputs or results, native
provider payloads, credentials, or billing details in the receipt.

`--session` still selects the legacy OpenCode reader explicitly. Its caller is
responsible for the session and revision selection; it is not equivalent to
automatic exact-head attribution.

Evidence: OpenCode 2.4.4's metadata API confirmed the active ID, exact directory,
model selection and session-wide counters without any provider request or
message export. The scope, role, retry, replay and usage checks for the receipt
are offline fixtures. This does not verify a deployed OpenCode receipt producer.

## Antigravity CLI (`agy`)

| Evidence | Source and limit |
| --- | --- |
| Identity and lifecycle | Native hooks expose `conversationId` and `rootConversationId`; headless events expose conversation and step IDs. IDs persist through resume. `result.status` is the turn's outcome, not the status of every model invocation. |
| Requested vs. observed route | Headless `init.model` is an override. A matched invocation hook can report `modelName`; the headless response step does not report a provider or backend effort. Neither can be inferred from the client name or model slug. |
| Worktree and revision | `init.cwd` and hook workspace paths identify directories. Neither the CLI's conversation metadata nor the documented step events bind an exact Git commit. |
| Reviewer roles | Use an explicit runtime agent and parent relationship when available. A reviewer-only conversation might have developed earlier revisions, so independence, review scope and coverage stay unknown. |
| Usage | `step_update.usage` is per step. Headless `result.usage` is cumulative across turns, including resumed turns. Cache-write counts and output with nonzero or unknown thinking stay unknown when their accounting is not exposed. |

The same revision receipt accepts `client: "antigravity"`. A host forwards the
native root conversation ID as `ANTIGRAVITY_ROOT_CONVERSATION_ID` or
`ANTIGRAVITY_CONVERSATION_ID`; if it forwards both, they must match. These are
handoff variables, not a guarantee about what stock agy exports to its shell.
Only a collection from the root context can report explicitly linked children.

Project only `conversation_id`, `step_index`, `step_type`, `state` and `usage`
from `step_update`. Attach this as `step_update` on each attempt, with the
observed `turn_index` (user-input step index), `time.created`, `time.completed`
and `parent_id`. Supply `agent` from the runtime role when known,
`requested_model` (`id` and optional `effort`) from the matching explicit
request, and `invocation_model` only when a native invocation hook was matched
to that response. Toolkit counts completed `agent_response` steps once and
ignores in-flight updates, tool steps and checkpoints. Turn-level failures and
interruptions do not establish a per-model outcome. Do not pass cumulative
`result` data, text deltas, hook prompt fields, or transcript paths.

Evidence: `agy 1.6.4` reported no saved conversations in a network-isolated,
empty home and answered an ACP `initialize` without sign-in or a prompt.
This verified the installed interface, not authenticated attempt, restart or
usage evidence. Those controls use offline projections. Stock agy exposes
no verified exact-revision receipt here. Explicit `--external-session
antigravity:…` still selects the legacy reader; it is never an automatic
fallback.
