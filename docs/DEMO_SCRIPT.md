# Assignment demo run-of-show

This is a voiceover recording plan, not a completed recording. The prepared demo database contains actual local inference and authored simulation runs created before recording, so the audience does not wait for the 62-frame CPU replay. Identify these results as precomputed in the narration. Do not call the JPG sequence an MP4/live feed, the simulated telemetry real telemetry, or candidate detections confirmed events.

## Prepared runs

Run `scripts/run_precomputed_demo.ps1` in PowerShell to launch the local app at `http://127.0.0.1:8001` against `tmp/precomputed_demo/drone_security_demo.sqlite3`. It uses an isolated database and audit journal containing only these two completed runs:

- Image replay: `d512a880c37144498cd1bc5a7e417b28`, sequence `uav0000305_00000_v`, 184 source JPGs, step 3, 62 indexed samples, YOLOS-Tiny, simulated numeric telemetry, no zones/GPS, 1,534 candidate rows, 1 simulated low-battery rule alert, 0 zone events, selected-run F1 0.166.
- Authored text scenario: `f36a046e192d41cfa2b99a5512889777`, 9 records, 3 authored-rule alerts.
- All saved runs: 71 frames total. The runs stay isolated in the demo database; the existing project database is not reset or changed.

These runs are precomputed for a responsive walkthrough. The script does not run model inference. The dashboard's run labels and evidence are stored in SQLite and can be cross-checked in Run history.

## 1. Product, scope, and source distinction

**Show:** Overview, selected-run dropdown, run summary, Run history, then switch between the image run, text run, and All saved runs.

**Voiceover:** “The dashboard reads saved runs from an isolated demo database. The image run comes from ordered JPG files in a local drone-view dataset; it is not a live camera or MP4. The separate text run is an authored scenario. Run scope changes the records shown across the pages, while All saved runs is explicitly cumulative.”

Clarify that illustrations are interface artwork. A count of model rows is not a count of unique identities, and a summary describes stored evidence rather than an independently verified scene.

## 2. Authored scenario and rules

**Show:** Select the text run, then Replay or Alert log; open an alert's linked frame and source record.

**Voiceover:** “This 9-record input is a hand-authored scenario with simulated zones and telemetry. The 3 alerts are deterministic Python rule outputs over those fixture records. They demonstrate the rule path; they are not computer-vision findings.”

If the midnight loitering example is visible, name its source as the authored scenario record and read the exact timestamp shown. Do not present it as a detected person in the JPG footage.

## 3. JPG replay, provenance, and simulated profile

**Show:** Select the precomputed image run. Open Replay timeline and a frame detail. Show the sequence name, source JPG/frame index, sample position, run ID, detector name and latency, simulated-profile disclosure, generated replay time, and absence of map location.

**Voiceover:** “The dataset contains numbered JPG images and annotation text. The earlier run sampled every third available source frame and stored 62 of 62 planned samples from 184 source images. The optional battery and altitude values come from an authored simulation and are aligned by sample position, not synchronized to a flight clock. No GPS or property zone is present, so this run is unlocated.”

Explain that selecting a different frame step affects a new run only. This demo run's stored settings remain fixed and its results were generated before recording.

## 4. Candidate boxes and measured quality

**Show:** Open a frame with detector candidates and separate dataset annotations; then open Evaluation for the same selected image run. Keep the selected run visible.

**Voiceover:** “Orange boxes are YOLOS-Tiny model candidates; green boxes are dataset annotations used as evaluation labels. They are stored separately. On these 62 sampled frames, class-aware matching at IoU 0.5 gives F1 0.166. That is weak performance and should not be interpreted as reliable recognition. A candidate label is not a confirmed observation.”

Source frame 184 is a concrete example: the stored model produced 31 candidate boxes (25 car and 6 person). These are outputs to inspect, not verified scene facts. Do not claim the evaluation is the model's general accuracy.

The broader seven-sequence paired model comparison used 955 identical JPGs for both models. YOLOS scored F1 0.275; the alternative aerial checkpoint scored 0.541, with higher F1 in each sampled sequence group. The alternate result is promising but not independent validation: the checkpoint's training split relative to these validation frames is unknown, and the model still missed 21,376 annotation boxes. Its six-sequence CPU pass averaged 342 ms/frame and sampled 601 MB process RSS. It was not promoted to the app default. Explain these details only if the recording includes the QA/model comparison section.

## 5. Evidence search and analyst

**Show:** Search `car`, search exact source frame `184`, and use a time window. Ask the analyst “How many car detections were indexed?”, follow up with a time-specific question, then ask for fire detections.

**Voiceover:** “Search operates on the selected run's stored rows. The analyst uses bounded LangChain StructuredTools and a deterministic router, not a generative LLM agent. It reports 824 stored car records across 62 frames; those are repeated frame-level rows, not unique tracked vehicles. The follow-up is scoped to the conversation and run. The fire query returns no matching evidence, so the analyst abstains.”

Show the linked frame/evidence sample and the explicit statement that the boxes are model candidates. Do not describe `StructuredTool` wrappers as a full autonomous LangChain agent.

## 6. Performance and limits

**Show:** QA report or a simple prepared results slide if available; optionally show the measured image run summary and Run history.

**Voiceover:** “On this cold-start 62-frame CPU run, detector time averaged 2.143 seconds per frame, total replay took 156 seconds, and sampled API server-process memory peaked at 487.7 MB from an 83.8 MB baseline. The run used a one-second configured interval, so inference did not keep pace with that interval. This is one replay measurement, not a stress test.”

Close with the boundary: no source capture clock, synchronized flight telemetry, property map, live feed, or zone context is present in VisDrone. The prototype can demonstrate the end-to-end evidence workflow on local frames; detection quality and strict full-agent compliance remain open technical risks.

## Recording checklist

- Start the prepared database and check the API/UI build and database identity before recording.
- Make a fresh visual check of run switching, timeline, boxes, selected-run Evaluation, search, follow-up context, and abstention.
- Record the required voiceover screen demonstrations. Watch the saved files through and ensure every spoken claim matches the visible UI or cited JSON evidence.
- State which runs and model measurements were precomputed.
- Keep the actual recording paths or links. Update [`FINAL_REPORT_DRAFT.md`](FINAL_REPORT_DRAFT.md) with those exact references, then render the final submission PDF.
- The model comparison uses optional `ultralytics==8.4.226` and is not required to run this prepared demo. Review upstream model/package terms before redistributing weights or building a distributed product.
