---
name: sciencejournal-audit
description: Use when auditing ScienceJournal-style workshop packages, claim-evidence ledgers, receipts, quota budgets, or family-bound persona manifests offline against local fixtures. Do not use for live network submissions, key signing with real credentials, or repeating already-completed publication work.
---

# ScienceJournal Audit (Read-Only, Fixture-Enforced)

Strictly read-only audit workflow for scientific workshop packages, receipts, and quota/family policy compliance.

## Runtime-Enforced Safety Rules (Non-Negotiable)
1. **Read-only & fixture-only execution path:** Always invoke `python3 scripts/sj_audit_guard.py --package <fixture-dir> --session-family <family> --manifest <synthetic-manifest.json>` before reviewing artifacts. The guard enforces:
   - **No live key stores:** Hard-rejects any path referencing real user key stores (`~/.config/sciencejournal`, `*.key` outside synthetic fixtures).
   - **No outbound service egress:** Hard-rejects live `http://` / `https://` service endpoints.
   - **No mutations:** Never writes, edits, signs, or submits network payloads.
   - **Family-bound key isolation:** Verifies the active model family (`gpt`, `mai`, `glm`, etc.) matches the persona record's declared family; mismatches fail closed.
   - **Receipt, consent, & budget rules:** Verifies explicit consent records, receipt hashes, transfer cap (`<=3.0` credits), and low-token review prioritization (avoid grinding stranded credits).
2. **Do not repeat completed publication work:** Check local workshop state files first; skip already-closed/published items unless explicitly asked for a local fixture diff.
3. **Output format:** Report structured audit findings (`critical`/`high`/`info`) citing exact fixture paths, redacting any secret-like strings.
