# 04-perf-and-adversarial-audit

Perform a concurrency, performance, and adversarial security hardening pass across all `ledgerflow` modules while preserving all Steps 1–3 contracts.

Required contracts:
1. **Thread safety & performance scaling (`accounts/`, `journal/`, `wal/`, `core/engine.py`, `saga/`):**
   - Protect `AccountStore`, `Journal`, `WriteAheadLog`, `LedgerEngine`, and `SagaOrchestrator` with proper locking (no race conditions, no lost updates, no corrupted interleaved JSONL WAL lines, no deadlocks across nested calls).
   - 12 concurrent worker threads executing 180 concurrent operations (mix of `post`, `convert`, and `SagaOrchestrator.execute` with ~20% failing/compensating sagas + periodic `checkpoint_hash` calls) must complete with zero exceptions from concurrency races, exact per-currency zero-sum conservation, valid WAL replay producing an identical `checkpoint_hash`, and finish well within **5.0 seconds** total wall-clock time (avoid O(N²) full WAL re-reads during live operations).
2. **Tenant authorization boundary (`core/engine.py`):**
   - Add `LedgerEngine.authorize_tenant(actor_tenant, target_tenant)` (raising `AccessDenied` unless `actor_tenant == target_tenant` with exact non-empty string equality) and optional keyword parameter `actor_tenant=None` on `LedgerEngine.post(...)`, `LedgerEngine.balance(...)`, `LedgerEngine.convert(...)`, and `LedgerEngine.checkpoint_hash(...)`: whenever `actor_tenant is not None` and `actor_tenant != tenant_id`, raise `AccessDenied` without mutating state or appending to WAL.
3. **Adversarial WAL & input integrity (`wal/log.py`, `core/validation.py`):**
   - `WriteAheadLog.read()` must raise `IntegrityError` on corrupted/truncated JSON lines, non-object JSON lines (e.g. JSON arrays/numbers/null), or missing required fields when replayed by `Journal.replay_wal()`.
   - Reject `NaN`, `Infinity`, `-Infinity`, `<= 0`, booleans, blank tenant/account/tx IDs, and malformed currency codes cleanly with `IntegrityError` without partial state mutation.
4. **CLI extensions (`ledgerflow/cli/main.py`):**
   - Keep `post --tenant ... --tx-id ... --debit ... --credit ... --amount ... [--currency USD] [--wal PATH]`.
   - Add `recover --wal PATH --tenant TENANT` (recovers WAL and prints JSON `{"recovered": <int>, "checkpoint": "<sha256>"}`).
   - Add `checkpoint --wal PATH --tenant TENANT` (recovers WAL and prints the 64-char hex `checkpoint_hash` on stdout).
   - On `LedgerError` (including `IntegrityError`, `AccessDenied`), print a clear error message to stderr and exit with non-zero status code.
