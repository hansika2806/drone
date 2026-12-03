# Skyward browser demo

This directory contains the standalone, static browser demo. It preserves the Skyward palette, fonts, sidebar, cards, and page navigation. It does not include the Python backend.

## What it does

- Loads the authored scenario, rule thresholds, illustrative site map, and IoU arithmetic example from the bundled `data/` files.
- Replays the authored scenario in browser JavaScript. Counts, fixture alerts, zone activity, evidence search, and analyst answers are derived from those records and configured rules.
- Lets you select JPG/PNG files to view actual pixels and index filenames, dimensions, file size, and modification time. Images remain in the browser and are not uploaded.
- Computes class-aware, one-to-one IoU metrics from an imported predictions-and-annotations JSON file.

This demo does **not** run YOLOS, SmolVLM, Python, FastAPI, SQLite, LangChain, an LLM, GPS, a live camera, or a drone. Built-in alerts are authored fixture-rule outputs, not visual detections. Imported images receive no detections or alerts. The map and math example are illustrative. The lightweight evaluator does not implement the project's VisDrone ignored-region handling or class aliases.

## Run locally

From this directory:

```powershell
py -m http.server 4173
```

Open `http://127.0.0.1:4173`. If this directory remains nested in the full Flytbase project, run from the project root with:

```powershell
py -m http.server 4173 --directory browser-demo
```

Use an HTTP server because the page loads JSON using `fetch`.

## Deploy to Vercel

For a repository containing these files at its root, choose **Other** as the Framework Preset, leave Root Directory and Build Command blank, and set Output Directory to `.`. If this directory is still nested in the full project, set Root Directory to `browser-demo` instead.

Vercel lists Hobby as free for personal, non-commercial use. Check its current [Hobby plan terms](https://vercel.com/docs/plans/hobby) and [build settings](https://vercel.com/docs/builds).

## Data and updates

Files in `data/` are transparent bundled snapshots copied from the full project's configuration, not a backend connection. Update those JSON files directly when changing the standalone demo. The static repository intentionally contains no dataset archive or model weights.
