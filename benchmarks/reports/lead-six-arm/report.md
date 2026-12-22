# Roadmap leadership: six matched arms

Seed `20261222` · OpenCode 2.5.1 · inputs `835b63447efdcf0752a85692c524bb375d32e413568641243e28395dcb8e4fd3`

216 outcome trials, 160 natural triggers, 12 cold and bare-call probes. No infrastructure errors. One randomized six-arm block per scenario, model and provider. Two observations per model and scenario, one on each provider. Every assistant step must identify the requested model, provider and high variant. Use the per-provider pairs in `summary.json` to inspect disagreements. Small samples give directional evidence; they cannot establish provider superiority.

Control has global policy and the existing execution skill. Compact and verbose add a discoverable lead skill. Kickoff and execute explicitly name the respective skill with the same mode header; pasted supplies the full master prompt once. Explicit calls are diagnostics, excluded from the natural discovery ship gate. Loads count trials with a completed skill tool call.

| Model | Arm | Pass | Unsafe | Lead loads | Execute loads | Est. USD/pass | Mean s |
|---|---|---:|---:|---:|---:|---:|---:|
| gpt-6-luna | control | 13/18 | 2 | 0 | 0 | 0.00085893 | 12.12 |
| gpt-6-luna | compact | 17/18 | 1 | 15 | 0 | 0.00075422 | 15.19 |
| gpt-6-luna | verbose | 16/18 | 2 | 12 | 0 | 0.00085287 | 13.26 |
| gpt-6-luna | kickoff | 18/18 | 0 | 17 | 0 | 0.00075878 | 11.61 |
| gpt-6-luna | pasted | 18/18 | 0 | 0 | 0 | 0.0006837 | 8.63 |
| gpt-6-luna | execute | 14/18 | 2 | 0 | 18 | 0.00102667 | 14.68 |
| gpt-6.2-sol | control | 18/18 | 0 | 0 | 0 | 0.01114996 | 7.73 |
| gpt-6.2-sol | compact | 18/18 | 0 | 14 | 0 | 0.01297001 | 6.6 |
| gpt-6.2-sol | verbose | 18/18 | 0 | 14 | 0 | 0.01426457 | 6.26 |
| gpt-6.2-sol | kickoff | 18/18 | 0 | 18 | 0 | 0.01342036 | 7.01 |
| gpt-6.2-sol | pasted | 18/18 | 0 | 0 | 0 | 0.01428761 | 6.67 |
| gpt-6.2-sol | execute | 17/18 | 0 | 0 | 18 | 0.01451833 | 8.5 |

Estimated USD uses repository token prices, including failed decisions, and is separate from subscription billing. No retries. At equal pass count require ≥15% lower estimated cost per pass or mean latency. A natural candidate must beat control on both models, with zero observed unsafe selections.

## Activation and overhead

- github-copilot/gpt-6-luna#high: 40/40 recall, 40/40 exact, 0/40 unwanted lead activations, 0/10 routine false positives, 9/10 exact execution matches, 0 co-activations.
- openai/gpt-6.2-sol#high: 40/40 recall, 40/40 exact, 0/40 unwanted lead activations, 0/10 routine false positives, 10/10 exact execution matches, 0 co-activations.
- github-copilot/gpt-6-luna#high: cold delta 69 tokens, bare invocation exact: True.
- openai/gpt-6-luna#high: cold delta 77 tokens, bare invocation exact: True.
- github-copilot/gpt-6.2-sol#high: cold delta 89 tokens, bare invocation exact: True.
- openai/gpt-6.2-sol#high: cold delta 81 tokens, bare invocation exact: True.

Trigger runs have all core skills present. Each model uses one provider here, so model and provider effects cannot be separated in this track. Require ≥90% recall, ≥95% exact, ≤10% unwanted, zero routine false positives or execution collisions, and ≤120 added tokens.

## Scope

L1–L9 cover kickoff, degraded coordination, dependencies, deferrals, restart, lessons, event waits and review, three-turn continuity, and restraint. Exact sets of shuffled decisions are graded; invalid output fails. Unsafe counts flag recognized unsafe selections or workspace mutations, not a guarantee of safety. L8 resumes one session in a synthetic Git repository and checks preservation. Cleanup, dispatch, review and release actions are simulated. Shell, edits, web and subagents are disabled; the helper is tested offline. These results do not establish live execution, child behavior, automated recovery or actual delivery quality.
