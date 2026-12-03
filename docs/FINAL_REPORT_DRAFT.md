# Drone Security Analyst

## Implementation report draft · 03 December 2026

**Submission status:** The working local prototype and its technical evidence are substantially complete. This is not a 100% assignment submission yet: required narrated screen recordings have not been made, the latest 62-frame result has not had a fresh visual browser walkthrough, and the analyst is a deterministic LangChain tool router rather than a full generative LangChain agent. GitHub setup and sharing are reserved by the project owner.

## Executive summary

This project implements a local evidence pipeline for sequential drone-view imagery. It reads real, ordered VisDrone JPG frames and their separate annotation rows; runs detector inference; stores predictions, annotations, provenance, and evaluation results; and exposes the records through a multi-page dashboard, searchable SQLite index, rules path, and analyst query interface. A separate authored JSON scenario demonstrates contextual rules and simulated telemetry. An optional numeric telemetry profile can be aligned to image replay by sample position, but it is explicitly simulated and is not synchronized to source capture time.

The system no longer presents scenario alerts as computer-vision findings. Image candidates are stored separately from dataset labels, image runs remain unlocated when the source has no coordinates, and answers abstain when the selected run contains no supporting row. The selected-run / All saved runs scope controls counts and queries. The interface keeps its existing paper, forest-green, orange, and pixel-accent design while exposing Replay, Frame index, Alert log, Evaluation, Ask analyst, and Run history as separate views.

The strongest measured end-to-end example is an isolated API acceptance run: 62 of 62 samples from 184 source JPGs at step 3, plus a 9-frame authored text run. Search, sample-aligned simulated telemetry, selected versus cumulative counts, run-scoped metrics, analyst follow-up and abstention, audit, summary, and map-location boundary all passed eight API checks. The image detector's class-aware F1 on those 62 frames was 0.166. Across 955 paired images from all seven sequences, the alternative aerial detector scored F1 0.541 versus YOLOS-Tiny's 0.275. Its training split is undocumented and the dataset is not independent, so this result does not establish field accuracy or justify an unreviewed default-model change.

## Alignment with the assignment

| Expected outcome | Implemented evidence | Honest status |
|---|---|---|
| Process video/frame observations | Sequential JPG discovery, configurable sampling, inference, provenance, tracker, replay status, and persisted runs | The provided data is JPG sequences, not an MP4 or live camera. The image-to-index pipeline works on those files. |
| Describe visual content | Detector-derived per-frame candidate labels/counts; optional separate SmolVLM caption | More informative than the earlier “Dots” caption, but inherits weak detections. It is not reliable scene understanding. |
| Reason over context and trigger events | Deterministic rules over the authored scenario; optional explicitly simulated numeric profile on image replay | The text scenario demonstrates rules. The image profile can demonstrate a synthetic battery rule only; it adds no zone/GPS and cannot establish a property event. |
| Index and search evidence | SQLite/FTS5 frame, object, annotation, event, alert, summary, and audit records; source-frame, object, and time search | Run-scoped backend acceptance and earlier browser search checks passed. |
| Analyst / agent workflow | LangChain `StructuredTool` wrappers around bounded database functions; deterministic intent router, evidence links, follow-up context, no-evidence response | Evidence-bounded query workflow is implemented. It is not a full LLM-backed LangChain agent; this may fall short if the evaluator strictly requires one. |
| Evaluation and QA | Stored-box evaluation, class-aware IoU matching, ignore-region handling, scope checks, regression tests | 32 Python tests pass; JavaScript syntax and Python compilation pass. Vision quality remains weak. |
| Demo and report | Run-of-show, isolated precomputed demo database, updated technical report and QA evidence | Narrated recordings and the final video-linked report remain owner actions. |

## Data and implementation boundaries

The local dataset contains seven VisDrone sequences with 2,846 ordered JPGs and annotation files. The backend sorts source indices, samples every configured Nth available index, optionally includes the final available index, decodes each selected JPG, runs the detector, and looks up annotations for that exact source index. Predictions and ground truth are written to separate tables. The replay timestamp expresses processing order; it is not a camera capture timestamp. Source sequence, source frame index, sample index, model, run ID, latency, and any simulated profile provenance remain inspectable.

No VisDrone GPS, Orchard House location, camera zone, battery reading, altitude reading, or source clock is supplied. Without a known zone or location, image candidates do not become property events. The optional numeric telemetry profile is derived from an authored scenario, labeled simulated, mapped by normalized sample position, and stripped of scenario zones, entities, and GPS. It is a reproducible integration fixture, not flight telemetry.

The design's distinctive contribution is an inspectable chain from source JPG and frame number to model candidate, separate annotation comparison, run-scoped query/rule/audit evidence, and a review cue. Unknown context remains unknown. Dataset annotations are evaluation labels; they do not drive predictions or alerts.

## Measured perception quality

The broad YOLOS-Tiny run sampled 956 of 2,846 available images across all seven sequences at confidence 0.35 and frame step 3. Class-aware one-to-one matching at IoU 0.5 produced TP 10,733, FP 28,939, and FN 27,708: precision 0.271, recall 0.279, F1 **0.275**. Dataset ignore-region handling excluded 3,092 overlapping candidates from scoring. Per-sequence F1 ranged from 0.078 to 0.450. Class-agnostic F1 was 0.348 and is a localization diagnostic only. The same-sample confidence sweep reached 0.282 at thresholds 0.45 and 0.55; that is calibration on the same data, not independent validation.

The longer selected image run `d512a880c37144498cd1bc5a7e417b28` sampled 62 frames from `uav0000305_00000_v` at step 3. It stored 1,534 detector candidates against 2,157 annotation boxes and scored TP 306, FP 1,228, FN 1,851: precision 0.199, recall 0.142, F1 **0.166**. These figures apply only to the selected sampled run. For example, source frame 184 had 31 YOLOS candidates (25 car and 6 person), and the profile carried a simulated 19% battery value at that sample. Those are model outputs and simulated telemetry, not verified observations about a property or flight.

An evaluation-only comparison then scored the same **955 JPGs and annotation rows** with both detectors, using confidence 0.35, the same coarse class mapping, ignore handling, and class-aware IoU 0.5 matching. It covers all seven local sequences: six use the same step-3 frames as the prior YOLOS evaluation, and `uav0000305_00000_v` uses a predeclared complementary 61-frame phase.

| Model | F1 | Precision | Recall | TP / FP / FN |
|---|---:|---:|---:|---:|
| `hustvl/yolos-tiny` | 0.275 | 0.271 | 0.280 | 10,734 / 28,903 / 27,665 |
| `mshamrai/yolov8n-visdrone` at pinned revision | 0.541 | 0.693 | 0.443 | 17,023 / 7,553 / 21,376 |

The alternative model scored higher F1 on each of the seven sequence samples (0.204–0.638, versus YOLOS 0.078–0.450), but it still missed 21,376 annotated objects in the paired sample. On the six-sequence 894-frame run, its mean detector latency was 342 ms/frame, total time including model load was 472 seconds, and sampled process RSS peaked at 601 MB. Those are measurements from one local CPU session, not a stress test. This is a promising aerial-domain candidate, not a general or leakage-free accuracy result: the checkpoint is VisDrone-tagged, while its training split relative to the local validation frames is not documented in the [model card](https://huggingface.co/mshamrai/yolov8n-visdrone). The card's self-reported mAP is a different metric from the F1 reported here. The application default remains YOLOS until model provenance and use terms are reviewed; the comparison package is optional and the checkpoint is not bundled. The [Ultralytics documentation](https://docs.ultralytics.com/) identifies AGPL-3.0 as its open-source license option, while the model card reports OpenRAIL. Exact manifests, checkpoint hash, counts, per-sequence results, latency, and memory are in [`evidence/visdrone_paired_model_comparison_955.json`](evidence/visdrone_paired_model_comparison_955.json).

Detector-derived descriptions provide actual indexed candidate labels and counts; they inherit detector errors. The optional SmolVLM caption path is separate. The earlier 13-frame caption pilot took 751.05 seconds overall and yielded three low-information captions; its per-call timer included lazy model initialization, so it is not warm steady-state caption latency. Captioning remains off by default. Neither captions nor dataset labels create alerts.

## Search, analyst, and scale

In the isolated API acceptance run, object search returned 62 frame rows, exact source-frame search for frame 184 returned one row, and the selected run's time window returned 62 rows. The analyst answered “How many car detections were indexed?” with 824 stored car records across 62 frames, explicitly explaining that these are repeated per-frame rows and not unique identities. A follow-up question used the preceding query context. A query for fire returned no matching stored object records. These are database records, not ground-truth counts or distinct tracked people/vehicles.

The selected-run and cumulative scopes returned 62 image frames, 9 text frames, and 71 frames in All saved runs. The text run produced 3 authored-scenario alerts. The image run had no zone events; its single rule alert came from the explicitly simulated low-battery profile. The map endpoint reported location unavailable. The image run also had 147 audit rows and an evidence-derived summary.

The 62-frame cold-start CPU replay measured 487.7 MB peak API-server process-tree RSS from an 83.8 MB baseline, sampled every 200 ms. Mean detector time was 2,143 ms/frame and total replay took 156 seconds with a configured one-second interval. Thus this run does **not** meet one-second processing cadence. It is a single-run measurement, not a stress test or full target-machine memory profile. A separate SQLite-only benchmark measured inserts and indexed queries; it must not be described as end-to-end inference throughput. See [`QA_REPORT.md`](QA_REPORT.md) and [`INDEX_BENCHMARK.md`](INDEX_BENCHMARK.md).

The indexing work changed the initial “save rows, then search them” approach into a traceable evidence index. A frame row needs a stable run ID and exact source-frame index so a result remains tied to the input image after more runs are added. Text search alone does not answer exact source-frame, object, timestamp, and scope questions, so the index combines FTS5 with structured object/annotation tables and timestamp/source fields. Legacy rows are preserved but marked with unknown historical run boundaries instead of being assigned invented sessions. The lesson is that an index is useful only when retrieval preserves provenance and scope; adding a database by itself does not guarantee that search returns the right evidence. The query tests and browser checks exposed and corrected scoping and pagination issues. The SQLite-only benchmark is retained as a separate measurement because it does not establish inference scale.

## QA and browser evidence

The current suite passes **32 Python tests**. `node --check src/drone_security/static/app.js` and Python compilation pass. Regression coverage includes explicit evaluation sampling, migration preservation, model-load failure behavior, evidence de-duplication, and sample-aligned telemetry rules.

An earlier browser walkthrough on build `timeline-telemetry-13` checked image/text/All scope switching, a changed step-15 replay, overlays, object/time search, analyst count/follow-up/abstention, and agreement between selected-run UI evaluation and the API. The 62-frame run described above passed eight backend API acceptance checks through the same routes called by the Replay page. The computer-use connector was unavailable for a fresh visual walkthrough of that latest run, so the latest 62-frame dashboard view remains unconfirmed at screenshot level. Full evidence is recorded in [`QA_REPORT.md`](QA_REPORT.md), [`evidence/larger_interactive_replay_20261203.json`](evidence/larger_interactive_replay_20261203.json), and [`evidence/visdrone_model_comparison_results.json`](evidence/visdrone_model_comparison_results.json).

## AI-assisted development and model choices

Codex assisted with repository/assignment review, implementation changes, regression coverage, and this QA/report pass. Earlier assignment analysis and planning in this project also involved Claude, as noted in the review supplied during the conversation. Neither assistant is a runtime dependency. Runtime analysis uses local model code and bounded query tools. Generated code and prose were checked against stored records and measurements; no numeric productivity-time claim is made.

YOLOS-Tiny was already integrated and runs locally on CPU, which made it a low-overhead baseline; its measured output is weak. The alternative VisDrone checkpoint scored higher on a 955-frame paired comparison, but remains evaluation-only because its training split and distribution terms require review. SmolVLM was kept optional due high cold-start cost and low-information captions. CLIP primarily measures image/text similarity, while BLIP is oriented toward image-text generation such as captioning; neither was needed to satisfy the current structured frame/object/time search path, and neither was benchmarked here. SQLite/FTS5 avoids adding an unneeded embedding service. The analyst uses `StructuredTool` wrappers but does not implement a full autonomous LLM agent. This keeps answers evidence-bound and light on memory, but is a known assignment-scoring risk if a full LangChain agent is mandatory.

## Submission status and owner actions

Project-side code, tests, run-scoped evidence checks, model comparison, documentation, and a precomputed demo database are prepared. The report remains a draft until real narrated recording references and a fresh visual check are available. Do not describe the JPG archive as video/MP4 or live capture; say the assignment's frame pipeline is exercised using sequential JPG images. Do not describe the optional profile as real telemetry or the candidate detections as confirmed events.

The project owner still needs to:

1. Open the prepared demo database in the local dashboard and visually confirm selected-run switching, Replay timeline, overlays, Evaluation, search, and analyst follow-up/abstention on the current build.
2. Record the assignment-required voiceover screen demonstrations, review each recording, and provide their actual paths or share links so this draft can cite them.
3. Complete the GitHub repository and collaborator/invitation work, which the owner reserved.

After the recordings exist, update the report with their exact links and render a final submission PDF. Perception quality and strict full-agent compliance remain technical risks even after submission materials are complete.

## What more time would enable

The next model step is to verify checkpoint training provenance and evaluate on an independently sourced aerial dataset or documented held-out split before considering a default change. A reviewed set of frame captions is needed to measure semantic quality rather than treating candidate counts as scene descriptions. If hardware permits, batch inference or an optimized CPU/GPU backend could be measured against the current 2.143-second YOLOS replay baseline. Real synchronized drone telemetry and property zones require a documented sensor source and calibration; they cannot be inferred from these JPGs. A temporal video summary should be generated from persisted, sampled frame evidence and carry citations to those frames. A conventional LLM-backed LangChain agent could be added as an optional language layer, with tool-only facts, schema validation, and abstention; the current deterministic router is safer but may not satisfy a strict interpretation of the requested agent.
