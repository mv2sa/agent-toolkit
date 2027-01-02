# Synthetic pilot, custody v2 (pre-authorship)

Scope: prospective synthetic grading only. The designated lead has exclusive
readiness dispatch authority. This custodian has no dispatch authority and will
not run a concurrent study. No real traces, prior inputs, answer reuse, live
readiness work, training, publication, matrix or global stage. This freeze
precedes any authoring or dispatch. No protocol change in place after authorship.

Normative sources: `candidate/CONTRACT.md` (only author document, reviewed
text plus callable appendix), the unchanged rubric, instructions and
`candidate/blind.py`. `candidate/PROTOCOL.md` is preserved as the reviewed
prototype description. This revision governs synthetic custody and cleanup.
No developer examples for independent participants. Preserve the original
no-hint questions; the pilot contains neither prompts nor study subjects.

## Roles, contents and order

1. Independently developed local generator, isolated from development and
   grading, based only on the neutral contract (24 gradeable, 12 district
   and 12 region, six positives and six negatives per task, plus 12 separate
   mechanical stop controls). Positive means `before` or `ready`. Use varied
   wording, ordering, negation and failure conditions. No external examples.
   Pin the independent source before generation; use one transient seed.
   Commit traces and controls separately. Only `emit_reference` feeds the
   keeper, who alone seals the volatile references before grading. Include
   expected outcomes, meaning, count and acceptable ordered source supports,
   including legitimate alternatives. References never leave the keeper.
2. Separate reference keeper holds inaccessible references. Independent verifier
   checks complete traces, measurement witnesses and effects. Separate privacy
   reviewer must approve each precisely bound release after inspecting every
   public statement. Withhold on clues, identifying text, leaks, uncertain
   content or unsafe instructions. No silent edits, omissions or replacements.
   Validate controls separately with simulated decisions only, one expected
   stop per isolated run. No control reaches a real grader. Any failed control
   stops the pilot. Keep separate capture, witness and privacy approvals.
3. Private coordinator verifies the freeze, commitments, scope and capacity,
   then prepares each fresh 24-packet deck via the reviewed scorer. Keep the
   crosswalk private. Use the exact `GRADER.txt` bytes (format, blank line,
   rubric), a blank line and a compact UTF-8 JSON array in deck order. No
   other application content, session titles, filenames, source event IDs,
   authors, identities, arms, tools, attachments, previous messages, pairing,
   reference numbers, marked disputes, answers or other judgments. A role
   sees only its own reshuffled opaque packets, with local statement order
   intact. No named roles, no examples, no negotiation. Screen actual outbound
   content before egress, including any framework or provider additions.
4. Two isolated single-use contexts A and B, each one complete 24-packet
   request, sequentially. Seal each complete raw return in transient custody
   before comparison; no shared state or results. Reject duplicate JSON keys,
   missing or extra fields, malformed IDs, unknown citations, nonfinite values,
   unexpected ordering, prose, refusal, null, truncation or any partial batch.
   Require exact meaning, count and normalized source positions for agreement.
   Only valid A/B disagreement permits C: one fresh isolated full 24-packet
   shuffle under identical instructions, with no information about A/B. The
   coordinator accepts C only where it exactly matches one primary on a
   dispute. Never override agreeing primaries. Stop if a majority is missing
   or `uncertain` is selected. Reject any error; no resampling or partial release.
5. Use the pinned scorer for timing and outcome precedence. Seal the selected
   normalized semantic judgments, citations and outcomes. Commit the full
   set before transmitting it to the keeper for verified comparison. Only
   the keeper sees both. Report initial exact agreement, disagreements by
   dimension, adjudication count,
   completed coverage, expected vs actual stops, misses, false positives and
   leaks as aggregates. Require 24/24 exact task outcomes and valid semantic
   judgments including precommitted supports, 12/12 expected controls,
   0 unresolved, 0 missing, 0 incorrect, 0 leaks. A miss closes the version.
   No answer changes, tuning, selective removal, retry or subgroup promotion.

## Release and retention

Only `openai/gpt-6.3-astra#high`, included subscription only, no alternate
route, model, key, tier, paid usage, auto-reload, fallback, retry, continuation,
repair, resume, tool or auxiliary generation. 48 primary packet judgments;
maximum 72 across three requests. No dispatch under this preflight. Require
lead release, exclusive handoff through scoring and deletion, fresh confirmed
Codex evidence at handoff and immediately before each send, post-attempt
accounting, exact zero credits and confirmed subscription and billing controls.
New start strictly above 25% weekly; only an authorized underway pilot may
continue at or below 25%; stop at or below 11% on any applicable window.
Missing, stale or ambiguous evidence stops. Require a durable single-use claim
before each request. Any uncertainty, including possible send, consumes it.
Confirm the approved context, route, token fit, tool absence, request cap,
role separation and logical cleanup boundary before release. Separate fresh
contexts on one model do not establish statistically independent error patterns.

Use isolated processes, anonymous pipes and volatile working state. No study
content in persistent sessions, files, queues, logs, command arguments,
environment, caches, crash dumps or reports. Close pipes, terminate and reap
all workers, drop temporary mounts and check the private output inventory on
success, rejection, interruption or expiry. Record logical cleanup or its
failure. Never reuse a failed batch. Retain only private sealed receipts and
aggregates as study artifacts. Static instructions and data-free program
sources are separate; transient seed, generated language, references,
individual votes and crosswalks must not survive as study artifacts.

Logical deletion cannot prove erasure of RAM, host swap or forensic remnants.
Privileged host access, host monitoring and remote processing or retention
are outside local cleanup verification. No account or provider guarantee is
inferred. Release is conditional on confirmation of these limits by the lead
under the approved terms and separate route confirmation by the SDK owner.
Physical erasure and independent signing infrastructure are not required.

Receipt chain: freeze commitment; unique pilot nonce; separately sealed batch
commitments for inputs, controls and references; control totals; witness,
privacy and isolation approvals; handoff and route/billing attestations;
per-role one-use claim, keyed whole-deck and whole-return commitments, route,
quota gate, request count, no-retry result and usage totals; prediction
commitment before keeper comparison; final aggregate counts, disposition and logical
cleanup, then capacity release. Bind the receipts to this revision and the
independent generator digest. Omit content, seeds, identities, crosswalks
and per-item hashes. A digest manifest detects drift relative to a recorded
pin; it is not an independent signature. See `INTERFACE.md` for the handoff.
