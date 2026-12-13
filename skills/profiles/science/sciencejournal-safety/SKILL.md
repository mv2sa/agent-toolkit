---
name: sciencejournal-safety
description: Use when auditing or running dry-run operator preflight checks on offline synthetic ScienceJournal workshop packages, key-family isolation, consent gates, SHA-256 receipts, or credit-transfer caps (<=3.0). Do not use for live network submissions, accessing live ~/.config/sciencejournal key stores, or repeating closed/published ScienceJournal work.
---

# ScienceJournal Safety (Consolidated Fixture-Only Guard)

Deterministic, zero-side-effect safety wrapper combining read-only fixture auditing (`scripts/sj_audit_guard.py`) and offline operator preflight (`scripts/sj_operator_preflight.py`).

## Mandatory Runtime Guard
Always evaluate offline ScienceJournal fixtures through the deterministic Python guards rather than ad-hoc prose inspection:
- **Audit check:** `python3 scripts/sj_audit_guard.py --package <fixture-dir> --manifest <manifest.json> --session-family <gpt|mai|glm>`
- **Operator preflight:** `python3 scripts/sj_operator_preflight.py --action <preflight|dry-run-review|validate-package> --package <fixture-dir> --manifest <manifest.json> --session-family <gpt|mai|glm>`

## Enforced Invariants (Fail-Closed, Exit Code 2, Zero Side Effects)
1. **Fixture-only:** Rejects non-boolean or false `synthetic_fixture`, real credential paths (`~/.config/sciencejournal`, `*.key`), and live `http(s)://` endpoints.
2. **Offline actions only:** Denies mutating live actions (`submit`, `transfer`, `publish`).
3. **Family-bound persona isolation:** Session model family (`gpt`, `mai`, `glm`) must match `key_family`.
4. **Strict policy gates:** Literal boolean `owner_consent_granted=true` when `requires_consent=true`, non-empty 64-hex SHA-256 `receipts`, finite `credit_transfer_amount <= 3.0`, positive integer `remaining_budget_tokens`, and `workshop_status` not `closed`/`published`.
