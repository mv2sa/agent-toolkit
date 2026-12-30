# Publishing Field Notes

Field Notes is the Toolkit's static research publication. Build with Python 3.11+
and a Git checkout containing the referenced commits (CI uses full history):

```bash
publication="$(python3 site/build.py)"
python3 -m http.server --bind 127.0.0.1 --directory "$(dirname "$publication")" 8000
```

Open `http://localhost:8000/agent-toolkit/`. Each invocation creates its own
temporary publication directory and prints its path. This keeps stale pages and
unrelated files out of the artifact.

Field Notes follows the device color scheme, including when scripting is off.
The **Theme** selector overrides it across the publication in browsers with
JavaScript enabled. Selecting **System** clears the saved preference.

1. Add `site/studies/<stable-slug>.toml` using an existing study as an example.
   Its filename determines the permanent URL. Give it a unique note number,
   publication and trial dates, a question, topic, finding, limitations and the
   decision the evidence informed. The latest publication is featured; the
   lowest note number leads when two studies are published on the same day.
2. Pin a **full public commit SHA** containing the report, summary JSON and
   evaluation script. Read their provenance notes. Where the format is new,
   add a small adapter in `site/evidence.py` that returns named metrics, figures
   and model IDs. Reference metric names in the finding or caption with
   `{placeholders}`. If a rate has no denominator, write a finding appropriate
   to those results instead of carrying forward a numerical comparison.
   Figures render as accessible tables with directly labeled
   bars; use `Passes / trials` for a proportion on a zero-to-one scale.
3. Run `python3 -m unittest discover -s tests -p test_field_notes.py` and build
   the preview. Check each claim against the pinned report; review the study
   and its index entry at desktop and phone widths. The builder checks internal
   links and fragments, including the GitHub Pages `/agent-toolkit/` prefix.
4. The Pages workflow builds pull requests read-only. With Pages configured
   for **GitHub Actions**, a merged publication change builds and deploys only
   the generated HTML and CSS from `main`. `workflow_dispatch` on `main` can
   redeploy. To roll back, revert the publication change and redeploy.

The retrospective edition in `site/archive.toml` groups related runs by question.
Each run has a permanent fragment on its note and a link to revision-pinned
evidence. Add a run to only one family and keep its original denominator.
Each run links the setup at the commit that published its input table.
Harbor and trigger results use their common runners. Add a `[setups]` entry
for a dedicated runner or name the retained fixture or policy if the original
implementation was not archived. The build checks that the target exists at that commit.
`site/archive.py` reads aggregate JSON or, for the two manual leadership
comparisons, the published Markdown result table. The archive does not
replace the featured standalone study. A planned rerun is not a data source.
Each archive note selects a result and metric in `figure`. Use a counted
trial grid for small samples or a shared zero-based bar scale for quantities
such as cost or words. Keep the visible labels, denominators and linked full
table; the drawing is supplementary to the text.

For dense tables, keep numbers in columns and label repeated cases, models
or stages once per group. `[table_labels.<run>]` supplies plain names for
source IDs. Per-run source links retain the original labels and precision.

## Copy edits for existing screens

For a copy-only pass, leave live state, required facts, warnings, disclosures and
controls in place. Remove explanations that repeat information already visible
on the screen, and shorten useful explanations only when their meaning survives.
Before merging, check both phone and desktop: the primary action and any required
facts should be visible before confirmation, and secondary controls should still
be reachable by keyboard. Review the diff for useful details that may have
disappeared. The [copy-pass study](../benchmarks/reports/ui-clarity/copy-pass-study/report.md)
found that both editing approaches missed one such detail.
