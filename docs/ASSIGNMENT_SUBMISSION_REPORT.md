# Drone Security Analyst

## Assignment report · evidence-led prototype · 03 December 2026

> **Submission status — draft, not a claim of full completion.** The local prototype implements a frame-to-index workflow, an authored text-and-telemetry scenario, run-scoped search, evidence queries, and rule outputs. The work is not yet a complete assignment submission: the required narrated screen recordings do not exist, the latest 62-frame run has not had a fresh visual browser walkthrough, perception quality is weak, and the analyst is a deterministic LangChain tool router rather than a conventional generative LangChain agent.

**Product:** Skyward · Drone Evidence
**Repository:** `hansika2806/flytbase` · checkpoint pushed earlier: `765e171062e12b34a862e7c07d0844e6ab047f0e`
**Evaluation date:** 03 December 2026 · local Windows CPU prototype

---

## 1. Executive summary

This project explores how a docked-drone security workflow could preserve and retrieve evidence from camera frames and telemetry. The prototype has two input paths that meet at a shared processing and storage layer:

- **Image replay:** actual ordered JPGs and annotation files from seven local VisDrone2019-VID-val sequences. A local detector produces candidate boxes; annotations are stored separately for evaluation.
- **Scenario replay:** a hand-authored JSON fixture containing timestamps, entities, zones, and simulated telemetry. Deterministic Python rules produce the example property alerts.

The interface is a multi-page local dashboard in the existing warm-paper, forest-green, yellow, and orange visual language. It exposes Overview, Replay, Zone map, Frame index, Alert log, Evaluation, Ask analyst, and Run history. Counts, saved runs, frame evidence, search results, evaluation, and rule output are loaded from the selected SQLite database through the API. The authored scenario, rule configuration, illustrative zone layout, and optional telemetry profile are intentionally configured inputs; they are not learned or discovered from the VisDrone images.

The strongest broad baseline measurement is **YOLOS-Tiny F1 0.275** on 956 sampled images from the seven local sequences, with class-aware one-to-one matching at IoU 0.5. This is not good enough to call the detections reliable. On a paired 955-image comparison, a VisDrone-tagged YOLOv8n checkpoint scored F1 0.541, but the checkpoint's training split relative to these validation frames is undocumented. That result is useful for model selection work; it is not independent validation or a field-accuracy claim. The default application model remains YOLOS-Tiny.

The implementation is useful as an inspectable prototype, but the assignment is **not 100% complete**. In particular, meaningful VLM captions are not established, source imagery has no capture-synchronized telemetry or property geometry, the analyst is not a full LLM agent, and the required voiced screen recordings remain to be made.

### At-a-glance evidence

| Evidence item | Measured / observed result | Scope and limitation |
|---|---:|---|
| Local source archive | 2,846 JPGs across 7 sequences | Local VisDrone subset; not an MP4 or live feed |
| YOLOS-Tiny baseline | F1 0.275 · P 0.271 · R 0.279 | 956 sampled frames; not field accuracy |
| Paired aerial-checkpoint result | F1 0.541 · P 0.693 · R 0.443 | Same 955 frames; training split not verified |
| Automated checks | 32 Python tests pass | Plus JS syntax and Python compilation checks |
| Longer CPU replay | 62 / 62 samples · 156 s · 2,143 ms mean detector time | One API-path run; does not keep to a 1 s cadence |
| Sampled process memory | 487.7 MB peak · 83.8 MB baseline | API server and descendants; one workload only |
| Assignment voiceover videos | Not recorded | Required submission item remains open |

---

## 2. Assignment requirements and status

The table below tracks the asks in the four-page **FlytBase AI Engineer Assignment**. The longer “Complete Guide” supplied separately is treated as study material and suggestions, not as an extra official requirement. The report paraphrases the assignment; it does not reproduce or attach the confidential assignment PDF.

| Assignment ask | What this project has | Honest status |
|---|---|---|
| Short feature spec: owner value and 2–3 key requirements | Section 3 defines the value and three testable requirements | Implemented as a project artifact |
| Architecture for telemetry, video, storage, and alerts; AI-assisted design | Section 4 and the architecture diagram; design iterated with AI assistance and checked against the code path | Implemented; input synchronization remains simulated/limited |
| Python prototype; simulated text frames and telemetry | `night_watch.json` flows through parser, state, rules, SQLite, and UI | Implemented as an authored deterministic fixture; not camera inference |
| Analyze visual content and log objects/events with context | Ordered JPG replay, YOLOS candidates, basic tracking, annotation comparison, frame provenance | Partial: candidate quality is weak and there is no site context in this dataset |
| AI-generated or AI-assisted component | AI coding assistance was used during implementation; local YOLOS and optional SmolVLM are runtime vision components | Implemented, but useful caption quality is not demonstrated |
| Frame-by-frame index, searchable by time/object | SQLite run/frame/object/annotation/event/alert tables, FTS5 and structured queries | Implemented and exercised |
| QA: truck record, midnight alert, changing inputs, emergency/safety cases | Automated tests and isolated API acceptance cover rules, sampling, search, follow-up, abstention, and telemetry boundaries | Implemented in part; latest 62-frame browser appearance is not freshly verified |
| Results with examples and references to videos | Real scenario strings, model metrics, frame/query examples are included below | Examples are included; video references cannot be supplied until recordings exist |
| Design artifacts, README, testing documentation | README, feature specification, architecture, QA report, evidence JSON, this report | Implemented locally |
| Voiceover screen recordings covering processing, context, recommendations, scalability, innovation | A recording run-of-show is prepared | **Not done; owner must record and provide real links** |
| Explain assumptions, tools, agent design, AI workflow, and future improvements | Sections 9–12 | Implemented in this draft, with limitations stated |
| Private repository and contributor access | Earlier checkpoint was pushed to the named GitHub repository | Current privacy setting and assignment contributor invitation are not verified here |
| Bonus: one-sentence video summary | Overview computes a deterministic, database-derived run summary and review cue | Partial bonus: not a temporal VLM/video summary |
| Bonus: follow-up questions | Conversation context is keyed by run and browser conversation | Implemented for bounded evidence queries; not generative free-form reasoning |

**Overall alignment:** core prototype requirements are substantially represented, but the submission and performance requirements are not fully satisfied. The highest risk areas are model quality/caption usefulness (25% category), contextual agent behavior and scalability (25% category), and mandatory voiceover evidence. No score or selection outcome is claimed.

---

## 3. Feature specification

### Value to a property owner

The intended value is to reduce manual review effort by turning a stream of drone observations into timestamped, searchable evidence and reviewable rule alerts. In this prototype, that value is demonstrated only for stored local frames and simulated records. The project does not make an operational security guarantee.

### Three key requirements

1. **Ingest with provenance.** Process ordered source frames or scenario records one at a time; persist run ID, source, frame/sample identity, timestamp basis, model output, and any telemetry provenance.
2. **Reason only with available context.** Apply configured rules to scenario telemetry and zones. Keep unlocated image detections as candidates; do not turn them into property-entry or zone alerts without location evidence.
3. **Retrieve and inspect evidence.** Search stored records by object, time, source frame, and selected run; show the rows used in an analyst response and abstain when there is no supporting row.

### Out of scope for this prototype

Live camera / RTSP ingestion, a drone SDK or flight control, real telemetry adapters, GPS-to-site calibration, person identification, reliable make/model recognition, and operational alarm decisions are not implemented.

---

## 4. Architecture and data flow

The two inputs are intentionally distinguishable. The scenario path tests context and rules deterministically. The image path tests real frame decoding and local inference but has no site telemetry. Both write provenance-bearing records to the same local evidence store.

```mermaid
flowchart LR
  S[Authored scenario JSON\ntext + simulated telemetry + zones] --> P[Parser and stateful rules]
  V[Ordered VisDrone JPG files] --> I[Sort and sample source indices]
  I --> D[YOLOS-Tiny CPU detector]
  D --> T[Basic centroid association]
  G[Annotation records] -. exact source-frame match .-> E[Evaluation only]
  D --> E
  P --> DB[(SQLite + FTS5)]
  T --> DB
  DB --> Q[Intent router + LangChain StructuredTools]
  Q --> DB
  DB --> UI[Multi-page local dashboard]
  DB --> A[Run-linked audit and summary]
  P --> R[Configured rule alerts]
  R --> DB
```

**Model and label separation matters:** detector candidates are predictions; dataset annotations are evaluation labels. Annotation rows do not create detections or alerts. Alert rules consume configured scenario context or the explicitly labelled simulated numeric profile; captions do not create alerts.

### Main code paths

| Area | Code / artifact | Responsibility |
|---|---|---|
| API and run scope | `src/drone_security/api.py` | Run creation, selected-run scope, replay and query endpoints |
| JPG replay | `src/drone_security/video_replay.py` | Source-index ordering/sampling, frame decode, model loop and progress |
| Perception | `src/drone_security/perception.py` | YOLOS-Tiny candidates, tracking, optional SmolVLM caption path |
| Scenario/context | `data/scenarios/night_watch.json`, `src/drone_security/rules.py` | Authored fixture records and deterministic stateful rules |
| Evidence index | `src/drone_security/storage.py` | SQLite schema, migration, FTS5, run-scoped evidence queries |
| Analyst tools | `src/drone_security/agent.py`, `src/drone_security/langchain_tools.py` | Intent routing and bounded query tools |
| Dashboard | `src/drone_security/static/` | Existing visual language, separate views, API-backed rendering |

---

## 5. What “video frames” means in this implementation

The local source is a set of numbered JPG files plus annotation records. It is **not** an MP4, a live feed, or a camera recording with an available capture clock. This is a reasonable way to exercise the assignment’s frame-by-frame pipeline using real aerial images, and the assignment also explicitly calls for simulated text frames. It does not prove MP4 decoding, real-time capture, or synchronized telemetry.

### Sampling and frame identity

For a selected sequence, the archive reader sorts available source-frame indices. A replay with step `N` selects every Nth available position and appends the last available frame if it was not already selected. The selected JPG is decoded, passed to the detector, and paired with annotation records for that exact source index. The saved frame keeps the source sequence/index and sample position, so an indexed result can be traced to its input.

Example from the isolated acceptance run: sequence `uav0000305_00000_v` contained **184 source JPGs**. At step **3**, the run sampled **62 frames**. The generated replay time represents processing order, not original capture time. The UI discloses that distinction.

### Frame-to-telemetry alignment

The optional image-run profile extracts numeric battery and altitude values from the authored scenario, removes its GPS, zones, and entities, then holds profile samples across normalized replay progress. It does not use a real drone log or nearest-capture-time join. The profile’s source and alignment mode are persisted and labelled simulated. The absence of GPS/site calibration means the image observations remain unlocated.

```mermaid
flowchart LR
  F[Sorted JPG sequence] --> S[Selected sample positions]
  S --> D[Detector candidates + exact source-frame annotations]
  S --> T[Optional numeric simulation profile\nheld by normalized sample position]
  D --> X[Stored frame row + provenance]
  T --> X
  X --> R{Known location and zone?}
  R -->|No| U[Keep candidates unlocated\nno property-entry alert]
  R -->|Yes, if future source supplies it| Z[Zone-aware contextual rules]
```

**Why the image frames and telemetry are not fully combined:** the dataset provides no drone telemetry or property map. Attaching the scenario’s numeric values is an integration demonstration, not evidence that those values occurred at the image’s capture time. The text fixture is the only source with configured place names and time-aligned scenario context.

---

## 6. Context, alerts, and map boundaries

### Authored scenario output

The scenario file is deliberately hand-authored. It demonstrates deterministic behavior and repeatable QA; it is not an AI-generated scene. A sample stored description is **“Blue Ford F150 returned to garage, 12:15.”** A sample alert is **“Person loitering at main gate, 00:01.”** Other fixture rules cover low battery and smoke/fire wording. Those statements are outputs of scenario records and Python rules, not detections from the VisDrone images.

The acceptance fixture run stored **9 frames and 3 alerts**. Those totals describe that one run only. A new scenario launch creates another persisted run; saved rows are not cleared when the selected run changes.

### Image replay alert boundary

An image detection has no known Orchard House / property zone. It must not be presented as “near the gate” or “inside the perimeter.” The image run stored zero zone-qualified events. When the explicitly simulated numeric profile is attached, a telemetry-only low-battery rule can fire; its alert is labelled as simulated profile output and is not a visual finding.

The “zone map” is an original, editable SVG schematic from configured zone layout. It is a visual diagram, not a geographic or surveyed map. When image-run location is unavailable, the map shows no inferred image markers. Real property zones require a supplied site plan or calibrated coordinates plus a documented mapping between camera view and property geometry.

![Alert log showing deterministic rule outputs from the selected text scenario](assets/assignment-ui/alert-log-text-scenario.png)

*Figure 1. User-provided dashboard capture of a text-scenario run. The low-battery, smoke, and loitering alerts in this view are deterministic rule outputs from the authored fixture. They are not evidence of computer-vision detection.*

![Illustrative configured property layout with image candidates left unlocated](assets/assignment-ui/zone-map-unlocated.png)

*Figure 2. User-provided zone-map capture. The layout is illustrative and config-backed; the image candidates are explicitly unlocated because the source has no GPS or site geometry.*

---

## 7. Frame index, search, and analyst

### Evidence index

SQLite stores runs, frames, model candidates, annotations, events, alerts, summaries, and analyst context. FTS5 indexes searchable descriptions; structured columns support exact source-frame, object, time, zone, and run filtering. The dashboard’s selected-run control scopes the pages and queries; “All saved runs” is an explicit cumulative view.

In the isolated 62-image + 9-text acceptance check, image scope returned **62 frames**, text scope returned **9**, and cumulative scope returned **71**. Object search returned 62 frame-level rows, source-frame search for frame 184 returned one row, and the selected run’s time window returned 62 rows. These are rows/evidence results—not 62 unique people or vehicles.

### Analyst implementation and example

The analyst uses LangChain `StructuredTool` wrappers around bounded SQLite functions, selected by a deterministic Python intent router. It does **not** call an LLM. Answers show the tool and stored evidence used. Conversation follow-up context is keyed to both run and browser conversation. When no matching row exists—for example a query for fire detections in a run with no such objects—it returns an explicit no-evidence answer.

Example acceptance exchange:

- **Question:** “How many car detections were indexed?”
- **Stored-record answer:** “I found 824 stored car object record(s) across 62 frame(s). These are repeated per-frame records, not unique identities.”
- **Evidence sample:** source frame 184, 31 detector candidates (25 car, 6 person), plus the explicitly simulated battery/altitude sample.
- **Follow-up:** a time-scoped question reused conversation context and invoked a bounded object-search tool.
- **Abstention:** “I found no matching stored object records fire in the selected run.”

The ranking/review cue points an operator to saved alerts or candidate frames. It is not an operational recommendation to dispatch, accuse, or intervene. This is a useful evidence-query workflow, but may not satisfy an evaluator who interprets “LangChain agent” as requiring an LLM-driven agent loop.

![Analyst answer showing the deterministic tool path and stored frame evidence](assets/assignment-ui/analyst-single-frame-query.png)

*Figure 3. User-provided capture of a one-frame analyst query. The 33 person records shown are repeated detector rows for that selected frame, not unique person identities. The interface identifies StructuredTools and no LLM.*

![Run selector with separate persisted image and text runs](assets/assignment-ui/run-selector-history.png)

*Figure 4. User-provided capture of persisted run choices. This is a UI-state illustration from its capture time; old, stopped, or one-frame rows are not the curated two-run demo database.*

---

## 8. Perception results and evaluation

### Evaluation method

The project compares persisted model boxes with separate valid annotation boxes using class-aware one-to-one IoU matching at **0.5**. Predictions covered by the dataset’s ignore regions are excluded from false positives as configured by the evaluator. Text scenarios have no detector ground truth and are not scored. Per-run metrics are not silently combined with cumulative history.

### Baseline result: YOLOS-Tiny

Seven isolated runs sampled **956 of the 2,846 local JPGs** at step 3 and confidence 0.35. Pooled class-aware results were **TP 10,733 / FP 28,939 / FN 27,708**, precision **0.271**, recall **0.279**, and F1 **0.275**. Per-sequence F1 ranged from **0.078 to 0.450**. A threshold sweep on the same sample reached 0.282; this is same-sample tuning, not held-out validation. These results show weak detection quality and do not support reliable recognition claims.

### Paired aerial-model experiment

An evaluation-only comparison used the same **955 source JPGs** across all seven local sequences, with the same annotation rows, coarse class mapping, confidence threshold, ignore-region handling, and evaluator:

| Model | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| `hustvl/yolos-tiny` | 10,734 | 28,903 | 27,665 | 0.271 | 0.280 | **0.275** |
| `mshamrai/yolov8n-visdrone` (pinned revision) | 17,023 | 7,553 | 21,376 | 0.693 | 0.443 | **0.541** |

The alternative checkpoint scored higher on this paired sample and in each sequence sample. Its training split relative to these validation frames is not documented in the [model card](https://huggingface.co/mshamrai/yolov8n-visdrone), so this is not independent validation. It still missed 21,376 annotation boxes. The app default was not changed; checkpoint provenance and distribution/licensing implications need review. The optional comparison package uses Ultralytics; review the [Ultralytics licensing documentation](https://docs.ultralytics.com/) before redistribution or commercial use. The model is not bundled with the core app.

### Captions and frame descriptions

The default per-frame text is **detector-derived**: candidate labels/counts, confidence summary, and source frame. It is more inspectable than an ungrounded sentence, but it inherits the detector’s errors and is not reliable scene understanding. Optional SmolVLM-256M captioning remains off by default. An earlier 13-frame pilot took 751.05 seconds overall and produced three low-information captions; that total included lazy model initialization, so it is not a warm caption-latency benchmark. One output was “Dots.” Meaningful VLM caption quality remains an open assignment gap.

![Detector boxes and dataset annotation boxes displayed separately](assets/assignment-ui/frame-overlay-visdrone.png)

*Figure 5. User-provided overlay capture. Orange model boxes and green annotation boxes are separate layers. The dense overlap is a reason to inspect, not proof that predictions are correct.*

![Single-frame evaluation example](assets/assignment-ui/single-frame-evaluation.png)

*Figure 6. User-provided single-frame evaluation capture (1 evaluated frame; displayed F1 60.9%). It is a diagnostic for that frame only and must not be quoted as the model’s overall accuracy. The broader 956-frame baseline above is the relevant baseline result.*

---

## 9. QA, scale, and runtime evidence

### Software and behavior checks

- **32 Python tests pass.** Regression coverage includes sampling, legacy run migration, model-load failure preservation, evidence de-duplication, midnight rules, and telemetry boundaries.
- `node --check src/drone_security/static/app.js` passes.
- `python -m compileall -q src/drone_security scripts tests` passes.
- An isolated API acceptance run passed **8 checks** covering the text run, 62-frame image replay, telemetry provenance, selected/cumulative scopes, object/frame/time search, analyst follow-up and abstention, map availability, audit/summary, and selected-run evaluation.
- An earlier browser walkthrough on build `timeline-telemetry-13` checked run switching, changed sampling step, image overlays, object/time search, selected-run evaluation, and analyst follow-up/abstention. The latest 62-frame run was checked through the same API routes, but **not** through a fresh visual browser walkthrough.

### End-to-end replay resources

| Measurement | Result | Interpretation |
|---|---:|---|
| Selected source | 184 JPGs in `uav0000305_00000_v` | Local sequence, not video stream |
| Sampling | Step 3 → 62 stored frames | All planned samples present |
| Detector | YOLOS-Tiny, CPU, captions off | Main app path |
| Mean detector latency | 2,142.63 ms/frame | Longer than configured 1 second interval |
| Full replay elapsed | 156 seconds | One cold-start 62-frame run |
| Process-tree RSS | 83.8 MB baseline; 487.7 MB sampled peak | API server and descendants; excludes browser/other apps |
| Selected-run evaluation | F1 0.166 | This run only; 306 TP, 1,228 FP, 1,851 FN |

This run does not keep pace with the configured one-second interval and does not establish real-time operation. It is a single local CPU workload, not a stress test or target-hardware guarantee.

### Database-only scale experiment

A separate synthetic SQLite benchmark inserted 10,000 rows at 157,724 rows/s and 100,000 rows at 117,306 rows/s. At 100,000 rows, indexed zone-query median was 3.48 ms versus 24.28 ms for a forced full scan. This isolates row insertion and query behavior; it bypasses decoding, inference, parsing, rules, and audit writes. **It is not end-to-end application throughput.** See `docs/INDEX_BENCHMARK.md` and `docs/index_benchmark_results.json`.

![Run history and append-only audit view](assets/assignment-ui/run-history-audit.png)

*Figure 7. User-provided run-history capture. Run history and audit rows are persisted locally. The screenshot is a point-in-time UI state, not the final curated demo composition or a scale measurement.*

---

## 10. Tools, models, and design choices

### Runtime components

| Component | Why used | Current limitation |
|---|---|---|
| Python + FastAPI | Existing backend and local API; easy to run the frame pipeline and query tools on the project machine | Local prototype, not deployed service |
| SQLite + FTS5 | No separate database server; structured filters plus text search; persisted run boundaries | Appropriate for local prototype, not a measured multi-user production store |
| YOLOS-Tiny | Lightweight, CPU-capable baseline already integrated into the CPU-only local environment; chosen for a runnable baseline, not because quality was established | F1 0.275 on the broader sample is weak |
| Optional SmolVLM-256M | Tests image-to-text captioning without requiring a hosted service | Captions were low-information and slow in the pilot; disabled by default |
| LangChain `StructuredTool` | Gives bounded query functions a structured tool interface | Router is deterministic; no LLM-driven agent loop |
| Paired VisDrone YOLOv8n checkpoint | Same-evaluator experiment of an aerial-oriented alternative | Unknown training split; optional dependency; not the application default |

### CLIP versus BLIP; why this design

CLIP-style models score image/text similarity and are useful for text-to-image retrieval; they are not primarily caption generators. BLIP is designed for vision-language generation tasks such as image captioning. This project’s core retrieval asks are exact frame, time, object, and run queries, so SQLite/FTS5 is more auditable and lighter than adding an embedding index. SmolVLM was tried as an optional captioner; captions were not good enough to make it the default. CLIP and BLIP were not benchmarked here, so no comparative performance claim is made.

### Agent design

The deterministic router selects a bounded database tool for count, search, alert, event, summary, or candidate-review requests. It returns stored rows and their frame references, scopes follow-ups to a run, and abstains on empty results. This was chosen to avoid letting a generative model invent scene facts and to fit the laptop’s local runtime. The text fixture applies stateful rules in sequence; image replay has basic centroid association, but it does not establish durable identities or robust semantic context across a full recording. The trade-off is direct: this is not a conventional LLM-based LangChain agent, and the image path does not yet meet a strong interpretation of “agent uses context throughout the video.” If the assignment evaluator requires that specific agent form, this remains incomplete. A future language layer could only phrase retrieved tool results, with schema constraints and source-linked evidence, but that implementation is not claimed here.

### Experimentation and defensible differentiator

The most defensible distinction is the **provenance-first evidence boundary**: a source image, model candidate, annotation label, simulated telemetry value, rule alert, and analyst answer remain separately inspectable and linked by run/frame identity. The system makes missing site context visible instead of placing detections on an invented property map. It also compares two aerial detectors on the same fixed image sample with one evaluator, while retaining the stronger model as an experiment rather than promoting it on an unverified split. This is an implementation choice and a useful demonstration point; it is not a claim that no other candidate used similar ideas.

### AI-assisted development and learning

Codex assisted with repository and assignment review, implementation support, test planning, QA analysis, and documentation. Earlier assignment analysis and gap review also used Claude in an assistant conversation. Neither is called by the running app. No hosted LLM is used at runtime, and no time-saved number was measured. AI suggestions were treated as hypotheses; claims in this report are checked against project code, test results, stored-run evidence, or explicitly labelled screenshots.

The indexing work clarified why a database alone is not enough. A useful answer needs stable run identity, source-frame identity, timestamps with a stated basis, structured object fields, and full-text descriptions. FTS5 serves text queries; structured fields handle exact frame/time/scope queries. Existing legacy rows retain unknown historical run boundaries rather than receiving invented sessions. The main lesson is that retrieval quality depends on provenance and scope as much as on the search engine.

---

## 11. Assumptions, risks, and what remains

### Assumptions used

- Sequential local JPGs are accepted as recorded frames for a frame-processing prototype; they do not stand in for a live camera or prove video decoding.
- The text scenario is an authored reproducible simulation with configured timestamps, zones, and telemetry.
- Image replay timestamps are generated from replay start and interval because capture timestamps are unavailable.
- The optional numeric profile is synthetic and aligned by normalized sample position, not sensor timestamp.
- VisDrone annotations are ground-truth labels for evaluating boxes, never a source of model predictions or property alerts.
- A zone-specific alert is only valid when source data supplies a calibrated location/zone. The current image archive does not.

### Remaining gaps before a complete and defensible submission

1. **Useful frame descriptions:** review captions against a labelled sample and improve quality/latency. Do not replace detector candidates with an unmeasured model sentence.
2. **Independent detector validation:** establish checkpoint provenance and evaluate on a genuinely independent, documented aerial holdout before changing defaults or claiming general accuracy.
3. **Agent requirement:** decide whether the rubric expects a full LangChain LLM agent. If so, implement and test a constrained tool-using version while preserving abstention and evidence citation.
4. **Real synchronized context:** obtain a permitted site plan and time-stamped telemetry source before assigning map zones or combining real flight values with image observations.
5. **Fresh browser acceptance:** visually open the curated two-run demo and check run switching, Replay timeline/step, overlay, Evaluation, search, analyst follow-up, and abstention on the current build.
6. **Mandatory videos:** record narrated screen demonstrations for processing, context summaries, recommendations, scale, and innovation/captions. Review them and add actual viewable links below. A script is not a recording.
7. **Repository access:** verify private visibility and add `assignments@flytbase.com` as a contributor as required by the assignment. This report does not claim that invitation is complete.

### Improvements with more time

Prioritize a reviewed caption benchmark and independent detection holdout; then reduce CPU latency through batching or a measured optimized backend. Add a real telemetry adapter and calibrated site zones only with appropriate data. For long recordings, generate temporal summaries from stored sampled-frame evidence with explicit frame citations. If an LLM agent is added, keep it behind bounded tools, require evidence links, and test no-evidence follow-ups. These are proposed improvements, not current features.

---

## 12. Results examples and demo references

The screenshots in this report are supplied UI captures from different selected runs. They are included to document the interface and evidence affordances; they do not all represent one synchronized run. Numerical claims instead refer to the QA JSON artifacts and run IDs linked below.

| Demonstration topic required by assignment | Prepared content | Recording reference |
|---|---|---|
| Frame/video processing | Precomputed 62-frame local JPG replay with exact source indices and overlays | **Pending recording** |
| Context and summary | Deterministic selected-run summary with source/telemetry caveats | **Pending recording** |
| Agent recommendation/output | Tool-backed answer, follow-up, abstention, and candidate-review cue | **Pending recording** |
| Scalability | 62-frame latency/RSS measurement and separate SQLite-only index comparison | **Pending recording** |
| Innovative features | Per-frame provenance, candidate/annotation separation, run scope, evidence search | **Pending recording** |
| Generated captions | Optional SmolVLM pilot, including low-information output and caveat | **Pending recording** |

No video URLs are fabricated. Add the actual files or viewable links after recording. The assignment requires voiceover; an unvoiced screen capture is not a substitute.

---

## 13. Reproducibility and project artifacts

Use the repository README for environment setup and launch instructions. The demo run-of-show explains how to launch the isolated prepared database and which values were precomputed. The curated demo contains a 62-frame image run and a 9-frame text scenario run; do not imply that it reruns model inference when loaded.

| Artifact | Path |
|---|---|
| README and setup | `README.md` |
| Feature spec | `docs/FEATURE_SPEC.md` |
| Architecture | `docs/ARCHITECTURE.md` |
| QA and limitations | `docs/QA_REPORT.md` |
| Voiceover run-of-show (script, not recording) | `docs/DEMO_SCRIPT.md` |
| Broad YOLOS metrics | `docs/evidence/visdrone_all_sequence_summary.json` and per-sequence JSON files |
| Paired model comparison | `docs/evidence/visdrone_paired_model_comparison_955.json` |
| Larger image replay | `docs/evidence/larger_interactive_replay_20261203.json` |
| SQLite-only scale benchmark | `docs/index_benchmark_results.json`, `docs/INDEX_BENCHMARK.md` |
| This editable report | `docs/ASSIGNMENT_SUBMISSION_REPORT.md` |
| PDF generated from this source | `output/pdf/FlytBase_Drone_Security_Assignment_Report_DRAFT.pdf` |
| PDF builder and optional build dependencies | `scripts/build_assignment_submission_report.py`, `requirements-report.txt` |

The report and screenshots are local project artifacts. The assignment PDF itself is not copied into the repository. Public application deployment was not verified as part of these results; the evidence describes the local prototype.
