# QA plan and current verification status

## Current verification (03 Dec 2026)

The full Python suite passes: **32 tests**. JavaScript syntax (`node --check src/drone_security/static/app.js`) and Python compilation (`python -m compileall -q src/drone_security scripts tests`) also pass. New tests exercise explicit frame-list sampling, legacy run-boundary migration, detector-load failure preservation, and deduplicated analyst evidence.

The local project database was not used for acceptance runs. The longer API replay is isolated in `tmp/acceptance_replay_measurement_20261203.sqlite3` and summarized in [`evidence/larger_interactive_replay_20261203.json`](evidence/larger_interactive_replay_20261203.json). The model comparison uses its own temporary databases, which are discarded after scoring; results and exact frame manifest remain in [`evidence/`](evidence/).

### Browser observations

A browser walkthrough on build `timeline-telemetry-13` verified run switching (image run, text run, and cumulative scope), Replay sequence preview, changed sampling step, the image source and box overlays, object and time search, selected-run evaluation, and analyst count/follow-up/abstention. For image run `d300443ed91042dd96c81860649d1c86`, the UI showed 14 indexed frames, 384 model candidate rows, zero zone events, and one explicitly simulated low-battery rule alert. The displayed class-aware F1 was 17.8%, matching the selected-run API result. Frame-index search for `car` returned 14 rows; time search at `08:30:04` returned source frame 184. The overlay view showed orange model boxes and separate green dataset boxes; boxes overlap densely and should be presented as candidates, not proof of correct detections. The analyst returned 241 car rows across 14 frames, applied follow-up context for a time question, and explicitly returned no matching fire records.

In this turn, the computer-use connector could read the browser page but reported direct browser access unavailable and rejected interaction with the browser window. The new longer replay was therefore exercised through the same local API routes used by the Replay page. That verifies the backend control path and values shown to the UI, but it is **not a fresh visual browser run** of the 62-frame result.

### Larger Replay acceptance run

The isolated API acceptance script first ran the authored text scenario, then replayed sequence `uav0000305_00000_v` from 184 source JPGs at frame step 3. It indexed **62 of 62 planned samples** at a one-second configured interval, with captions disabled and the explicitly simulated numeric profile attached by sample position. All 62 stored frames had that profile and had no zone/GPS. The text run stored 9 frames and 3 alerts; selected-run counts were 9 or 62 as appropriate, while All saved runs showed 71 frames.

The same acceptance pass returned 62 hits for object search, one exact source-frame-184 result, and 62 results for the run's time window. The analyst answered a car-count query, used follow-up context in a time-scoped follow-up, and abstained on fire detections. The image run's site-map status remained `unavailable`; the summary and audit endpoints returned run-scoped evidence. The Evaluation API scored exactly 62 frames from the selected run and returned F1 **0.166**.

The API server plus its child process peaked at **487.7 MB RSS** (83.8 MB baseline; sampled every 200 ms). Detector inference accumulated 132,843 ms, or **2,143 ms per frame on average**. Total replay wall time was 156 seconds. This cold-start CPU result is slower than the configured one-second sample interval; it does not meet a real-time throughput target. It is a more informative workload measurement than the earlier two-frame 484.8 MB smoke result, but it covers only one 62-frame replay.

## Real detector evaluation

Seven isolated image-only evaluations used CPU `hustvl/yolos-tiny`, frame step 3, confidence 0.35, captions disabled, and the same project evaluator. The local archive has 2,846 JPGs; 956 sampled frames had paired ground truth. Class-aware, one-to-one matching at IoU 0.5 produced TP 10,733, FP 28,939, FN 27,708, precision 0.271, recall 0.279, and F1 **0.275**. There were 42,764 raw candidates; 3,092 overlapping ignore-region candidates were excluded, leaving 39,672 scored predictions against 38,441 valid annotation boxes. Class-agnostic F1 was 0.348 and is only a localization diagnostic.

Per-sequence class-aware F1: `uav0000086_00000_v` 0.450 (156 frames), `uav0000117_02622_v` 0.259 (117), `uav0000137_00458_v` 0.401 (79), `uav0000182_00000_v` 0.161 (122), `uav0000268_05773_v` 0.078 (327), `uav0000305_00000_v` 0.166 (62), and `uav0000339_00001_v` 0.317 (93). The score and wide sequence spread do not support reliable object-recognition claims. A confidence sweep on these same frames peaked at F1 0.282 for thresholds 0.45 and 0.55; this is not independent threshold validation.

### Same-sample aerial-model comparison

Before inference, [`evidence/visdrone_model_comparison_holdout.json`](evidence/visdrone_model_comparison_holdout.json) fixed 61 source indices (2, 5, …, 182) from `uav0000305_00000_v`, disjoint by frame index from the earlier phase-0 every-third sample. Both models used the same JPGs, annotations, confidence 0.35, class mapping, ignore-region handling, and IoU 0.5 evaluator.

| Model | F1 | Precision | Recall | Mean detector time / frame | p95 detector time | Peak worker RSS |
|---|---:|---:|---:|---:|---:|---:|
| `hustvl/yolos-tiny` | 0.170 | 0.205 | 0.145 | 1,204 ms | 1,797 ms | 443.5 MB |
| `mshamrai/yolov8n-visdrone` at pinned revision `bc6c08293d86a8002ccf671d2149cb8ea83aee83` | 0.664 | 0.616 | 0.720 | 392 ms | 1,156 ms | 409.9 MB |

This is a promising **single-sequence screening result**, not evidence that the alternative is generally more accurate. The sequence was part of the earlier project evaluation, and the alternative checkpoint's training split relative to this local sequence has not been independently established. Do not present the 0.664 score as an untouched benchmark or as a production guarantee. The default detector was not changed based on this one slice. Raw counts, per-class results, model hash, latency and memory are in [`evidence/visdrone_model_comparison_results.json`](evidence/visdrone_model_comparison_results.json). The optional comparison script uses a pinned public checkpoint and optional Ultralytics dependency; it is not required to run the main app.

### Paired comparison across all seven sequences

After the single-sequence screen, a second manifest was fixed before inference for the six other local sequences. The pinned alternative checkpoint was evaluated on all **894** selected JPGs; baseline YOLOS records already existed for those exact source indices. Combined with the complementary predeclared 61-frame phase in `uav0000305_00000_v`, both models have now been scored on the same **955 frames** across all seven sequences, with the same annotation rows, threshold, coarse class mapping, ignore-region handling, and evaluator. The exact paired totals are in [`evidence/visdrone_paired_model_comparison_955.json`](evidence/visdrone_paired_model_comparison_955.json); the six-sequence manifest and raw results are retained separately.

| Model | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| YOLOS-Tiny | 10,734 | 28,903 | 27,665 | 0.271 | 0.280 | 0.275 |
| YOLOv8n VisDrone checkpoint | 17,023 | 7,553 | 21,376 | 0.693 | 0.443 | 0.541 |

The alternative scored higher F1 in every sampled sequence, ranging from 0.204 to 0.638. This is useful evidence for selecting a candidate model, but still **not independent validation**: the data is the same local VisDrone validation archive, and the checkpoint's training split is not documented in its model card. Its six-sequence 894-frame CPU run averaged 342 ms/frame, took 472 seconds including load, and sampled process RSS peaked at 601 MB. It improves measured precision and recall over YOLOS on this sample but still misses many annotation boxes. Do not claim field accuracy or real-time performance. The app default remains YOLOS until model provenance and license implications are reviewed. The model card reports OpenRAIL and a self-reported mAP value, while Ultralytics documents its AGPL-3.0 option; the optional package and checkpoint are not bundled with the core app.

The earlier captions-enabled 13-frame pilot took 751.05 seconds overall and produced three low-information captions. Captioning remains opt-in. Detector-derived descriptions provide the actual stored candidate labels/counts but inherit the detector's weak accuracy; they are not scene understanding.

## Acceptance cases

| Area | Acceptance | Result |
|---|---|---|
| Legacy migration | Preserve old rows, assign a source-mode legacy group, mark unknown boundaries | Passed a fresh SQLite migration-fixture test; rows and unknown-boundary metadata persisted |
| Text scenario | Stream configured records and trigger deterministic configured rules | Passed unit/API checks; isolated acceptance run produced 9 frames and 3 alerts |
| Run selector and cumulative scope | Switch selected runs and All saved runs | Browser walkthrough passed earlier (image/text/all); new API acceptance returned 62 image, 9 text, 71 cumulative frames |
| JPG sequence source | Discover actual source images and counts; preview without inference | Passed in prior browser walkthrough; source is ordered JPG files, not MP4/live camera |
| Sampling | Step selects ordered available frames and appends final frame; support explicit fixed evaluation sample | Seven-sequence step-3 result passed (956 frames); API step-3 acceptance indexed 62/62; new explicit index tests pass |
| Replay controls | Change step/confidence/caption choice and persist settings | Browser step-15 run passed previously; step-3/profile API acceptance passed; captions off skips the caption model |
| Telemetry timeline | Attach source-labeled simulated numeric values to image samples with no GPS/zone | Browser and API observations plus 32-test suite passed; 62/62 rows were sample-position aligned, no zone/GPS |
| Replay receipt | Return run ID and planned count; record errors and status | Browser step-15 run and isolated API step-3 run returned complete receipts (14 and 62 frames respectively) |
| Frame provenance | Show run/source frame/sample/model/latency and source image | Browser frame detail inspected; API acceptance returned exact source-frame search result |
| Prediction/annotation separation | Keep model candidates separate from dataset annotations | Automated tests passed; browser overlay showed visibly separate candidate and annotation styles |
| Overlay alignment | Render source image with box overlays | Visually inspected in earlier browser walkthrough; the dense 14-frame sample image had many overlapping boxes. No screenshot artifact was retained |
| Selected-run evaluation | Score only persisted predictions and annotations in selected image run | Browser F1 17.8% matched API on 14-frame run; larger API run scored its 62 frames at F1 0.166 |
| Model fallback | Preserve source frame and warning if detector load fails | New automated test passed: one source frame stored, zero detections, explicit unavailable warning |
| Search | Search by object, exact source frame, and time window within selected scope | Browser car/time search passed; larger API run returned 62 object hits, exact frame 184, and 62 time-window hits |
| Analyst | Answer stored counts, use follow-up context, abstain for missing evidence | Browser count/follow-up/fire abstention passed; API acceptance repeated all three, follow-up flag true |
| Agent implementation | LangChain tool wrappers and evidence-bound recommendations | `StructuredTool` calls and evidence were verified. Routing is deterministic, with no LLM/full generative LangChain agent; this limitation is explicit in UI/docs |
| Map boundary | Do not assign image observations to a property without location context | Image run returns `unavailable`; no GPS/zone added; API acceptance passed |
| Text rules | Midnight loitering, vehicle re-entry, smoke/low-battery rules and no alert spam | Automated midnight, repeat-entry and safety tests passed; authored scenario is labelled simulated |
| Caption quality | Keep low-information output separate and never use it as alert evidence | Low-information captions observed and reported; captioning opt-in; not solved as a quality problem |
| Audit and summary | Run-linked audit rows and evidence-based summary | Larger API run returned 147 run-linked audit rows and database-derived summary |
| SQLite scale benchmark | 10k/100k synthetic inserts and indexed-vs-full-scan query comparison | Passed; figures are database-only and are not end-to-end inference throughput |
| Larger replay resources | Measure latency and memory beyond two frames | Passed for one 62-frame app-path replay: peak 487.7 MB, mean YOLOS latency 2,143 ms/frame, elapsed 156 s; not a stress test |
| Paired aerial model comparison | Compare another detector on predeclared source frames with identical evaluator | Completed on 955 same frames across all seven sequences: YOLOS F1 0.275 vs alternative F1 0.541. Checkpoint training split unknown; not independent validation. Alternative mean 342 ms/frame and 601 MB process peak on the six-sequence run. |

## Remaining before a complete submission

1. **Fresh visual check of the 62-frame run:** this chat's browser connector was unavailable during the latest replay. The backend/API acceptance passed and an earlier browser run passed, but please open the 62-frame run in the local dashboard and visually confirm Replay timeline and Evaluation if you want a fresh screenshot-level confirmation.
2. **Human voiceover recordings:** the assignment requires narrated screen recordings. The demo script is prepared, but no recording has been made. The user must record and provide the links/files; the final report should cite those actual recordings.
3. **Final report PDF:** the report content can be updated with verified results now, but without actual video references it must remain marked as a draft. Finalize after the voiceover recordings exist.
4. **Perception quality:** YOLOS pooled F1 is 0.275 and captions were low-information. The alternative checkpoint scored F1 0.541 on a paired 955-frame sample, but the training split is unknown and this is not independent validation. A verified holdout or another independently sourced aerial dataset is required before claiming reliable performance or adopting it as the default.
5. **Agent wording:** the product uses LangChain `StructuredTool` wrappers and a deterministic planner, not a full LLM LangChain agent. This is a documented trade-off, but it may cost marks if the evaluator expects a conventional LLM-backed agent.
6. The user explicitly reserved private GitHub setup and collaborator invitation for themselves; those are outside this work.

The ordered JPG source and simulated numeric profile are appropriate for a frame-pipeline prototype, but they do not demonstrate MP4 decoding, live video, or synchronized real-flight telemetry. Keep these boundaries visible in the demo and report.
