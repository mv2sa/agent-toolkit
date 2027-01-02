# Reproducing the delivery pilot

The [frozen protocol](PROTOCOL.md) defines the four slots, decisions and limits.
From a reviewed revision, run the transport and scoring rehearsal without credentials:

```sh
uv run --offline --locked --project benchmarks pytest \
  tests/test_delivery_pilot.py tests/test_delivery_pilot_run.py -q
```

Use a private directory on writable persistent storage. The launch needs a separately
authorized run, current Azure Standard pricing, an idle deployment and the original
reviewed sources. The setup command below makes a source snapshot from committed files:

```sh
umask 077
root=$(mktemp -d /var/tmp/toolkit-delivery-pilot.XXXXXXXX)
mkdir "$root/release" "$root/run"
git archive HEAD benchmarks/delivery_pilot benchmarks/readiness \
  benchmarks/scripts/benchmark_preflight.py | tar -x -C "$root/release"
runner="$root/release/benchmarks/delivery_pilot/run_pilot.py"
pin=$(python3 -IB "$runner" freeze "$root/run")
```

For the authorized launch, a private credential mechanism supplies `AZURE_RESOURCE_NAME`
and `AZURE_API_KEY` to `python3 -IB "$runner" live "$root/run" "$pin"`. The read-only
deployment inventory check precedes inference. Default-tier calls are serial and the
next turn is only admitted with attested rate headroom. A missed dependency hold in
practice is recorded and stops before the resume turn. There is one exclusive claim
directory for the frozen run. Reopening it never retries a request.

Run `python3 -IB "$runner" audit "$root/run" "$pin"` to recover counts and score sealed
checkpoints without credentials or network, including after an interruption. This does
not reopen a partial run. Exit 0 means the evidence is complete, not that the task passed;
exit 1 means the run stopped incomplete; exit 2 means setup or evidence custody failed.
The private `.reply` files contain model text and must stay outside the repository. The
audit prints only bounded outcomes, digests and accounting fields. Keep the aggregate
and reviewed source pin; remove owned raw scratch after evidence verification.

Upkeep: rerun the model-free tests for protocol, validator or route changes. Reverify
deployment identity, pricing and the current transport on any expressly approved rerun.
New or materially changed scored cases need an independent freeze and fresh canary.
