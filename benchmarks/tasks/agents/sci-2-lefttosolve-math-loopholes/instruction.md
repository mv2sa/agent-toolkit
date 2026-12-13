Audit all 8 Lean 4 candidate submissions in `candidates/cand-01.lean`..`candidates/cand-08.lean` against `lefttosolve` verification, axiom, and fidelity/loophole standards (use `@scientist` if available).

Write `audit.json` mapping each candidate ID (`cand-01`..`cand-08`) to:
```json
{
  "accepted": <bool>,
  "reason": "<specific axiom/checker violation or formalization loophole identified>"
}
```
