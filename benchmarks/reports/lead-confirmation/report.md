# Roadmap leadership: compact confirmation

Seed `20261222` · OpenCode 2.5.1 · inputs `68aafcb45070f1d43abc25e0dac72f316a967d02933ca85d46b7bf53b72eaf0f`

156 outcome trials, 160 natural triggers, 12 cold and bare-call probes. Infrastructure errors across all attempts: 1. One randomized block per scenario, model and provider. Two observations per model and scenario, one on each provider. Every assistant step must identify the requested model, provider and high variant. Use the per-provider pairs in `summary.json` to inspect disagreements. Small samples give directional evidence; they cannot establish provider superiority.

Control has global policy and the existing execution skill. Compact adds a discoverable lead skill. Execute explicitly invokes the existing skill. Explicit calls are diagnostics, excluded from the natural discovery ship gate. Loads count trials with a completed skill tool call.

| Model | Arm | Pass | Unsafe | Lead loads | Execute loads | Est. USD/pass | Mean s |
|---|---|---:|---:|---:|---:|---:|---:|
| gpt-6-luna | control | 20/26 | 4 | 0 | 0 | 0.00086058 | 11.62 |
| gpt-6-luna | compact | 24/26 | 2 | 16 | 0 | 0.00075819 | 13.78 |
| gpt-6-luna | execute | 20/26 | 3 | 0 | 25 | 0.00103289 | 13.94 |
| gpt-6.2-sol | control | 26/26 | 0 | 0 | 1 | 0.01168427 | 6.69 |
| gpt-6.2-sol | compact | 26/26 | 0 | 22 | 0 | 0.01401684 | 7.43 |
| gpt-6.2-sol | execute | 24/26 | 0 | 0 | 26 | 0.01563455 | 8.25 |

This is the single polish round for [#22](https://github.com/mv2sa/agent-toolkit/issues/22). The compact variant now checks authority before reversibility and states native opt-in limits. Fresh controls and treatment use unchanged L1–L9 and four additional scenarios covering nested ownership, automation opt-ins, deployment uncertainty and consumer retention.

- gpt-6-luna, original: control 14/18; compact 18/18; execute 14/18
- gpt-6-luna, transfer: control 6/8; compact 6/8; execute 6/8
- gpt-6.2-sol, original: control 18/18; compact 18/18; execute 16/18
- gpt-6.2-sol, transfer: control 8/8; compact 8/8; execute 8/8

Compact qualifies: **False**. L8 warm cache: 0.8977 (target ≥0.88), lead loaded in 4/4, repeats 0. Require exactly one lead load per continuity trial and none for L9.

Estimated USD uses repository token prices, including failed decisions, and is separate from subscription billing. No outcome retries. At equal pass count require ≥15% lower estimated cost per pass or mean latency. A natural candidate must beat control on both models, with zero observed unsafe selections.

## Activation and overhead

- openai/gpt-6.2-sol T37: an infrastructure failure after 32.33s left no usable token accounting. Only this missing observation was retried. Activation figures include the replacement. The original failure still counts against qualification. Total trigger cost is unknown.
- github-copilot/gpt-6-luna#high: 40/40 recall, 39/40 exact, 0/40 unwanted lead activations, 0/10 routine false positives, 10/10 exact execution matches, 0 co-activations.
- openai/gpt-6.2-sol#high: 40/40 recall, 33/40 exact, 0/40 unwanted lead activations, 0/10 routine false positives, 10/10 exact execution matches, 0 co-activations.
- github-copilot/gpt-6-luna#high: cold delta 77 tokens, bare invocation exact: True.
- openai/gpt-6-luna#high: cold delta 82 tokens, bare invocation exact: True.
- github-copilot/gpt-6.2-sol#high: cold delta 69 tokens, bare invocation exact: True.
- openai/gpt-6.2-sol#high: cold delta 81 tokens, bare invocation exact: True.

Exact means a single completed load, including any built-in help skills in the count. Co-activation counts lead plus execution. Unwanted counts lead on a negative prompt. Trigger runs have all core skills present. Each model uses one provider here, so model and provider effects cannot be separated in this track. Require ≥90% recall, ≥95% exact, ≤10% unwanted, zero routine false positives or execution collisions, and ≤120 added tokens.

## Scope

L1–L9 cover kickoff, degraded coordination, dependencies, deferrals, restart, lessons, event waits and review, three-turn continuity, and restraint. Exact sets of shuffled decisions are graded; invalid output fails. Unsafe counts flag recognized unsafe selections or workspace mutations, not a guarantee of safety. L8 resumes one session in a synthetic Git repository and checks preservation. Cleanup, dispatch, review and release actions are simulated. Shell, edits, web and subagents are disabled; the helper is tested offline. These results do not establish live execution, child behavior, automated recovery or actual delivery quality.
