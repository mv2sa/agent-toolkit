# Publishing Field Notes

Field Notes is the Toolkit's static research publication. Build with Python 3.11+
and a Git checkout containing the referenced commits (CI uses full history):

```bash
preview="$(mktemp -d)"
python3 site/build.py "$preview/agent-toolkit"
python3 -m http.server --bind 127.0.0.1 --directory "$preview" 8000
```

Open `http://localhost:8000/agent-toolkit/`. Each build takes a new or empty
output directory to avoid shipping stale pages or unrelated files.

1. Add `site/studies/<stable-slug>.toml` using an existing study as an example.
   Its filename determines the permanent URL. Give it a unique note number,
   publication and trial dates, a question, topic, finding, limitations and the
   decision the evidence informed. The latest publication is featured; the
   lowest note number leads when two studies are published on the same day.
2. Pin a **full public commit SHA** containing the report, summary JSON and
   evaluation script. Read their provenance notes. Where the format is new,
   add a small adapter in `site/evidence.py` that returns named metrics, figures
   and model IDs. Reference metric names in the finding or caption with
   `{placeholders}`. Figures render as accessible tables with directly labeled
   bars; use `Passes / trials` for a proportion on a zero-to-one scale.
3. Run `python3 -m unittest discover -s tests -p test_field_notes.py` and build
   the preview. Check each claim against the pinned report; review the study
   and its index entry at desktop and phone widths. The builder checks internal
   links and fragments, including the GitHub Pages `/agent-toolkit/` prefix.
4. The Pages workflow builds pull requests read-only. With Pages configured
   for **GitHub Actions**, a merged publication change builds and deploys only
   the generated HTML and CSS from `main`. `workflow_dispatch` on `main` can
   redeploy. To roll back, revert the publication change and redeploy.
