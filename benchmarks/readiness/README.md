# Delivery readiness runner

Compares two versions of the core guidance on the same tasks, with blinded
grading. It ran the delivery readiness study for
[#46](https://github.com/mv2sa/agent-toolkit/issues/46). [PROTOCOL.md](PROTOCOL.md)
is that study's frozen protocol: its questions, scoring, gates and limits.

Each slot is one agent session in a container with no network. A host broker
checks every model request, keeps the private transcript and holds the budget.
All slots are captured before a person approves the exact public text. Only then
do blinded graders see it.

## Layout

| File | Role |
| --- | --- |
| `settings.json`, `build_release.py` | What a study compares, and the command that builds and seals a release |
| `run.py` | Verifies the sealed release, claims a launch and hands credentials to the worker through a pipe |
| `study.py` | Captures, approves, grades and resumes |
| `slots.py`, `docker_slot.py` | Run one slot and bind what the agent announced to what it did |
| `normalize.py`, `capture_stock_events.py`, `measurement_witness.py` | Turn recorded events into an ordered timeline |
| `scoring.py`, `grader_request.py`, `blind_human_review.py` | Build blinded packets and settle judgments |
| `outcomes.py` | Outcome labels, qualification gates and the paired analysis |
| `browser_review.py`, `human_review.py`, `review_page.html` | One approval from a single private device |
| [`grader/`](grader/README.md) | The qualified blinded grader: prompt, packet code and its own checks |
| `preflight.py`, `deployment.py` | One small request that proves the key, address and model before the first session |
| `runtime/` | Request broker, providers and prices, read-only Git tools and the R2 build and validation tools |

## Run the next study

Provider, model, effort, limits, guidance versions, requests and run order are all in
[`settings.json`](settings.json). Changing them needs no code, as long as the model is
listed for that provider in [`runtime/providers.py`](runtime/providers.py).

1. **Fill a private folder once.** It holds the `opencode` and `rg` programs named
   in `settings.json`, `azure-resource.txt` with the Azure resource name, and
   `review-device.sha256` with the identity of the approval device. Never commit it.
2. **Edit `settings.json` and commit it.** Releases are built only from committed
   files. Give `protocol` a new name and set the two guidance commits and the requests.
   `serves_as` is the exact name the provider answers with. Write down the question and
   the success rule before any counted run.
3. **Build and rehearse.** This takes about three minutes and calls no provider:

   ```bash
   python3 build_release.py NEW_RELEASE PRIVATE_FOLDER   # prints the pin
   cd NEW_RELEASE && python3 -ISB test_v2.py PIN
   ```

4. **Practice on the real model** with `run.py --start PIN practice` and the provider's key
   in the environment. It runs eight sessions, asks no grader and never counts. Fix what it
   shows and build again.
5. **Get an independent review** of the exact release. Then run `qualification`, and
   `study` if it passes. Keep releases in one private folder: results go to `runs/`
   beside them, and a restart continues where it stopped.

The published settings rebuild the #46 study exactly: same guidance, requests, files
and commit IDs. Its new guidance is on a pull request branch, so fetch it first with
`git fetch origin pull/51/head`.

### Providers

| `provider` | Key | Models listed |
| --- | --- | --- |
| `azure` | `AZURE_API_KEY` and `AZURE_RESOURCE_NAME` | GPT |
| `openai` | `OPENAI_API_KEY` | GPT |
| `google` (AI Studio) | `GEMINI_API_KEY` | Gemini |
| `openrouter` | `OPENROUTER_API_KEY` | GPT, Gemini, Claude |
| `opencode` (Zen) | `OPENCODE_API_KEY` | GPT, Gemini |

- **Grading stays on Azure.** A `study` needs the Azure name and key as well.
- **OpenRouter also needs `upstream`** in the agent settings: the one host that may answer,
  such as `openai` or `google-vertex/global`. Another host never takes over.
- **Use a Google key with billing.** On the free tier, Google may use requests to improve its
  products.
- **Only Azure has run live so far.** The other addresses are checked against fictional
  providers and recorded replies, so start with `practice`. No recorded reply covers
  Gemini or Claude on OpenRouter yet.

**What needs a reviewed code change:**

- **A new kind of task:** its project in `build_release.py`, its outcome rules in
  `outcomes.py` and a grader qualified for it. The current [grader](grader/README.md)
  only knows warnings before a build and splits before a pull request.
- **Another grader:** `run.py` names the one that passed. No setting can replace it.
- **A model that is not listed:** add its highest published rates, because every limit relies
  on them. If a provider reports a higher cost than the list, the run stops and only a new
  release with the right prices can go on.
- **A provider with another request format:** the broker knows OpenAI Responses and Gemini.

**Spending:** no limit can go above $10 for the agent or the grader, even by approval
during a run. The budget holds the most each request could cost, counting one token per
byte sent, so a costly model stops well before it has spent its limit. The rehearsal
ends by saying what its fictional study used and the limit it needed. 48 sessions fit
easily on Luna, but not at the price of Sol.

## Checks

`tests/test_readiness_runner.py` runs in CI without containers or a provider. It covers
the request broker, recovery rules, grader faults, analysis, settings and project
builder. `test_v2.py` needs a built release. It runs the real agent program against
fictional providers, in the format and with the editing tools of the model in
`settings.json`. It uses every tool, holds long conversations and cuts the power before and
after every file write.
