# Pending capability and benchmark work

The [evidence gates](../CONTRIBUTING.md#required-acceptance--benchmark-gates) apply before new measurements. Nothing here authorizes live calls or changes a [recorded decision](SKILL_EVAL_LEDGER.md).

- **UI clarity (closed):** The [v5 Luna canary](../benchmarks/reports/ui-clarity/README.md) stopped after one valid consent pair. B omitted the device-only disclosure in both views. Neither restore slot ran. No expansion is authorized. Qualification remains failed.
- **Settled decision reuse:** Offline protocol and synthetic fixtures prepared; paused. Test whether a capability can use a supplied, applicable decision without asking again while still asking when scope changes or evidence conflicts. Measure redundant questions and incorrect reuse separately. Require explicit authorization before the cheap canary or any other live run.
- **Code review:** [#36](https://github.com/mv2sa/agent-toolkit/issues/36) records the completed failure-path calibration (10 defective and 10 clean cases). Both blanket strategies failed. Next, calibrate targeted deterministic checks with a near-zero clean-diff false-positive ceiling before measuring defect catch rate in matched trials.

Related work stays in its existing threads: [memory benchmark proposal #28](https://github.com/mv2sa/agent-toolkit/issues/28), [field notes #31](https://github.com/mv2sa/agent-toolkit/issues/31), and [`check_delivery_state.py` Git failure and read-only checks #35](https://github.com/mv2sa/agent-toolkit/issues/35) with [PR #37](https://github.com/mv2sa/agent-toolkit/pull/37).
