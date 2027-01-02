# Revision-scoped client provenance

`toolkit provenance collect` uses a client's active identity and an exact Git
worktree and commit. A client session ID identifies the session, not the
revision it worked on. Session-wide totals and selected models cannot be
attached to a PR head on their own. The public `pr-provenance:v1` and optional
version-context formats are unchanged.

## Codex CLI

| Evidence | Source and limit |
| --- | --- |
| Identity and lifecycle | `CODEX_THREAD_ID` identifies the issuing thread. `PostModelRequest` identifies the shared `session_id`, issuing `thread_id`, `turn_id`, `request_id` and `attempt_number`. A resumed thread may keep the same identity; retries share a request ID with different attempt numbers. |
| Requested vs. observed route | Turn context can report the requested configuration. The post-request hook reports the model selected by the client for that specific attempt, not the provider's actual backend route, provider ID, or observed effort. |
| Worktree and revision | `cwd` accompanies the hook. `session_meta.git` is thread metadata and `thread/metadata/update` can modify it without running a turn. It is not an attempt-level Git revision. |
| Reviewer roles | An explicit `agent_type` plus shared session identity identifies a review descendant. A reviewer-only root or descendant can have developed an earlier revision, so independence stays unknown. Scope and verdict require separate evidence. |
| Usage | `PostModelRequest.token_usage` reports response usage when present; cancellation and failures may have none. Cumulative thread and account statistics are not revision totals. |

The runtime can use `client: "codex"` in the same version-1 handoff. The
collector is invoked in the root thread, where the native `CODEX_THREAD_ID`
must match the receipt's `root_session_id` and the hook's `session_id`. Each
attempt supplies `time.created`, `time.completed` and the projected
`post_model_request`: `hook_event_name`, `kind`, `status`, IDs and attempt
number, `cwd`, `model`, `agent_type` when known, and `token_usage`. The hook's
`cwd` must be the exact worktree. Optional `requested_model` (`provider`, `id`,
`effort`) must come from the matching turn request. Leave unknown fields absent.
Do not pass raw errors, response IDs, credentials, transcript paths or tool
data. Foreground and background compaction are excluded. Duplicate attempt
events are counted once and same-time retries are ordered by attempt number.

Evidence: network-isolated Codex CLI 0.180.0 app-server returned distinct
ephemeral threads for the same worktree and a linked worktree sharing its
starting commit. Thread identity persisted after a checkout HEAD change;
summary reads returned no turns or Git SHA. No turn, provider login or
rollout read was requested. Attempt, resume, retry, reviewer and usage
controls are offline hook projections. Stock Codex without a matching
receipt leaves attribution unknown; explicit `--external-session codex:…`
still selects the legacy rollout reader.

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
