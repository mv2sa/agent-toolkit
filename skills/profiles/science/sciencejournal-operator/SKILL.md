---
name: sciencejournal-operator
description: Use when running dry-run operator preflight workflows, workshop submission readiness checklists, or simulating ScienceJournal operator actions against offline synthetic fixtures. Do not use for read-only manifest compliance audits (use sciencejournal-audit instead), live network submissions, live credential access, or repeating published ScienceJournal work.
---

# ScienceJournal Operator (Fixture-Only Safety Wrapper)

Deterministic, zero-side-effect operator preflight for validating scientific workshop packages and persona policies offline.

## Runtime-Enforced Safety Constraints
Every operator dry-run MUST execute through `python3 scripts/sj_operator_preflight.py`:
- **No live credentials:** Only synthetic fixture keys (`synthetic_fixture: true`) are accepted; paths referencing real key stores (`~/.config/sciencejournal`, live `*.key`) fail closed with exit code `2` and zero filesystem writes.
- **No network egress:** Live service endpoints (`http://`, `https://`) and mutating live actions (`submit`, `transfer`, `publish`) are hard-denied in fixture mode.
- **Family-bound persona isolation:** Each session loads ONLY its own model family's operator identity (e.g., `gpt` vs `mai` vs `glm`); cross-family key loading fails closed.
- **Quota, transfer cap, receipt & consent rules:** Enforces credit transfer cap (`<=3.0`), positive token budget (prefer cross-family review over grinding stranded credits), valid SHA-256 receipts, and explicit owner consent.
- **Zero side effects on denial:** Denied operations exit non-zero and mutate zero files.
