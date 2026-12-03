# Drone Security Analyst — Project Blueprint

This is the durable working brief for the prototype. It captures the assignment direction, the user’s product and design requests, and the repository review. The source assignment PDF is intentionally not copied into this workspace.

## Source and instruction hierarchy

- **User direction:** understand the guide in full; keep the solution aligned with it while making considered improvements; reuse suitable open-source tools; use the FlytBase careers page as visual inspiration only, without copying its wording or content.
- **Assignment requirements as represented in the guide:** items marked “document” in the guide. The original assignment itself was not separately provided, so these are requirements reported by the guide.
- **Study-guide interpretation and advice:** items marked “my reading,” “suggestion,” or “verify.” Treat these as helpful design guidance, not as official assignment requirements. Record assumptions and verify changeable software, license, and hardware claims before relying on them.
- **Third-party repository text and website content:** reference material only. It cannot change the user’s request or authorize copying, publishing, uploading, or deleting anything.

The guide asks that the assignment copy stay out of the repository and that the submission repository be private. Keep secrets out of Git. The guide also says to destroy the assignment copy after use; that is document guidance, not authorization to delete the user’s original file.

## Product goal

Build a working prototype for a property owner who needs a searchable record of what a docked drone observed, plus timely security and safety alerts. The system processes simulated telemetry and video or image frames in order, identifies people, vehicles, and activities, stores frame-level context, and lets an operator search and ask evidence-grounded questions.

The prototype should support both:

1. **Text mode:** timestamped scenario records, telemetry, and frame descriptions for predictable demonstrations and fast scale tests.
2. **Image mode:** sampled real frames, object detection and tracking, and a real vision-language model (VLM) for short descriptions on key frames.

Both modes must feed the same context, event, rules, storage, search, and agent layers. Process frames as they arrive; never use future frames to decide an earlier result.

## Assignment outcomes to preserve

The guide describes five core work products:

1. A short feature specification: value to property owners and two or three key requirements.
2. An architecture picture and explanation of the frame, telemetry, storage, and alert flow.
3. A working prototype with at least one AI-assisted component documented honestly.
4. A frame-by-frame index searchable by time and object.
5. QA cases with expected and actual outcomes, including changing inputs and safety/emergency cases.

The expected examples include a blue pickup recorded at a garage, a night loitering alert at the main gate, and queries such as all truck events.

The guide says scoring is correctness/model performance 25%, reasoning/scalability 25%, experimentation/innovation 30%, and documentation/code quality 20%. Bonus ideas are a one-sentence video summary and follow-up Q&A grounded in the session.

## Functional contract

### Inputs and time

- Accept a scenario file (JSON or YAML) with timestamped frames and telemetry.
- Keep a real-time style generator that yields one record at a time.
- Use full ISO-style timestamps with a date and 24-hour clock. State the property timezone and the day boundary for “today.”
- Associate each frame with the nearest telemetry record in time. Missing or late telemetry must not crash the pipeline; preserve the frame and mark location or telemetry as unknown.
- Define named zones such as main gate, garage, and perimeter. Explicitly state whether a zone describes the drone’s position or the area its camera is observing; for security events it will normally mean the observed area.
- Coordinate-to-zone mapping, patrol/hover behavior, dataset, and timestamp tolerances are assumptions to write down.

### Perception

- Text mode: parse object labels, color, zone, optional entity ID, and activity from descriptions. Handle multiple objects, misspellings, missing fields, unknown labels, and malformed records without losing the run.
- Image mode: sample video at a modest rate (for example, one frame per second or less), run a small detector on every sampled frame, and preserve track IDs across adjacent frames where possible.
- Use a real VLM for image descriptions because meaningful captions are part of the evaluation. Run it on key frames (new object, sustained dwell, or triggered alert) to fit the laptop.
- Store the VLM description separately from structured detector evidence. Preserve confidence and source metadata, and flag contradictions such as a VLM caption naming a truck when no vehicle was detected.
- Make vehicle make/model labels explicitly approximate; trackers can lose identities after occlusion or across separate clips/days.

### Context and events

Maintain short-term per-entity state: first seen, last seen, current zone, dwell duration, number of entries, and whether the current incident already generated an alert. Convert detections into appeared, stayed, moved, left, and re-entered events. Count sightings/events rather than raw repeated detections.

Keep long-term frame and event history in the database. Add rolling summaries every configurable number of frames so the agent can answer questions about long sessions without reading every frame.

### Rules and alerts

Rules should be deterministic, configurable, named, and emit severity, timestamp, rule name, and a concise sentence. The guide’s proposed rules are:

- Person in the gate zone for at least one minute during 22:00–06:00: night loitering.
- Person or vehicle in a restricted zone at night.
- Daily vehicle entries over a configured limit: information flag.
- Smoke or fire: safety alert.
- Drone battery below a configured threshold: safety alert.

Use the correct overnight condition (at/after 22:00 **or** before 06:00). A one-minute demo threshold matches the sample alert at 00:01. Prevent alert spam by tracking an active incident or cooldown per entity and rule. The re-entry absence interval, daily count limit, restricted zones, severity mapping, and low-battery threshold are unspecified; choose them in configuration and document them.

### Storage, indexing, and queries

Use SQLite as the simple local store. Index every processed frame’s metadata, not raw image bytes; keep image paths when applicable. Use separate linked object rows because one frame can contain multiple objects. Add indexes for timestamps and labels, plus SQLite FTS5 for description search. Vector embeddings are optional and should come after reliable structured search.

Suggested entities: frames, objects, events, alerts, and summaries. Frame fields should cover timestamp, zone, drone latitude/longitude, altitude, battery, description, source mode, and optional image path. Queries should cover object, time range, zone, keyword, and alert history.

### Agent

The agent should call bounded query tools (object search, time search, entry counts, alerts, and summaries). It must answer from stored records, cite or identify supporting frames/events, and say when the database does not contain an answer. A one-sentence session summary and recommendations such as a time window to review are useful additions. Do not let an LLM invent detections or decide hard alert thresholds.

## Architecture direction

    Scenario JSON ──> telemetry/frame simulator ─┐
                                                ├─> shared perception result
    Video/images ──> sampled frame source ──────┘       ├─ text parser
                                                        └─ detector/tracker + key-frame VLM
           ──> per-entity context ──> event engine ──> deterministic rules + log sentences
           ──> SQLite frames/objects/events/alerts/summaries + FTS5
           ──> query tools ──> evidence-grounded agent Q&A and summaries
           ──> responsive operator dashboard

Suggested tool direction from the guide: Python; OpenCV for video/frame handling; a small YOLO detector/tracker; SmolVLM 256M or 500M for key-frame captions; SQLite/FTS5; and LangChain for the agent. Benchmark versions and model choices on the target laptop before locking them. CLIP is a text-image retrieval model and BLIP/SmolVLM are captioning options; compare the appropriate jobs rather than treating them as identical alternatives.

The guide's Windows setup suggests Python 3.11 or 3.12, a virtual environment, OpenCV/Pillow/NumPy, Ultralytics, Transformers/PyTorch, python-dotenv, and LangChain. Check current install instructions before pinning versions. Confirm FTS5 support in the local Python SQLite build. Before committing, ignore the virtual environment, .env files, model weights/exports, and large videos; commit only fake values in .env.example. A sensible layout is src modules for simulator, parser, perception, context, rules, storage, and agent; scenario/data folders; tests; docs; README.

## Hardware and performance constraints

The guide describes an HP 15 with an Intel Core Ultra 5 125H, integrated Arc graphics, 16 GB RAM, an NPU, and roughly 1 TB SSD. Treat these as guide-provided specifications until checked on the actual machine; the guide itself questions the stated base frequency. There is no dedicated NVIDIA GPU, so avoid CUDA-only paths. Load one model at a time, measure CPU first, try OpenVINO for the detector if useful, and do not promise Arc acceleration for the Hugging Face VLM without a benchmark. Keep screen recording and other heavy apps out of performance measurements.

Record detector latency, VLM latency, peak memory, caption quality on labeled frames, and the chosen frame sampling rate. Run synthetic text-mode indexing benchmarks at 10,000 and 100,000 frames; report ingest and query times with and without relevant indexes.

## QA scenarios

Every test record should include input, expected result, and actual result. Cover at least:

- Truck at garage at noon is logged with object and zone.
- Person at gate from 00:00 to 00:01 triggers one night-loitering alert; continued frames do not repeat it.
- The same person at noon does not trigger the night rule.
- 23:59 and 00:01 both satisfy the night window across midnight.
- Ten frames of one truck do not become ten entries; a return after the chosen absence interval becomes a second entry.
- Missing/late telemetry continues with unknown location; malformed frame text reports a clear error and the stream continues.
- Unknown object types are stored safely; dynamic unexpected input does not stop rule processing.
- Object, time-range, zone, keyword, and alert queries return the expected records.
- Smoke/fire and low battery trigger safety alerts.
- An agent query absent from the database returns an explicit no-information answer.
- 10,000- and 100,000-frame benchmark results, indexed versus non-indexed queries, and VLM accuracy/failure counts are recorded.

For the first-day benchmark, the guide suggests timing a small detector over 20 representative images after one untimed warm-up, then comparing CPU with an OpenVINO export if supported. Run the VLM on a small labeled sample, record incorrect captions, and watch peak RAM. Treat the guide's example model IDs and commands as version-sensitive.

## Documentation and submission

README: Python/setup/model instructions, text and image run paths, architecture and design reasons, hardware limits, and an honest AI-tool/workflow log. Also keep a short feature spec, architecture diagram, QA report, and final PDF report with assumptions, dataset/VLM choices, tool rationale, results linked to demos, limitations, and future work.

The guide requests screen recordings for frame processing and captions, alerts, indexing/search, context summaries and agent Q&A, scalability, and innovation. Voiceover is mandatory. Keep the repository private, keep the assignment PDF and secrets out of it, use an .env.example with fake values, add the requested assignment contact as a repository contributor when the repository is created, and verify video viewing rights. Do not claim these external submission steps are done until they are actually completed.

## Build order

1. Confirm Python/package setup and SQLite FTS5; benchmark small detector and VLM options before settling on them.
2. Write the short feature spec and architecture.
3. Implement text-mode streaming end to end: simulator, parser, rules, SQLite indexing, and queries.
4. Add context state, de-duplication, re-entry counts, summaries, and QA cases.
5. Add image mode: sampling, detector/tracker, then VLM captions on key frames.
6. Add evidence-grounded agent Q&A, session summary, and recommendations.
7. Measure scalability, latency, memory, and caption accuracy; report limitations honestly.
8. Record voiceover demos, then finalize README and report.

## Visual direction from the user

The careers page reference uses a warm cream background with a subtle dotted texture, pixel-art imagery, bold pixel-style uppercase headings, green and golden-yellow panels, dark outlines, offset hard shadows, and chunky rectangular buttons. Adapt those visual cues to a calm security console: a charming drone/property illustration, clear mission status, frame timeline, evidence cards, alert severity color, searchable event list, and a friendly analyst panel. Keep the body text highly readable and controls accessible; use pixel typography mainly for display headings and small labels. Do not reuse the careers page’s copy, recruiting content, or imagery.

Reference: https://lifeatflytbase.com/openings

## Open-source review

Use reusable packages and cite inspiration. Do not transplant another assignment solution’s code or wording; the guide warns that plagiarism can disqualify the submission. Check each dependency’s current license and terms before adding it.

| Project | Fit and use |
|---|---|
| [darshit-desai/Flytbaseassignment](https://github.com/darshit-desai/Flytbaseassignment) | Old FlytSim navigation demo for a 6.5 m square at 5 m altitude. Not the security-analysis task; only useful if a later demo specifically needs FlytSim movement. |
| [batear-io/batear](https://github.com/batear-io/batear) | ESP32-S3 acoustic drone detector with encrypted LoRa or Ethernet/MQTT. Its role/configuration split and edge telemetry are interesting for a future acoustic sensor, but the present prototype is video/telemetry analysis. The repository lists MIT; still review exact terms before reuse. |
| [vbala29/Drone-Telemetry-System](https://github.com/vbala29/Drone-Telemetry-System) | Older ESP8266, GPS/IMU, Adafruit/Blynk, phone, and physical-display project. Helpful only as background on telemetry fields and display concepts; not a reusable vision-agent foundation. |
| [SAURABHSALVE/Drone-Security-Analyst](https://github.com/SAURABHSALVE/Drone-Security-Analyst) | Has backend/frontend and a technical report and appears directly related. The public repository page did not expose a clear reuse license during this review; treat it as a design reference unless that is verified. |
| [NeelDevenShah/Drone-Security-Analyst-Agent](https://github.com/NeelDevenShah/Drone-Security-Analyst-Agent) | Closest architecture reference: frame pipeline, SQLite plus optional ChromaDB, contextual alerts, LangChain-style Q&A, and a Streamlit dashboard. Its Qwen 2B VLM/1.5B LLM and CUDA-oriented quick start do not fit the stated laptop plan well. No license file was visible in the repository listing, so do not copy code. |
| [muhammadumerbinfarooq/DroneSentinel-Cybersecurity-Framework](https://github.com/muhammadumerbinfarooq/DroneSentinel-Cybersecurity-Framework) | Small HCL-oriented framework with broad claims but little concrete video, indexing, or agent implementation. Not a useful base. |
| [doguilmak/Drone-Detection-YOLOv7](https://github.com/doguilmak/Drone-Detection-YOLOv7) | Focuses on detecting drones in aerial imagery, rather than people/vehicles in a drone’s property-monitoring frames. GitHub lists GPL-3.0; not selected for this prototype. |
| [MathAdventurer/video-security-agent](https://github.com/MathAdventurer/video-security-agent) | Additional reference discovered during review. MIT-licensed and useful for evidence-bound timestamps, adaptive sampling, and auditable sessions. Its documented local path requires an NVIDIA GPU and Qwen3-VL, so treat it as an idea source rather than the laptop foundation. |

Best reuse strategy: adopt maintained libraries for video, detection, captioning, indexing, and agent tools, then build the assignment-specific state, rules, schema, and polished UI around them. This keeps the prototype distinct and aligned with the guide.

### Local reference folder review

The user placed three downloaded repositories under references: video-security-agent-main, Drone-Security-Analyst-Agent-master, and batear-main. The downloaded folders also contain an extra nested copy of the same repository; leave those references untouched unless cleanup is requested.

The reusable, license-covered starting points are in references/video-security-agent-main:

- video_agent/store.py: compact append-only JSONL audit journal with event sequence numbers and UTC timestamps.
- video_agent/agent.py: a small tool registry that records tool calls and results; useful for auditable query/tool execution.
- video_agent/model.py: normalize_evidence binds a model-returned frame ID to the actual sampled frame timestamp and path. This is a strong pattern for evidence integrity. Do not reuse its CUDA-only Qwen3-VL backend as the laptop inference path.
- video_agent/video.py: FFmpeg-based sampling with first/last-frame coverage and timestamped files. Consider its sampling behavior only if FFmpeg is installed; it samples selected frames and does not implement the required per-frame SQLite index.
- video_agent/api.py and video_agent/static/: a FastAPI background-job/progress pattern and a responsive dashboard skeleton. Restyle rather than carry over its gray, Chinese-language interface; the requested product UI uses the FlytBase careers page only as a visual reference.

The MIT license must accompany any copied/adapted code. The repository README excludes its sample dataset and model weights from that license; do not reuse those assets without checking their own terms. The local Neel project is a useful architecture comparison but has no visible LICENSE file, so do not transplant code. Batear is a separate ESP32 acoustic/LoRa product and is not part of the video-analysis implementation. The downloaded source trees remain unchanged; the audit journal implementation adapted from the MIT project is recorded in THIRD_PARTY_NOTICES.md.

### Other references and datasets named in the guide

- The guide describes di37/video-rag-bot as FFmpeg frame extraction plus CLIP embeddings and Qdrant; useful as a retrieval pattern, though unnecessary at this prototype's scale.
- It describes SightRAG as detection/embedding/indexing/search with SQLite by default and optional ChromaDB, and DeepCamera as an open-source camera platform with local VLM, detection, re-identification, and evaluation. Treat both as architecture/evaluation references, not dependencies to trust without review.
- secdrone (katefayra) is background reading on autonomous patrol and human detection. The cited 2024 Stanford CS231n paper combines CLIP and DETR for frame indexing in video RAG.
- byteb8/droneanalyzer is identified by the guide as a public attempt at this exact assignment. Do not copy its code, structure, or wording, and do not depend on it; document any public inspiration honestly.
- VisDrone is suggested for aerial views of people/vehicles; the guide reports 263 clips, 10,209 images, and over 2.5 million annotated instances. UCF-Crime is suggested for anomaly scenarios; the guide reports 1,900 surveillance videos and 13 anomaly types, with some violent content. Verify source, license, and terms before using either dataset; preview clips before recording. Small generated scenario files are valid for text-mode work.
- The guide reports Ultralytics under AGPL-3.0 and SmolVLM model cards under Apache 2.0, but explicitly asks that licensing be verified. SQLite FTS5, OpenVINO, and LangChain docs are named as implementation references; check their current official documentation and any provider packages when selecting versions.

## Decision log and unresolved items

- The text scenario uses `Asia/Kolkata` and a local-midnight day boundary. Named zones describe the area observed by the camera, not the drone's GPS position.
- Demo rule values are in `data/config/rules.json`: 60-second loiter and stayed-event intervals, 300-second re-entry absence, 180-second continuity gap, perimeter restricted zone, three daily vehicle entries, and a 20% low-battery threshold. Demo severities are high for night/restricted-zone and low-battery alerts, critical for smoke/fire, and info for the daily vehicle limit. Confirm these sample values for the final assignment/demo.
- Image replay takes every 30th available sorted frame index and appends the last available index; default presentation pacing is one sample per second. The configured models are YOLOS Tiny and SmolVLM 256M. An earlier local replay produced weak output (33 detections on one image and “Dots” caption); the owner reported about 0.41 F1 from two frames. This is not adequate validation. Keep the archive local until its applicable redistribution terms are confirmed.
- Still unresolved for a real feed: whether the drone patrols or hovers, how separately arriving telemetry is matched to video, and how stale telemetry is handled. The text scenario currently attaches telemetry to each record; VisDrone provides none.
- SQLite FTS5 is sufficient for the current demo. Revisit vector search only if ordinary description/object search misses a demonstrated requirement.
- The analyst is intentionally a deterministic query router at this stage. A local or hosted LLM provider, privacy impact, and cost are undecided; an LLM must not choose security thresholds or invent evidence.
- The synthetic SQLite benchmark is recorded in `docs/INDEX_BENCHMARK.md`; its numbers are isolated database results, not end-to-end performance. Current checks: 32 Python tests pass; all seven local VisDrone sequences were sampled (956/2,846 frames, pooled class-aware F1 0.275); an earlier browser walkthrough covered scope switching, search, overlays, evaluation and analyst answers; and an isolated 62-frame API replay measured 487.7 MB peak process-tree RSS and 2,143 ms mean detector latency. The newest replay still needs a fresh visual browser walkthrough. See `docs/QA_REPORT.md` for measurement scope and remaining acceptance items. The original assignment PDF is the authority for required submission; guide suggestions are optional unless they help meet those requirements.

## Implementation status

The current code includes sequential text/image processing, per-run frame/object/event/alert/summary persistence, configured context rules, indexed search, a deterministic LangChain StructuredTool query path, an append-only audit journal, ignore-region-aware per-run box evaluation, evidence-linked recommendations, and a multi-page dashboard. An optional numeric profile from the authored scenario is aligned to image replay by normalized sample position, with source/sample provenance, but is not real or capture-synchronized telemetry. Existing unscoped frame records are grouped as legacy data with unknown run boundaries. Current checks pass (32 tests), and the 956-frame all-sequence sample shows weak detector quality (F1 0.275). A longer API acceptance run and a precomputed demo database are available; a fresh visual check of the latest run and the required voiceover recordings remain owner tasks. The analyst is a deterministic router over LangChain tools, not a full LLM agent. A live RTSP adapter is unnecessary unless the original assignment explicitly requires a live input.
