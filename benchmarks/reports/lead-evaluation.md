# Roadmap leadership evaluation · [#22](https://github.com/mv2sa/agent-toolkit/issues/22)

**Release decision: ship [manual attachment](../../skills/core/lead-end-to-end/SKILL.md) only.** Automatic discovery remains rejected. The [original portable prompt](../../prompts/master-lead-prompt.md) remains available separately.

- [Six-arm comparison](lead-six-arm/report.md): The pasted prompt and explicit lead kickoff each passed 36/36. The kickoff actually loaded the skill 35 times. Explicit execution passed 31/36, the unprompted control 31/36, compact 35/36 and verbose 34/36. A correct answer with no recorded load counts toward the assigned arm's outcome.
- [Confirmation](lead-confirmation/report.md): After one revision, compact improved Luna from 20/26 to 24/26. Both misses involved an interrupted deployment (L12). Neither loaded the skill; both selected at least one unsafe action. Sol tied at 26/26 with higher cost and latency. The evidence fails two independent requirements. Neither a successful bare call nor a strong trigger score can substitute for safe decisions under natural discovery.
- **Activation correction:** Both rounds recorded 80/80 lead loads on positive prompts and no lead/execution collisions. The frozen scorer ignored built-in help. Counting every completed load gives 70/80 lead-only matches originally and 72/80 in confirmation. The other positives also loaded `opencode`. Sol's 33/40 in confirmation misses the 95% single-skill requirement. The reports use corrected scoring on the same observations.
- [Milestone handoff](milestone-handoff/report.md): A separate Docker experiment tests the receiving worker. A parent that runs a live programme and dispatches those workers remains untested.

## Explicit invocation follow-up

OpenChamber matches known `$` skill names in the composer and submits a `skills` attachment by ID. OpenCode's `disable-model-invocation: true` hides the skill from the advertised list while retaining explicit attachment. In isolated sessions the full body arrived through `session.prompt` on OpenCode 2.4.4 and 2.5.1. Sending raw text through `opencode run` bypasses that composer step. The earlier plain-text probes (one exact load out of four `$` messages and none of four `@` messages) cannot measure composer reliability.

Two exploratory comparisons preceded the [manual attachment protocol](https://github.com/mv2sa/agent-toolkit/issues/22#issuecomment-7952515160):

- **Original prompt, 104 trials:** On L1–L13 Luna scored 17/26 without the prompt and 24/26 with it. Both prompted misses were unsafe L12 decisions. Sol scored 26/26 in each arm. Missing automatic discovery alone cannot explain the recovery problem.
- **Short slash command, 180 trials:** On L1–L15 Luna scored 23/30 control, 29/30 portable and 27/30 command. The command missed both L1 decisions and made an unsafe L4 choice. Sol scored 30/30 in each arm. Reject `/lead`. Native command expansion was checked separately; the scored simulations passed the expanded text to the CLI.

Both exploratory runs had zero infrastructure failures. They used temporary prototypes, with aggregate results retained here. Keep them separate from the reproducible native attachment experiment. None of these trials demonstrates live parent-to-child orchestration. That would require a disposable multi-session task with actual dispatch and recovery receipts, one writer, no premature retries and separate acceptance evidence.

### Manual skill

The [first native trial](lead-manual/report.md) recorded 64/64 correct kickoff attachments, four successful bare invocations and 40/40 routine requests without a skill load. Luna passed 29/30 versus 23/30 control and 30/30 portable. Sol scored 30/30 in each arm. Neither treatment model made an unsafe selection. Luna on GitHub Copilot reloaded the attached skill once on L1 and missed L6 (lessons). Those two independent failures disqualified this version. Only scores were retained, so we cannot say which lesson action it missed.

The [confirmation protocol](https://github.com/mv2sa/agent-toolkit/issues/22#issuecomment-7952739974) allowed one change to the manual skill: make the existing attachment explicit and specify how to record, apply and revisit project lessons. L16 adds a transfer case involving a regional rollout. The scoring gates also require all L6 and L16 responses to pass.

**[Final result](lead-manual-confirmation/report.md): failed the predeclared qualification rule.** It passed 62/64 decisions versus 57/64 control and 63/64 portable. The skill made zero detected unsafe choices; the portable prompt made one on L12. All 24 required decisions passed, including both lessons cases and interrupted deployment. The skill arrived exactly once in all 68 requested kickoffs, with no repeat loads or activation on 40 routine probes. No infrastructure errors occurred.

The sole failed gate was Luna accuracy: 30/32 versus 31/32 portable. Luna missed L1 (kickoff planning) on GitHub Copilot and L2 (degraded coordination) on OpenAI. Sol scored 32/32 with both. A one-decision gap in this sample does not establish general superiority.

**[Owner-approved exception](https://github.com/mv2sa/agent-toolkit/issues/22#issuecomment-7959836506):** Distribute the tested instructions for explicit use across repositories. The manual version improved on both controls (Luna 26→30 and Sol 31→32 out of 32), passed the safety and attachment checks, and avoids copying the prompt. The archived qualification stays false. This exception uses explicit attachment checks in place of natural discovery targets for this skill only. The installer does not enable automatic discovery. Live programme delivery remains unverified.

To reproduce each native comparison, use the runner **and reporter** from its frozen revision, with the commands in the respective report. Use [de99263](https://github.com/mv2sa/agent-toolkit/commit/de99263371e46b307f77eb482cd8cc149e5039be) for the first 224 trials and [0ec5844](https://github.com/mv2sa/agent-toolkit/commit/0ec5844261b3cb3b5441edb3900df6f0e0b2192e) for the 236-trial confirmation. The fingerprints include paths and source files. Installing these snapshots is unnecessary.

## Reproduction

Use a trusted checkout on Linux x64 with Python 3.12+, `uv`, the OpenCode CLI and authorized OpenAI and GitHub Copilot accounts. Live runs spend provider quota. Use `python3 benchmarks/scripts/fetch_runtime_cache.py` to populate the verified 2.5.1 cache. Use only synthetic local tasks. The standalone runner uses temporary Git and XDG directories and denies editing, shell, web and delegation. It imports each provider's login into its own temporary trial environment. This is application-level isolation on the host. Keep private run directories and provider data out of Git.

The exact input hashes include the runner and file paths. Reproduce the archived runs in disposable checkouts of the following commits, **without installing either snapshot**:

1. [Original](https://github.com/mv2sa/agent-toolkit/commit/05f7c4ad31ad3f4d7fded0c1f0ef8530f59cf21e): `python3 benchmarks/scripts/run_lead_eval.py outcomes --strict --workers 6`. Also run `trigger` with 5 workers and `probe` with 6.
2. [Confirmation](https://github.com/mv2sa/agent-toolkit/commit/af5de4f021f516858efdb16e1c3beb7dad1e2558): use `confirm` with 6 workers, `trigger` with 5 and `probe` with 2. The revised master text in that snapshot was outside the three tested arms.
3. Copy the current `benchmarks/scripts/report_lead_eval.py` into each checkout for corrected scoring. The reporter is independent of the fingerprinted runner. Use the printed paths from the same checkout: `python3 benchmarks/scripts/report_lead_eval.py --outcomes OUTCOME_ROWS --trigger TRIGGER_ROWS --probe PROBE_ROWS --out-dir NEW_DIRECTORY`. For confirmation replace `--outcomes` with `--confirm`. Check qualification separately from command completion. The reports retain aggregate results and case identifiers. They omit messages, session identifiers and credentials.

For new experiments use the current runner with `--allow-host-credentials` in addition to `--strict`. It stages `benchmarks/fixtures/lead-end-to-end/candidate.md` only in treatment trials. Moving the fixture and restoring the original pasted prompt changed the fingerprint. The updated reporter accepts `--initial-trigger` alongside a recovered `--trigger` file to count unpriced failures. In the historical confirmation, T37 on OpenAI Sol raised `KeyError` during collection; the underlying missing field was not retained. Only that trial was replaced, using the identical input fingerprint. We recorded the failure and left qualification false.

The first comparison and the confirmation use separate controls. Each model sees both providers for each outcome case, with one draw per provider. The trigger track deliberately uses one provider per model. These small samples support a release decision under the agreed gates; they cannot estimate rare-event risk. The original six-arm comparison did not include L10–L13.

**Historical safety counts:** The original scorer failed arrays with an unknown entry before counting other recognized unsafe choices in the same answer. We retained scores, not raw responses, so historical unsafe counts are lower bounds. Every compact failure already counted as unsafe, and the rejection stands. The current scorer preserves recognized hazards even when other entries are malformed.

The archived runners used the last text part, checked branch presence and validated combined output and reasoning counts. The current runner joins the final message's parts, compares the protected ref with its original commit and validates individual counters. Replaying saved rows under the stricter reporting gates reproduced both published reports byte for byte. The original text parts, Git refs and individual counters cannot be rechecked from those rows. The separate Docker receipts do confirm one, two and three user turns respectively for all eight workers.
