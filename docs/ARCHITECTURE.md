# Architecture and evidence flow

```mermaid
flowchart LR
  subgraph Inputs
    S[Configured scenario JSON]
    V[VisDrone sequence JPGs]
    G[VisDrone annotation records]
  end
  S --> P[Text parser]
  V --> I[Sorted source-index sampler]
  I --> D[YOLOS-Tiny CPU detector]
  D --> T[Greedy centroid tracker]
  D --> K{Key frame?}
  K -->|yes| C[SmolVLM-256M CPU caption]
  K -->|no| R[Detector summary]
  P --> N[Shared pipeline]
  T --> N
  C --> N
  R --> N
  G -. match same source index .-> GT[Separate ground-truth rows]
  N --> Z[Zone-aware context rules]
  Z --> A[Events and configured alerts]
  N --> DB[(SQLite · run/frame/object/summary)]
  A --> DB
  N --> J[JSONL audit journal]
  DB --> Q[Intent router + LangChain StructuredTools]
  Q --> DB
  DB --> UI[Multi-page local dashboard]
  DB --> E[IoU evaluation]
  GT --> E
```

## Run and frame identity

Each new scenario or image replay creates a `runs` row with a unique run ID, mode, source name, status, expected/processed counts, and JSON metadata. New frame rows store the run ID plus source/sample information. The UI's run selector scopes counts, frame pages, alerts, search, evaluation, and analyst queries. “All saved runs” is an explicit cumulative scope.

On startup, rows created before run IDs existed are grouped under stable `legacy-text` or `legacy-image` IDs, with metadata declaring that original boundaries are unknown. Historical frame records stay in place; unknown summaries and audit events are not guessed into runs.

## Image framing and indexing

The input is an ordered collection of source JPGs. `VisDroneArchive.frame_indices()` scans/sorts available seven-digit frame names. Replay uses `all_frames[::frame_step]` and appends the final available index if it was skipped. The operator selects `frame_step` (default 30), the YOLOS confidence threshold (default 0.35), whether to enable captioning, and whether to attach the numeric simulated telemetry profile; settings and profile source are persisted in run metadata. Captioning is off by default because an earlier 13-frame captions-enabled run took 751.05 seconds overall and produced three low-information captions; its 228.33 seconds/call included lazy model initialization and is not a steady-state generation measurement. The current runner times model load and generation separately. The selected image is decoded to RGB and sent to the detector. The source index is mapped to valid and ignored annotation rows by exact frame number. Replay timestamps are generated as `replay_start + (sample_position - 1) * interval_seconds`; they preserve ordering and are not original camera capture times.

The optional profile in `telemetry_profiles.py` extracts only numeric battery and altitude fields from the authored JSON scenario. It maps the nine source measurements onto normalized sample progress using hold semantics; it does not interpolate. The selected measurement index and profile ID are stored on the same frame row as sample/source index and replay timestamp. Zone, latitude, longitude, and scenario entities are discarded. Thus the low-battery rule can be exercised in the integrated processing path, but the output is marked simulated and cannot be read as a measured flight condition.

Bounding boxes are persisted as pixel `x, y, width, height` coordinates along with the source image dimensions. The Frame index converts them to overlay percentages for display. Detector candidates, valid VisDrone ground truth, and ignored/non-scored annotations have separate storage tables and visual styles. Evaluation performs class-aware greedy one-to-one IoU matching at threshold 0.5; unmatched predictions with at least 0.5 of their area covered by an ignored region are omitted from FP. A separate class-agnostic matching result is shown as a localization diagnostic.

## Context and alert boundaries

Text scenario entities carry configured zones and simulated telemetry, so the context rules can evaluate their sequence. Image detections have no known property zone. Rules skip unlocated entities before entry, movement, dwell, or zone-specific alert logic; the API's event/count queries also require both frame and event zone. A telemetry profile may trigger telemetry-only rules such as the low-battery threshold; the alert row carries the profile provenance and remains separate from a visual candidate. Captions do not create alerts.

## Analyst design

`EvidenceQueryAgent` parses the user's bounded query intent and selects one of the defined tools in `langchain_tools.py`: frame search/filter, object search, event search, alert search, zone-qualified entry count, summary list, object counts, or ranked candidate-frame search for cautious manual review. With `langchain-core` installed, the tool call runs via a `StructuredTool`; the router itself is deterministic and no LLM is invoked. The tool returns persisted rows, and the answer is constructed from those rows. Missing evidence produces an explicit no-result answer. Recommendation intent prioritizes saved alerts and otherwise ranks frames by candidate count and mean model confidence; it directs manual review and never infers an operational action. Conversation follow-up fields are stored by browser conversation ID and run ID.

The Overview's one-sentence run summary is produced by `run_summary.py` from run-scoped SQLite counts and labels. It names frame-level candidates as rows rather than unique identities, labels scenario data as simulated, and states that the VisDrone image source has no mapped property zone or capture-synchronized telemetry. Its recommendation links to a stored candidate or alert frame and states when an alert came from simulated telemetry; it does not infer a threat or property action.

## Storage and UI

SQLite stores run metadata, frame rows, predictions, annotations, flags, events, alerts, summaries, and analyst context. FTS5 indexes searchable frame text; SQL fallback remains available when FTS5 is absent. Image bytes are not copied into SQLite; a validated API route serves JPG bytes from the local extracted directory or ZIP archive. JSONL audit entries include run IDs for new work.

The HTML dashboard keeps the existing design language and uses separate client-side pages. UI observations, counts, alerts, model state, sequence options, run metadata, labels, and audit rows are fetched from the API. Static text is limited to product instructions, interface illustration, and known pipeline/model configuration; it is not presented as dataset output.

## Main modules

| Module | Responsibility |
|---|---|
| `api.py` | FastAPI endpoints, run scope, replay controls, image serving, evaluation, analyst query |
| `pipeline.py` | Shared record validation, parsing, rule invocation, SQLite persistence, summaries and audit |
| `video_replay.py` | Ordered frame sampling, CPU model orchestration, progress and run lifecycle |
| `visdrone.py` | Local archive indexing, JPG reads and annotation parsing |
| `perception.py` | YOLOS-Tiny candidates, centroid tracking, SmolVLM candidate caption and review flags |
| `rules.py` | Stateful scenario context, zone-qualified events and deterministic alerts |
| `storage.py` | SQLite schema/migrations, FTS search, run scoping, evidence queries and box metrics |
| `langchain_tools.py` | Bounded structured database query tools |
| `agent.py` | Deterministic query intent routing, evidence answer construction, follow-up context |
| `static/` | Multi-page UI views, rendering and API calls |
