# Drone Security Analyst

A local, evidence-first prototype for processing ordered drone imagery, an authored text scenario, and an optional explicitly simulated telemetry profile aligned to image replay samples. Each analysis run gets its own SQLite run ID. The interface displays model candidates beside dataset annotations and preserves source frame, telemetry provenance, model, confidence, boxes, and latency for inspection.

The UI keeps the existing warm-paper, forest-green, orange, and pixel-accent style while moving work into Overview, Replay, Frame index, Alert log, Evaluation, Ask analyst, and Run history pages. Counts are scoped to the selected run; “All saved runs” is explicitly cumulative. The house/drone artwork is labeled as interface illustration and is not represented as evidence.

## Run locally

From the project root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements-vision.txt
uvicorn drone_security.api:app --app-dir src --reload
```

Open `http://127.0.0.1:8000`. The run selector is loaded from SQLite. Select a text run or an image run to scope the dashboard; choose “All saved runs” to see a clearly labeled cumulative view.

### Precomputed assignment demo

To show a completed example without waiting for CPU inference, open a separate PowerShell window and run `scripts/run_precomputed_demo.ps1`. It starts the app at `http://127.0.0.1:8001` against `tmp/precomputed_demo/drone_security_demo.sqlite3`, an isolated database with a 9-record text scenario and a completed 62-frame image replay. The image run is real local inference on JPGs; its numeric telemetry profile is simulated and its measured F1 is weak (0.166). Both runs were generated before recording. This script does not overwrite `data/drone_security.sqlite3`.

The installed project environment in this workspace now includes `langchain-core`. It is also listed in `requirements.txt`. No Hugging Face token is configured or required for the public model repositories used here. Public weights are loaded locally and may be fetched by Transformers on first use if absent from its cache.

## Image data and replay path

The local `VisDrone2019-VID-val` dataset is a set of numbered JPGs under `sequences/` with annotation text files under `annotations/`. It is not an MP4 and is not a live camera stream. The Replay page lists sequence names and counts from the local archive. Selecting a sequence only previews the first available JPG. Pressing **Analyze sampled frames** sends the selected sampling settings to the API, creates an image run, and switches every run-scoped page to that run.

After submission, the Replay page shows the returned run ID and sampled-frame count. If the API creates a run but cannot start its worker, the error includes that run ID and the saved failed run is selected when it is visible to the connected database. The connection indicator reports the API/UI build match and whether the API uses the project-default SQLite file or a `DRONE_SECURITY_DB_PATH` override; Run history shows the database target. If no run appears after a successful request, compare those indicators and restart the server from this checkout. A sequence preview alone does not create a run.

For a selected sequence, the backend sorts the available source-frame indices, takes every `frame_step`-th available index (default 30, adjustable on the Replay page), and appends the last available index if it was not already selected. The operator can also set the detector confidence cutoff from 0.10 to 0.90. Both settings are saved in run metadata so later evaluation can be traced to the actual configuration. Each sample is opened as an image and passed through this path:

1. `VisDroneArchive` reads the source JPG and the annotation rows for its source frame.
2. YOLOS-Tiny runs on CPU; a small greedy centroid tracker connects nearby supported detections.
3. Dataset labels are persisted separately from predictions. They do not drive the detector, tracker, rules, or alerts.
4. The shared pipeline writes the frame, object rows, optional annotation rows, review flags, and any zone-qualified events/alerts to SQLite. Source sequence, source frame, sample index, image dimensions, model name, and detector latency are stored with the frame. The JSONL journal records processing events.
5. SmolVLM-256M captioning is an explicit opt-in on the Replay page because the measured CPU cost is high. When enabled, its caption is stored as a separate candidate with its own latency and review status; it does not overwrite detector output or trigger alerts. When disabled, replay still indexes detector candidates and annotations without loading the caption model.
6. The Evaluation page compares stored predicted and annotation boxes using class-aware, one-to-one matching at IoU 0.5. The output is scoped to one image run.

Replay can also attach the **Night-watch numeric telemetry profile**. The profile is loaded from `data/scenarios/night_watch.json` and uses only its authored battery and altitude values. It discards GPS, zones and entities, maps the source samples across normalized replay sample order using hold semantics, and saves the profile ID and source sample on each indexed frame. The page and resulting alerts label this data as simulated. This demonstrates a common frame/telemetry processing timeline, but it is not sensor data and is not synchronized to the VisDrone capture clock. Any resulting battery alert is a simulated rule-path check, not evidence of a real flight condition. The profile can be disabled for an image-only replay.

Frame descriptions are generated from stored model outputs: candidate labels/counts, box count, mean confidence when available, threshold and source-frame index. Zero candidates at the configured cutoff are not phrased as an empty scene. Overview recommendations and the analyst's review intent link to stored alert/candidate frames and abstain when those rows are unavailable; they do not make property-specific recommendations without location evidence.

The configured models are `hustvl/yolos-tiny` and `HuggingFaceTB/SmolVLM-256M-Instruct`. They run on CPU and PyTorch CPU threads are capped at four. All seven local validation sequences were evaluated with confidence 0.35, frame step 3, and ignore-region-aware class matching: 956 samples from 2,846 source JPGs. Pooled class-aware IoU 0.5 results were TP 10,733, FP 28,939, FN 27,708, precision 0.271, recall 0.279 and F1 0.275; class-agnostic F1 was 0.348 and is only a localization diagnostic. Per-sequence F1 was 0.450, 0.259, 0.401, 0.161, 0.078, 0.166, and 0.317, showing substantial scene-level variation. Across all runs, 42,764 raw candidates included 3,092 candidates excluded for overlap with ignored annotations, leaving 39,672 scored candidates against 38,441 valid boxes. Evaluation uses fixed coarse aliases: VisDrone pedestrian/person -> `person`, car/van/truck remain separate, and bicycle/tricycle/awning tricycle/bus/motorcycle -> `vehicle`; YOLOS bus/motorcycle/bicycle predictions also map to `vehicle`. This does not establish fine-grained vehicle-class accuracy. These results remain weak and are not an operational-accuracy claim. Raw per-sequence JSON and the pooled count-based summary are linked below.

An earlier captions-enabled replay took 751.05 s overall for 13 frames and produced three low-information captions. That run's per-call caption timer included first-use model loading, so it is not a steady-state caption-generation measurement. Captioning remains off by default while load and generation timings are now measured separately. Reproduce one per-sequence evaluation with:

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_visdrone_run.py --sequence uav0000117_02622_v --frame-step 3 --confidence 0.35 --output docs\evidence\visdrone_uav0000117_02622_v_step3.json
```

Pool the seven per-sequence results for the current all-sequence summary:

```powershell
$runs = Get-ChildItem docs\evidence -Filter 'visdrone_uav*_step3.json' | ForEach-Object { $_.FullName }
.\.venv\Scripts\python.exe scripts\aggregate_visdrone_evaluations.py $runs --output docs\evidence\visdrone_all_sequence_summary.json
```

Each evaluation uses a temporary SQLite database; its returned run ID is retained in the JSON and the temporary database is removed after the run. Add `--enable-caption` only when a slow caption run is specifically needed.

An optional model-comparison experiment is recorded in [`docs/evidence/visdrone_model_comparison_results.json`](docs/evidence/visdrone_model_comparison_results.json). It uses the predeclared 61-frame list in [`visdrone_model_comparison_holdout.json`](docs/evidence/visdrone_model_comparison_holdout.json), pinned public checkpoint revision, same class mapping, same ignore-region-aware evaluator, and the same confidence/IoU thresholds for YOLOS-Tiny and `mshamrai/yolov8n-visdrone`. On this one-sequence frame-disjoint slice, F1 was 0.170 vs 0.664 and mean detector time was 1,204 vs 392 ms/frame. This checkpoint result is promising but not an untouched independent validation: that sequence appeared in the earlier evaluation and its training split has not been independently established. The app default remains YOLOS-Tiny until a sequence-level holdout and provenance review support changing it. Reproduce the optional comparison after installing `requirements-model-comparison.txt` with `scripts/compare_visdrone_models.py`.

VisDrone has no Orchard House map, drone GPS, altitude, battery feed, or capture clock. The replay timestamp is generated from replay start plus the configured presentation interval to preserve frame order; it is not the source capture time. Without the optional profile, telemetry remains empty. With it, only visibly labeled simulated battery/altitude values are attached; location remains unknown. Unlocated image detections are not converted into property entries or zone-specific events/alerts.

## Text scenario

The text scenario is an authored fixture at `data/scenarios/night_watch.json`, not camera inference. Its records, configured zones, timestamps, and telemetry are loaded at runtime. Each time it is started it creates a new run and streams records through the parser, stateful context rules, storage, and audit pipeline. The configurable thresholds are in `data/config/rules.json`. The UI labels this mode as simulated input, and its alerts demonstrate deterministic rule behavior only.

## Evidence analyst

The query interface uses LangChain `StructuredTool` wrappers around bounded SQLite queries for text search, time/zone frame filtering, object search, event search, alert search, entry counts, summaries, object counts, and candidate-frame ranking for manual review. A deterministic intent router chooses the tool; it does not invoke an LLM. Results are scoped to the selected run, cite stored frame IDs, and abstain when no matching row exists. Follow-up context is keyed by browser conversation and run. The page reports the actual LangChain/fallback state, selected-run scope, tool name, and supporting records. Object counts are database row counts across frames, not unique tracked identities. The Overview also shows a one-sentence run summary and a review cue linked to stored alert/candidate evidence. Image summaries retain the no-location/no-synchronized-telemetry limit and identify any sample-aligned simulated profile. If LangChain is absent, the API exposes that state and uses the same explicit direct-query fallback; install from `requirements.txt` to use the StructuredTools.

Property entry counts and contextual events require a known zone on both the frame and event. An image-only detection without a mapped zone remains a detection record and is not counted as an entry.

## AI-assisted development

Codex was used as an AI-assisted coding tool for codebase and assignment review, implementation support, test-case drafting, and documentation. The earlier planning/review work also used Claude to analyze the assignment and discuss implementation gaps. Generated prose or code was not treated as proof of model quality. At runtime, the prototype uses the configured local vision models and bounded LangChain database tools. It does not call Codex, Claude, a hosted LLM, or another generative service.

## Persistence and migration

The database is `data/drone_security.sqlite3`; the audit journal is `data/sessions/demo.jsonl`. Both persist across application restarts. On startup, old frame rows without run IDs are grouped into `legacy-text` or `legacy-image`. This migration preserves rows and explicitly marks original run boundaries as unknown; it cannot reconstruct those boundaries or attach ambiguous historical summaries/audit rows to a specific replay. Newly started work is stored under a distinct run ID.

## QA and performance claims

Current checks on 03 Dec 2026: all **32 Python tests** pass; JavaScript syntax and Python compilation pass. A browser walkthrough on build `timeline-telemetry-13` previously checked run switching, a step-15 image replay, overlays, object/time search, selected-run evaluation, and analyst count/follow-up/abstention. A longer isolated API acceptance run checked the same backend endpoints on 62 image frames plus a 9-frame text run; the resulting evidence and resources are in [`docs/evidence/larger_interactive_replay_20261203.json`](docs/evidence/larger_interactive_replay_20261203.json). The latest 62-frame run was not opened in a fresh visual browser walkthrough because the computer-use connector was unavailable. All test data used an isolated SQLite file; the project database was not changed.

The current detector evaluation sampled **956 of 2,846 source JPGs** (every third available index plus each sequence's final frame) across all seven local VisDrone validation sequences. At YOLOS-Tiny confidence 0.35, class-aware one-to-one matching at IoU 0.5 gave TP 10,733, FP 28,939, FN 27,708, precision 0.271, recall 0.279, and F1 **0.275**. Per-sequence F1 ranged from 0.078 to 0.450. This broader measurement confirms that the current detector is not reliable enough for operational claims. Class-agnostic F1 was 0.348 and is only a localization diagnostic. The same-sample confidence-floor sweep peaked at 0.282 for both 0.45 and 0.55; this is calibration on the same frames, not independent validation. The raw per-sequence runs and pooled counts are linked below. See [`docs/QA_REPORT.md`](docs/QA_REPORT.md) for the scope and remaining acceptance work.

The isolated two-frame API-handler run measured process RSS from 73 MB before replay to a sampled peak of 485 MB while loading/running the detector. This is a small CPU smoke measurement, not a stress test or a complete target-machine memory profile. The synthetic index benchmark measures only SQLite inserts and indexed zone queries; it is not end-to-end inference throughput.

The 62-frame cold-start API replay measured 487.7 MB peak server-process-tree RSS (83.8 MB baseline), 2,143 ms mean detector time per frame, and 156 seconds total at a configured one-second interval. This workload does not meet a one-second processing cadence and is not a stress test. The earlier owner-reported two-frame F1 near 0.41 is not reproduced or directly comparable to the seven-sequence evaluation above.

An evaluation-only paired comparison scored the optional `mshamrai/yolov8n-visdrone` checkpoint on 955 of the same source frames as YOLOS-Tiny across all seven sequences: F1 0.541 vs 0.275, using the same evaluator and fixed coarse class mapping. The model still missed 21,376 annotation boxes, and its training split relative to the validation frames is not established. Its six-sequence CPU pass averaged 342 ms per frame and peaked at 601 MB sampled process RSS. The app default remains YOLOS; this stronger result is not independent validation or a field-accuracy claim. Results and caveats are in [`docs/QA_REPORT.md`](docs/QA_REPORT.md). The comparison uses optional Ultralytics; check the [model card](https://huggingface.co/mshamrai/yolov8n-visdrone) and [Ultralytics licensing documentation](https://docs.ultralytics.com/) before redistributing it.

## Scope

This prototype replays local recorded image frames and an authored scenario. It does not connect to RTSP/live camera, read real drone telemetry, fly a vehicle, identify people, or assert a person’s intent. Dataset annotations are evaluation labels, not inference. Current CPU vision output is a candidate for review, not a verified fact.

The local VisDrone archive is excluded from Git. The project's code license does not grant permission to redistribute the images or labels; check the dataset terms before sharing them.

## Project documents

- JavaScript-only Render Static Site walkthrough: [`browser-demo/README.md`](browser-demo/README.md) and [`browser-demo/index.html`](browser-demo/index.html). It loads bundled project fixture/config JSON and clearly labels its limits; it does not run the vision models or replace the FastAPI application.

- Assignment alignment and current status: [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md)
- Feature contract: [`docs/FEATURE_SPEC.md`](docs/FEATURE_SPEC.md)
- Data flow and run schema: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- QA scope/status: [`docs/QA_REPORT.md`](docs/QA_REPORT.md)
- Synthetic index benchmark: [`docs/INDEX_BENCHMARK.md`](docs/INDEX_BENCHMARK.md)
- Demo recording outline: [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md)
- Assignment submission report (editable source): [`docs/ASSIGNMENT_SUBMISSION_REPORT.md`](docs/ASSIGNMENT_SUBMISSION_REPORT.md)
- Assignment submission report PDF draft: [`output/pdf/FlytBase_Drone_Security_Assignment_Report_DRAFT.pdf`](output/pdf/FlytBase_Drone_Security_Assignment_Report_DRAFT.pdf)
- Install report PDF dependencies with `.\.venv\Scripts\python.exe -m pip install -r requirements-report.txt`
- Rebuild the PDF with `.\.venv\Scripts\python.exe scripts\build_assignment_submission_report.py`
- Implementation report draft: [`docs/FINAL_REPORT_DRAFT.md`](docs/FINAL_REPORT_DRAFT.md) and [rendered PDF draft](output/pdf/FlytBase_Drone_Security_Implementation_Report_DRAFT.pdf)
- Isolated handler smoke result: [`api_handler_smoke.json`](docs/evidence/api_handler_smoke.json) (temporary database, direct Python route calls)
- Pooled seven-sequence metrics: [`visdrone_all_sequence_summary.json`](docs/evidence/visdrone_all_sequence_summary.json)
- Same-sample aerial-model comparison: [`visdrone_model_comparison_results.json`](docs/evidence/visdrone_model_comparison_results.json)
- Predeclared model comparison frames: [`visdrone_model_comparison_holdout.json`](docs/evidence/visdrone_model_comparison_holdout.json)
- Larger API acceptance and resource run: [`larger_interactive_replay_20261203.json`](docs/evidence/larger_interactive_replay_20261203.json)
- Raw per-sequence evaluations: [`uav0000086_00000_v`](docs/evidence/visdrone_uav0000086_00000_v_step3.json), [`uav0000117_02622_v`](docs/evidence/visdrone_uav0000117_02622_v_step3.json), [`uav0000137_00458_v`](docs/evidence/visdrone_uav0000137_00458_v_step3.json), [`uav0000182_00000_v`](docs/evidence/visdrone_uav0000182_00000_v_step3.json), [`uav0000268_05773_v`](docs/evidence/visdrone_uav0000268_05773_v_step3.json), [`uav0000305_00000_v`](docs/evidence/visdrone_uav0000305_00000_v_step3.json), [`uav0000339_00001_v`](docs/evidence/visdrone_uav0000339_00001_v_step3.json)
- Earlier two-sequence pilot: [`visdrone_two_sequence_summary.json`](docs/evidence/visdrone_two_sequence_summary.json)
- Evaluation pooling script: [`scripts/aggregate_visdrone_evaluations.py`](scripts/aggregate_visdrone_evaluations.py)
- PDF build script: [`scripts/create_assignment_report.py`](scripts/create_assignment_report.py)
- Third-party code attribution: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)
