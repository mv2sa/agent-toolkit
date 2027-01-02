# Reproducing the delivery pilot

The [frozen protocol](PROTOCOL.md) defines the four slots, decisions and limits.
From a reviewed revision, run the transport and scoring rehearsal without credentials:

```sh
uv run --offline --locked --project benchmarks pytest \
  tests/test_delivery_pilot.py tests/test_delivery_pilot_run.py -q
```

Use a private directory on writable persistent storage. The launch needs a separately
authorized run, current Azure Standard pricing, an idle deployment and a trusted launcher
from the reviewed checkout. The setup below makes a read-only, source-only archive:

```sh
umask 077
root=$(mktemp -d /var/tmp/toolkit-delivery-pilot.XXXXXXXX)
mkdir "$root/release" "$root/run"
launcher="$PWD/benchmarks/delivery_pilot/launch_pilot.py"
git archive HEAD -- $(python3 -ISB "$launcher" sources) | tar -x -C "$root/release"
chmod -R a-w "$root/release"
pin=$(python3 -ISB "$launcher" freeze "$root/release" "$root/run")
```

For the authorized launch, a private credential mechanism supplies `AZURE_RESOURCE_NAME`
and `AZURE_API_KEY` to `python3 -ISB "$launcher" live "$root/release" "$root/run" "$pin"`.
Use the reviewed checkout's launcher, not a script from the release. It verifies the
pin and rejects extra files or writable inputs before loading release code. Both paths
must have trusted directory ancestors; only root-owned sticky ancestors may be writable
by other users. The read-only deployment inventory check precedes inference. Calls are
serial; practice stops on a missed dependency hold before the resume turn. Both practice
slots are audited and their evidence recorded before the first held-out request.
Reopening the exclusive claim directory never retries a request.

Run `python3 -ISB "$launcher" audit "$root/release" "$root/run" "$pin"` to recover counts
and score sealed checkpoints without credentials or network, including after an
interruption. This does not reopen a partial run. Exit 0 means the evidence is complete,
not that the task passed;
exit 1 means the run stopped incomplete; exit 2 means setup or evidence custody failed.
The private `.reply` files contain model text and must stay outside the repository. The
audit prints only bounded outcomes, digests and accounting fields. Keep the aggregate
and reviewed source pin; remove owned raw scratch after evidence verification.

A `provider_receipt` stop can carry a fixed attempt reason in the audit:
`receipt_json` (encoding or strict JSON), `receipt_size`, `receipt_model`,
`receipt_settings`, `receipt_identity`, `receipt_output`, `receipt_usage`,
`receipt_replay`, or `receipt_context` (unexpected storage or continuation).
Unclassified failures and older receipts keep `other_response_validation`.
The reasons identify failed checks without exposing response content. Every
rejected receipt retains its reservation and produces no reply checkpoint.

Upkeep: rerun the model-free tests for protocol, validator or route changes. Reverify
deployment identity, pricing and the current transport on any expressly approved rerun.
New or materially changed scored cases need an independent freeze and fresh canary.

The pilot shares the readiness settings and budget ledger and accepts only its pinned
Azure Responses route. A change to the expected route, framing, output limit or either
token rate stops a new freeze until the pilot is reviewed and updated. Audit an earlier
run using its archived source revision.
