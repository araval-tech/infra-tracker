# web: Infra Project Tracker page

One self-contained page, `web/dist/tracker.html`, with three hash-routed views: Overview (`#/`),
Project (`#/p/<slug>`) and Tenders (`#/tenders`). It uses vanilla JS and inline SVG charts, with no build step and no npm
dependencies. Its only external request is the Barlow font from Google Fonts, which falls back to system fonts.
All data is embedded inline, so the file can be opened directly or hosted as is. The embedded copy is always
built in public mode (`export.public_bundle`): no project matching internals, LLM usage, archive paths or raw
source-probe text; `public/data/*.json` keep full detail. See [DATA_CONTRACT.md](DATA_CONTRACT.md).

## Export (builds the JSON and the page)

```bash
uv run tracker export                                   # same as below
uv run python -m infra_tracker.export --out web/public/data
#   -> web/public/data/{index.json, tenders.json, projects/<slug>.json}
#   -> web/dist/tracker.html   (web/template.html with the data injected)

uv run python -m infra_tracker.export --check           # validate an existing export's shape
uv run python -m infra_tracker.export --no-html --out /tmp/x   # JSON only
uv run python -m infra_tracker.export --db path/to/other.db    # read another SQLite file
```

The exporter opens `data/tracker.db` read-only and works on an in-memory copy. If the backend's link step has
not run yet, it runs that step on the copy and marks the output `linking.mode = "provisional"`. The JSON shape is
documented in [DATA_CONTRACT.md](DATA_CONTRACT.md).

## Develop

Edit `web/template.html`, then re-run the export to rebuild `dist/tracker.html`. To skip the export while
editing, serve `web/` and open the template itself, which reads `public/data/*.json` when no data is embedded:

```bash
python3 -m http.server -d web 8000    # then http://localhost:8000/template.html#/
```

## Files

```
template.html        page source: HTML, CSS tokens (light + dark), JS (router, charts, tables)
dist/tracker.html    built page (data inline)
public/data/         exported JSON contract
DATA_CONTRACT.md     the contract
screenshots/         {overview,project,tenders}-{desktop,phone}-{light,dark}.png
PRODUCT.md, .impeccable/   design-process notes (product brief, direction)
```
