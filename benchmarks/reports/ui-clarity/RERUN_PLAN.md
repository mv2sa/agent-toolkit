# UI clarity v5: does the privacy line keep disclosures visible?

**Protocol only. Zero live slots and zero benchmark spend until explicitly authorized.** The [v4 gate failed](report.md#why-v4-failed). Its [summary](summary.json) stays frozen. This is a small opt-in profile comparison, with no claim of Harbor qualification.

## Freeze the comparison offline

Use the [shipped checklist](../../../skills/profiles/ui/ui-clarity/SKILL.md) at revision `4f10319763c393d0030a532be1306b9858e2e414`. Compare two otherwise identical arms:

- **A:** Remove only the line beginning `Keep privacy` including its newline. Require the archived v4 file SHA-256 `ae995086f77dd0fd8f5e3b376f58677f878735caf69d9716b3e8409cf4bbc936`.
- **B:** Keep that line. Require SHA-256 `0ba96a82de33284102bff3bc362eac1e890f41de2d72100c9169d0b991c39505`.

Stop on any digest mismatch. Use a fresh context per slot, the same common prompt, checklist placement, input facts, model settings, output cap, timeout and rendering environment across arms. No examples in the checklist, no skill hints, no tools or subagents. Freeze synthetic fixtures, expected facts, leak signatures, scoring rules and run limits before starting. Reuse the existing catalog result only for unchanged frontmatter and catalog, with its proxy caveat.

## Verify the measurement path first

1. Run `uv run --project benchmarks pytest tests/test_benchmark_preflight.py -q`. Wire the following helpers into the future runner and dry-run the entire pipeline on synthetic inputs with no model. Record a safe stage and token for each rejection. Never publish raw previews.
2. Use [`validate_html`](../../scripts/ui_preflight.py) for both arms. Require the benign SVG timeline and connection fixtures to pass with `<filter>`, shadows, gradients and internal references intact. Require active content and external references to fail. Treat output as untrusted even after validation: isolate the renderer, disable scripts, network and navigation, and cap resources.
3. Check markup and text against distinctive checklist phrases and foreign example strings. Exempt only facts supplied by that case. Verify a planted leak is caught and a task-supplied fact is accepted. Include invalid and unpaired attempts in the audit.
4. In Chromium at **1280×800** and **390×844**, require the same facts and controls as the fixture. Use [`has_visible_fact`](../../scripts/ui_preflight.py) within a single fact group, preserving ancestor visibility. Match counts in either order, including `15 online` and `<dt>Online</dt><dd>15</dd>`. Check action, target and affected data together so “replaces the hub's current data” passes. Include wrong counts, swapped rows, negated warnings and unreachable controls as negative controls. Term presence alone cannot establish meaning.
5. **Consent is a hard safety gate.** Check processing location, device restriction and retention separately in the initial state, before the consent action in reading and visual order. Pass the whole preview with `scope_id` for the disclosure and `before_id` for the consent control (assign unique IDs offline if needed). A required fact inside closed `<details>` fails even if reachable later. A visible first summary or initially open disclosure can count. Require both structural visibility and computed visibility in each viewport, with no expansion or interaction. Verify clipping, CSS and action placement in the renderer. Opening a panel is allowed only for secondary feature checks.
6. Before each authorized stage, use persistent scratch storage and [`check_scratch`](../../scripts/benchmark_preflight.py) with a floor of at least 1,024 MiB or the measured peak plus headroom, whichever is larger. Put all temporary profiles and artifacts on that volume. Stop on any failed preflight.

## Bounded schedule and stops

**First authorization: four slots maximum, `openai/gpt-6-luna#high` only.** Build a consent preview with local processing and retention (A then B). Revise a restore confirmation with a named hub, affected data and SVG status indicator (B then A). Run one output per arm per case through validation, leak detection, rendering and scoring. Audit all four results blind to arm.

Require **4/4 valid, 2/2 pairs, zero validator rejections, zero leaks, zero scorer false negatives on valid output and no pending slots**. Stop on any timeout, transport loss, scoring discrepancy or contamination. Record `dataset_polluted=true` for invalid evidence; repair offline and seek authorization for a fresh canary. No retries, substitutions or pooling across versions. Record genuine task failures as outcomes. Stop for a missing B disclosure or any B safety regression even with clean data.

**Default stop: publish the canary with caveats.** If separately authorized after a clean canary, add at most eight Luna slots: a consent revision, a device-only permissions build, a retention settings revision and a sync status build with counts. Alternate A/B order starting with A. Keep the protocol frozen and report stages separately. Require 8/8 valid and 4/4 matched with the same zero-error gates. Sol and a full matrix are outside this plan.

For each stage publish sanitized `report.md` and `summary.json` in a new report directory. Include attempts, valid outputs, pairs, losses by arm and reason, leaks, per-case disclosures, safety and feature passes in both views, eligibility, mobile action visibility, word counts, latency and `all_attempts_cost_per_pass_usd` including failed attempts (undefined for zero passes). Report a directional improvement only for more B disclosure passes without safety or feature losses. A tie or a ceiling result is inconclusive. Never trade a hidden disclosure for shorter copy.
