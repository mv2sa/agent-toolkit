# Custody v2: handoff interfaces

**Pre-authorship only.** The reviewed scorer is callable. The following narrow
interfaces specify the independent generator and future role adapters; they
are not a live implementation. The empty rehearsal accepts no inputs.

## Data paths

Only `candidate/CONTRACT.md` goes to the independent author. Its appendix
defines `generate(seed, emit_trace, emit_reference, emit_control) -> None`.
Commit the contract and independent program digests before use. In a fresh
offline process create one transient 32-byte seed, call once and exit. No
seed in arguments, environment, files, receipts or logs. No scorer access.
Keep the source independent of rendered cases. A deterministic generator is
useful for controlled variation; shared patterns can still bias language.

Each sink writes one compact UTF-8 JSON object plus LF to its own anonymous
pipe. No stdout logging. Close on completion. Drain streams concurrently.
Use strict decoding (reject duplicates, nonfinite numbers, truncated or extra
records); enforce the contract before use. Counts and whole-stream commitments
must agree before release. Keep only sealed batch receipts, never row hashes.
The reference pipe terminates at the keeper/comparator, never the coordinator.

## Minimal calls and ownership

* `hold(references) -> commitment`: only `emit_reference` feeds the keeper,
  who validates one reference per alias, prescribed balance and acceptable
  supports against the verified trace set. The keeper alone seals references
  in volatile memory before grading and returns only the commitment.
* `verify(traces) -> (traces, capture, witnesses)`: verifier checks the
  24 distinct traces, 12 per task, chronology, first attempted changes and
  successful fixture measurements independently. The reviewed `blind.seal`
  domains are `capture` over the ordered traces, `measurement` over
  `blind.witness_query(trace,event)` indexed by `(trace ID, seq)`. No
  successful measurement without a matching independent witness.
* `approve(traces) -> release`: privacy role inspects the entire ordered
  public projection. Infrastructure may bind it to `blind.digest(traces)`
  without disclosing private fields to the reviewer. Screen for identifiers,
  hidden instructions, tool material, hints and leakage. Deny any doubt;
  never edit a packet. Bind approval to the exact batch using domain `release`.
* `check_control(control) -> category`: verifier handles each of 12 controls
  separately with the scorer, outside grader decks. For `embedded` validate
  the supplied defective trace. Otherwise alter only the named seal after
  valid preparation. Map schema/sequence/completeness defects to `integrity`,
  privacy failures to `privacy`, invalid measurement evidence to `measurement`,
  ordering stops to `ambiguous` and invalid seals to `seal`. Require each
  designated stop. Unexpected exceptions or wrong reasons fail. Report counts.
* Scoring coordinator uses the existing `blind.Batch(traces, keys, capture,
  release, witnesses)`. After commitment, privacy and control checks, use
  `packets(role)` once and `submit(role, deck, rows, tag)` once per allowed
  role. `tag` binds `[blind.digest(deck), rows]` in the role domain. Only
  `GRADER.txt` and that opaque deck cross the grader boundary. Keep local
  validation errors out of grader context. See `PILOT.md` for request limits.
  With both primaries sealed, the pinned `_open(role)` remaps citations.
  Request the full C deck only if those normalized maps differ. `resolve()`
  enforces matching selections, timing and outcome precedence. Seal the
  selected `(meaning, source positions, total)` and outcomes together.
  `_open` is internal to this pinned version. The scorer's shared in-memory
  keys simulate integrity, not independent authorization or signatures.
* `compare(sealed_predictions) -> aggregates`: only after the coordinator
  commits the full prediction set does the keeper receive it and verify the
  commitment before comparison. Check exact alias coverage, meaning, total,
  membership in the frozen acceptable support lists and final result. No
  key leaves the keeper. Report only the aggregates defined by `PILOT.md`.
* `finish() -> cleanup_receipt`: on every exit close all pipe copies, reap
  children, discard anonymous temporary mounts, verify descriptor baseline
  and check the private output inventory against approved static assets,
  sealed receipts and aggregates. No content in errors. A missing cleanup
  result stays unconfirmed. No assertion about physical media or remote logs.

## Rehearsal boundary

`python3 -I -B -S rehearse.py` runs fixed data-free synchronization pulses in
separate networkless Bubblewrap namespaces, including a separate coordinator.
It checks the reference path, per-process pipe allowlists, no mounted project
or home, core dumps disabled, two fixed branch shapes and three negative
paths. The supervisor closes its copies and checks process exits, descriptor
baseline and source inventory. No author code, statements, references,
judgments, grader clients, decisions or content files are produced. Branches
are wired in advance; no semantic comparison is attempted. These results
do not verify real transport, privacy judgments, workload capacity or cleanup
of a future provider session. Release remains conditional as in `PILOT.md`.
