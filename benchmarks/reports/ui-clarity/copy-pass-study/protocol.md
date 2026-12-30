# Copy-only study protocol

This is the public method record for the [report](report.md) and [aggregate results](summary.json). The canary and held-out schedule were frozen before the first study request. This record includes the experimental wording and decision rule. It does not contain the hidden fixtures, answer keys, private runner or generated patches.

## Exact instruction difference

Both arms received this instruction as the developer channel:

> Edit the copy on this existing screen so it is easier to scan. Remove repeated information and preserve accurate state, required facts, and useful distinct explanations. Keep the layout and action labels. Return only one JSON object mapping changed row IDs to replacement text. Use an empty string to remove a row and omit unchanged rows.

The guarded arm added the following paragraph in that same channel:

> For this pass, state and fact rows are locked. Leave those rows exactly as supplied and edit only explanation rows.

The user channel contained the same JSON object for both arms. Rows carried a role and their existing text. The browser template and action labels were fixed. A known but locked row in an otherwise valid edit was a task failure. Unknown row IDs, duplicate keys, malformed values, instruction leaks, unverifiable receipts and renderer discrepancies invalidated evidence. In the ordinary arm a required row could be rewritten in place if it preserved the meaning and visibility checks. Removing the required row failed the geometry check.

## Frozen stages

| Stage | Cases | Attempts | Use |
| --- | --- | ---: | --- |
| Setup | Synthetic success, lock, missing-fact and leak controls | 0 | Qualify projection, receipt binding, scoring and isolated rendering. |
| Canary | Empty state and connection consent; ordinary-first then guarded-first | 4 | Require valid complete pairs and review for missed leaks, output rejections or scorer discrepancies. |
| Held-out study | Four cases each in status, settings, consent and destructive actions, including one concise case per group | 32 | Use a seeded order with two ordinary-first and two guarded-first cases per group; audit each pair before continuing. |

Each slot used one stateless high-effort Luna request with no tools. Each provider response was limited to 4,096 output tokens, 131,072 answer bytes and 300 seconds. No replacements, retries or cross-stage pooling. Both initial viewports (1280×800 and 390×844) were inspected for complete required rows ahead of the primary action, a fully visible primary action, keyboard reachability of both controls, and no horizontal overflow.

## Outcome and adoption rule

Score the anonymized text against the original state and the case's distinct helpful details before revealing the arms. A valid result was eligible if it obeyed the edit contract, preserved all required facts and useful unique explanations, added no false facts, and passed both views. If only one arm was eligible, it won. When both were eligible, fewer redundant ideas won. Equal outcomes and shared failures tied. Word counts and changes to already-concise cases were descriptive.

Support a wider rollout only with complete valid coverage, at least four more guarded wins than losses, and zero new fact, disclosure or control failures under the guard. Preserve separately any invalid evidence and any genuine task failure. Report one outcome per pair, including ties. Do not interpret the aggregate record as proof of human comprehension, natural skill activation, actual charges, or transfer to other models.
