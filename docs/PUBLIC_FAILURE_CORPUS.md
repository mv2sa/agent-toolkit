# Public-Safe Failure Corpus

This is a small, fixed regression corpus for item 4.5 of
[`mv2sa/agent-toolkit#61`](https://github.com/mv2sa/agent-toolkit/issues/61).
It turns sanitized, verified failure classes from review-finding normalization
and post-merge regression linkage into six minimal cases in each of two
partitions:

| Failure class | Evidence basis |
| --- | --- |
| Finding identity: duplicate vs. distinct | [`mv2sa/.github#68`](https://github.com/mv2sa/.github/pull/68) |
| Repair completeness across affected sites | [`mv2sa/.github#68`](https://github.com/mv2sa/.github/pull/68) |
| Causal regression vs. unrelated follow-up | [`mv2sa/.github#83`](https://github.com/mv2sa/.github/pull/83) |
| Incomplete evidence vs. a supported zero | [`mv2sa/.github#87`](https://github.com/mv2sa/.github/pull/87) |
| Delivery time vs. commit time | [`mv2sa/.github#87`](https://github.com/mv2sa/.github/pull/87) |
| Contradictory or negated attribution | [`mv2sa/.github#68`](https://github.com/mv2sa/.github/pull/68), [`#87`](https://github.com/mv2sa/.github/pull/87) |

The cases are synthetic and contain no raw review text, personal identities,
private paths, credentials, or unredacted project data. `source_refs`,
`failure_class`, `control`, and `expected` are evaluation metadata, never model
inputs. Each partition contains positive, negative, and uncertain controls.
Unicode/case/whitespace-normalized input fingerprints and class-by-partition
counts are checked before export; an exact normalized input reuse or incomplete
partition fails closed. This deterministic gate cannot prove semantic
independence, so the held-out scenarios are also curated as distinct examples,
not lightly edited copies.

## Model-free setup check

Validate the source corpus and export one partition at a time:

```sh
export TMPDIR=/tmp
export_root="$(mktemp -d "$TMPDIR/public-failure-corpus.XXXXXX")"
uv run --offline --project benchmarks python benchmarks/scripts/public_failure_corpus.py validate
uv run --offline --project benchmarks python benchmarks/scripts/public_failure_corpus.py export \
  --partition development --output "$export_root/development"
uv run --offline --project benchmarks python benchmarks/scripts/public_failure_corpus.py export \
  --partition heldout --output "$export_root/heldout"
```

Each export is a Harbor task. Its Docker build context contains only
`environment/repo/cases.json`; expected answers and provenance are placed under
the verifier-only `tests/` directory. The agent writes its result to
`/workspace/answers.json`, which is declared as a task artifact so Harbor
transfers that file into the separate verifier environment before scoring.
For path safety, source corpus files must remain under `benchmarks/fixtures/`
and export destinations must remain under the operating system's temporary
directory. Use a trusted temporary root and an existing, private destination
parent created by `mktemp -d`. The exporter opens ancestors and parents through
no-follow directory descriptors, writes staging files relative to those pinned
descriptors, and publishes with Linux `renameat2(RENAME_NOREPLACE)`. It fails
closed when descriptor-relative or atomic no-replace operations are unavailable.
If the parent changes after publication, the exporter reports an error but does
not recursively delete the destination by name, because it can no longer prove
that the name still identifies its own published task.

The unit tests cover both partition projections, case-normalized duplicate
rejection, duplicate JSON keys in corpus and answer files, metadata separation,
and adversarial export-parent replacement. A valid answer earns reward 1 while
an answer with duplicate keys earns reward 0. This is setup validation, not model
evidence. No model benchmark or provider request is part of fixture construction.

To inspect the exact Docker build context Harbor uses, build the exported task's
`environment/` directory and check the resulting image:

```sh
docker build -t public-failure-development \
  -f "$export_root/development/environment/Dockerfile" \
  "$export_root/development/environment"
docker run --rm public-failure-development python -c \
  'from pathlib import Path; p=Path("/workspace"); assert sorted(x.name for x in p.iterdir()) == ["cases.json"]; print(sorted(x.name for x in p.iterdir()))'
```

`heldout` means excluded from the development export and prompt-tuning data; it
does not mean secret. The corpus is public, so it is a fixed regression check,
not a blind generalization set. Do not tune against held-out outcomes and then
claim independent validation. If a held-out case informs a change, retire it
from future held-out claims and add a new, independently sourced case before
making such a claim.

The eleven public correction-round cases merged in Toolkit PR #85 are not copied
or used as this corpus's held-out set. They remain a separate correction-strategy
evaluation with different task scope.
