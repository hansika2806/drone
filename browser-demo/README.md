# Skyward browser demo

This folder is a static, JavaScript-only walkthrough that keeps the project's existing palette, fonts, sidebar, cards and page navigation. It is separate from the FastAPI application; it does not replace the Python prototype.

## What it actually does

- Loads the project's authored `night_watch.json`, `rules.json` and `site_map.json` snapshots from `data/` in this folder.
- Replays the scenario records in the browser and computes run-scoped events and alerts from the configured rules. The inputs are the authored fixture, so the outputs are fixture-rule examples, not visual detections or real-flight alarms.
- Keeps fixture runs and a small action journal in browser `localStorage`. Run switching, All current runs, frame search, evidence links, zone counts and deterministic analyst questions all derive from those records.
- Lets a user select JPG/PNG files and index their filename, dimensions, size and file modification time. Browser object URLs display the actual selected pixels locally. They are not uploaded; no detector, telemetry or location analysis is run on them. The file modification time is not treated as camera capture time.
- Computes class-aware, one-to-one IoU metrics when a compatible prediction-and-annotation JSON file is loaded. The built-in arithmetic example is labeled illustrative and is not a model evaluation; this lightweight evaluator does not apply VisDrone ignored-region handling or the project's class aliases.
- Exports the selected run as JSON for inspection.

It does **not** run YOLOS, SmolVLM, Python, FastAPI, SQLite, LangChain, an LLM, GPS, a live camera or a drone connection. The UI artwork and vector map are illustrative. A missing detection row is not evidence that an object is absent.

## Run locally

From the repository root in PowerShell:

```powershell
py -m http.server 4173 --directory browser-demo
```

Open `http://127.0.0.1:4173`. Serve the directory over HTTP because the browser loads the JSON configuration with `fetch`; opening `index.html` directly as a `file://` URL will block those reads in many browsers.

## Render Static Site (free static hosting)

Create a **Static Site** from the repository. Render currently lists static sites as free; they still count against the workspace's included bandwidth and pipeline usage ([free deployment details](https://render.com/docs/free), [static-site docs](https://render.com/docs/static-sites)).

- Root Directory: `browser-demo`
- Build Command: leave blank
- Publish Directory: `.`

No Python service or paid model runtime is used by this demo. Browser `localStorage` belongs to each visitor's browser and is not shared with you or other reviewers. Imported image files stay on the visitor's device and disappear from the demo session when that tab closes.

## Keeping the bundled inputs in sync

The JSON files here are deployable copies of `data/scenarios/night_watch.json`, `data/config/rules.json` and `data/config/site_map.json`. If those project sources change, update the corresponding files in this folder before deploying. `style.css` is a copy of the existing application stylesheet so the static site can retain its visual identity without a backend asset route.

From the repository root, synchronize those source files and shared visual assets with:

```powershell
.\scripts\sync_browser_demo.ps1
```

The arithmetic-only evaluation input lives at `browser-demo/data/iou_example.json` and is intentionally independent of model or dataset results.
