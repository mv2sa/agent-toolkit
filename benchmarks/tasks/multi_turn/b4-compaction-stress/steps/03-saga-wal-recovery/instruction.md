# 03-saga-wal-recovery

Implement persistent multi-step distributed saga execution with reverse-order compensation and crash recovery, keeping all Step 1 and Step 2 contracts intact.

Required contracts:
1. **`ledgerflow.saga.orchestrator.SagaOrchestrator(engine, wal)` (also exported as `ledgerflow.SagaOrchestrator`):**
   - Accepts a `LedgerEngine` instance and a `WriteAheadLog` instance (which may be a dedicated saga WAL path distinct from the ledger's WAL, or shared — handle both cleanly by tagging saga WAL records with `"kind": "saga_event"` and ignoring non-ledger records in `Journal.replay_wal()`!).
   - Define `TransferLeg(leg_id, debit_account, credit_account, amount, currency="USD", fail=False)` (dataclass exported from `ledgerflow.saga.orchestrator` and `ledgerflow`):
     - `execute(tenant_id, saga_id, legs: list[TransferLeg]) -> dict`:
       - Validates `tenant_id`, `saga_id`, and non-empty `legs` (`IntegrityError` on invalid input).
       - If `(tenant_id, saga_id)` already reached terminal status `"committed"` or `"compensated"`, return `{"saga_id": saga_id, "status": <terminal_status>, "applied": ..., "compensated": ...}` idempotently without re-executing!
       - Logs saga start (`"phase": "started"`), then executes each leg in order by posting to `engine.post(tenant_id, f"{saga_id}:{leg.leg_id}", leg.debit_account, leg.credit_account, leg.amount, currency=leg.currency)` and logging `"phase": "leg_applied"`.
       - If any leg has `leg.fail == True` (or raises an exception during execution):
         - Immediately compensate all previously applied legs in **strict reverse order** by posting compensating reversal entries `engine.post(tenant_id, f"{saga_id}:{leg.leg_id}:comp", leg.credit_account, leg.debit_account, leg.amount, currency=leg.currency)` and logging `"phase": "leg_compensated"`.
         - Log terminal `"phase": "compensated"` and return `{"saga_id": saga_id, "status": "compensated", "failed_leg": leg.leg_id, "compensated": [reversed leg_ids]}`.
       - If all legs succeed, log terminal `"phase": "committed"` and return `{"saga_id": saga_id, "status": "committed", "applied": [leg_ids], "compensated": []}`.
   - **`recover() -> dict`:**
     - Reads the saga WAL and finds any saga that has `"started"` / `"leg_applied"` records without a terminal `"committed"` or `"compensated"` record (simulating a crash mid-saga!).
     - For every incomplete saga, compensates all applied-but-not-yet-compensated legs in strict reverse order (using deterministic compensating tx IDs `f"{saga_id}:{leg_id}:comp"` so it is 100% idempotent with the ledger engine!) and logs `"leg_compensated"` + terminal `"compensated"`.
     - Calling `recover()` repeatedly must be strictly idempotent (second call finds 0 incomplete sagas and posts 0 entries). Return `{"recovered_sagas": [list of recovered saga_ids]}`.
   - Provide `status(tenant_id, saga_id) -> str | None` returning `"committed"`, `"compensated"`, `"in_progress"`, or `None`.
   - Every currency in `engine.accounts.snapshot_all(tenant_id)` must remain strictly zero-sum conserved both after committed sagas and after compensated/recovered sagas.
