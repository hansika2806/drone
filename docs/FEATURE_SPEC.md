# Feature specification

## Objective

Provide a local workflow for ingesting timestamped text fixtures and ordered drone-image frames, preserving their provenance, applying contextual rules only when the required context exists, and letting an operator search and inspect the resulting evidence.

## Assignment requirements mapped to this prototype

| Requirement | Implementation | Evidence shown in product |
|---|---|---|
| Accept sequential scenario/video observations | `ScenarioRunner` streams records from configured JSON; `VideoReplayRunner` reads sorted JPG source indices | Replay controls, run history, source frame and sample index on each frame |
| Perform AI-assisted analysis | YOLOS-Tiny CPU object candidates, centroid track linking, SmolVLM-256M selected-frame captions | Model IDs, load state, candidate boxes/confidence, per-frame latency, caption status |
| Preserve context and raise rules-based alerts | Stateful context rules use scenario zone and telemetry; unlocated image detections are excluded from property events | Alert row links to stored frame and is scoped to a run |
| Index and retrieve evidence | SQLite frame/object/event/alert/summary tables and FTS5/SQL search | Search page, selected run filter, frame detail and source link |
| Answer operator questions | LangChain `StructuredTool` wrappers selected by a deterministic intent router | Analyst shows tool name, execution mode, response and evidence records |
| Summarize a selected run | Deterministic sentence and review cue computed from the run's SQLite counts and labels | Overview reports run-scoped indexed frames, candidate/entity rows, events/alerts, and source limitations |
| Evaluate model performance | Run-scoped class-aware and class-agnostic one-to-one matching at IoU 0.5; exclude predictions covered by official ignored annotations | Precision, recall, F1, TP/FP/FN, ignored prediction count and class table |
| Show scalable run history and audit | Per-run SQLite metadata, frame provenance and JSONL event journal | Run history page and append-only audit view |
| Provide documentation and demo materials | README, implementation status, feature specification, architecture, QA status, demo outline | Project `docs/` directory |

## Source modes

### Text scenario

The configured JSON scenario is an authored deterministic fixture. It contains timestamps, telemetry, zones and text entities. The page labels its input as simulated. Each start makes a new run. These outputs prove the parser/rule path, not visual recognition.

### Dataset image replay

The local VisDrone validation dataset contains numbered JPG files and annotation records, not a video stream. The application lists available sequences from the archive. For a selected sequence it sorts available frame indices, selects every `frame_step`-th available index (default 30, adjustable from 1 to 300), and adds the last index when needed. The operator can set the detector confidence cutoff (0.10–0.90, default 0.35). Both values are stored in run metadata and shown in provenance; changing the cutoff is not described as model improvement without evaluation. The backend runs the selected JPGs sequentially.

Predicted objects, valid dataset annotations, and ignored/unscored annotations are stored separately. Annotations are never used to generate model detections, events, or alerts. Replay time is generated from the replay start and presentation interval; the app does not claim it is the original capture timestamp. By default, source GPS, battery, altitude, and property zone are unavailable. An optional telemetry profile derives numeric battery/altitude values from the configured authored scenario, strips its GPS, zones, and entities, then holds samples across normalized replay progress. The UI and each saved run label it as simulated and explicitly state that it is not synchronized to the VisDrone capture clock. Captioning is an explicit per-run opt-in, recorded in run metadata; when off, the caption model is not loaded or called.

Each frame description summarizes the detector's stored candidate labels, box count, mean confidence when present, configured cutoff and exact source-frame index. A zero-result description says that the model returned no candidates at the cutoff; it does not claim the scene is empty. The detector's quality remains weak on the current measured sample, so candidate language is retained throughout the UI. The replay timeline links that row to its telemetry profile sample and any rule alert by frame ID and generated replay timestamp.

## Evidence and safety rules

- Every new frame belongs to a run and records source mode, source reference, source frame number, sample position, dimensions, detector latency where applicable, and telemetry source/sample index when an explicit profile is attached.
- Captions are stored separately from detector descriptions and receive a review state (`low_information`, `conflict`, or `unreviewed`). None means verified.
- A detection with no mapped property zone cannot create an appeared/re-entry/movement event or a property-entry count. Optional simulated numeric telemetry can exercise telemetry-only rules, but it cannot place detections on the property map or support real-flight claims.
- Rules, not captions, create alerts. A caption claiming a location, motion over time, smoke, or fire can be flagged for review; it does not fire a rule.
- Analyst responses come from bounded stored queries. Empty results are reported as unavailable evidence. Tool and run are returned with each response.
- Legacy rows are grouped by source mode on migration, marked with unknown original run boundaries, and preserved. No destructive reset or fabricated run segmentation is performed.

## Laptop operating constraints

YOLOS-Tiny and SmolVLM-256M run on CPU. PyTorch threads are capped at four. Captioning is disabled by default because the earlier captions-enabled pilot took 751 seconds overall; its per-call timer included first-use model loading and is not a steady-state generation measurement. The current replay instruments model-load and caption-generation time separately. The analyst does not load a second language model. The detector has weak measured pilot results; see [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md). Per-run measurements are shown without an accuracy claim beyond the measured sampled records.

## Explicit non-goals

There is no live camera or RTSP ingestion, real drone SDK/flight control, real telemetry adapter, person identity recognition, intent inference, hosted model service, or operational property alarm guarantee. A live integration requires a compatible camera/SDK and synchronized telemetry.
