from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import psutil

ROOT = Path(__file__).resolve().parents[1]
SEQUENCE = "uav0000305_00000_v"
STEP = 3
BASE_PORT = 8791
OUT = ROOT / "docs" / "evidence" / "larger_interactive_replay_20261203.json"
DB = ROOT / "tmp" / "acceptance_replay_measurement_20261203.sqlite3"
AUDIT = ROOT / "tmp" / "acceptance_replay_measurement_20261203.jsonl"
LOG = ROOT / "tmp" / "acceptance_replay_measurement_20261203_server.log"


def request_json(base: str, path: str, payload: dict[str, Any] | None = None) -> Any:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        base + path,
        data=body,
        headers={"Content-Type": "application/json"} if body is not None else {},
        method="POST" if body is not None else "GET",
    )
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code} {path}: {detail}") from exc


def descendants_rss_mb(pid: int) -> int:
    total = 0
    try:
        root = psutil.Process(pid)
        processes = [root, *root.children(recursive=True)]
    except psutil.Error:
        return 0
    for process in processes:
        try:
            total += int(process.memory_info().rss)
        except psutil.Error:
            continue
    return total


def check(name: str, condition: bool, evidence: Any = None) -> dict[str, Any]:
    return {"name": name, "passed": bool(condition), "evidence": evidence}


def main() -> int:
    ROOT.joinpath("tmp").mkdir(exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if DB.exists() or AUDIT.exists():
        raise RuntimeError("Acceptance output path already exists; refusing to reuse a prior test database")

    env = {
        **os.environ,
        "DRONE_SECURITY_DB_PATH": str(DB),
        "DRONE_SECURITY_AUDIT_PATH": str(AUDIT),
    }
    port = BASE_PORT
    while True:
        base = f"http://127.0.0.1:{port}"
        log = LOG.open("w", encoding="utf-8")
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "drone_security.api:app", "--app-dir", "src",
             "--host", "127.0.0.1", "--port", str(port), "--no-access-log"],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        ready = False
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and process.poll() is None:
            try:
                request_json(base, "/api/status")
                ready = True
                break
            except (URLError, TimeoutError, OSError, RuntimeError):
                time.sleep(0.25)
        if ready:
            break
        process.terminate()
        process.wait(timeout=10)
        log.close()
        text = LOG.read_text(encoding="utf-8", errors="replace")
        if "address already in use" in text.lower() and port < BASE_PORT + 10:
            port += 1
            continue
        raise RuntimeError(f"Local API failed to start:\n{text[-8000:]}")

    peak_bytes = 0
    baseline_bytes = descendants_rss_mb(process.pid)
    samples = 0
    launched_at = datetime.now(timezone.utc).isoformat()
    try:
        profiles = request_json(base, "/api/telemetry/profiles")
        profile = next((item for item in profiles if item.get("id") == "night_watch_numeric"), None)
        if profile is None:
            raise RuntimeError("Expected the authored numeric-only telemetry profile was not available")

        text_initial = request_json(base, "/api/simulation/start", {"interval_seconds": 0.1})
        text_run_id = text_initial["run_id"]
        text_deadline = time.monotonic() + 20
        text_status = None
        while time.monotonic() < text_deadline:
            current = request_json(base, "/api/status?run_id=" + text_run_id)
            text_status = current["simulation"]
            if not text_status.get("running"):
                break
            time.sleep(0.1)
        if not text_status or text_status.get("running"):
            raise TimeoutError("Text scenario did not finish in 20 seconds")

        started = request_json(base, "/api/video/start", {
            "sequence": SEQUENCE,
            "interval_seconds": 1.0,
            "frame_step": STEP,
            "confidence_threshold": 0.35,
            "caption_enabled": False,
            "telemetry_profile_id": profile["id"],
        })
        image_run_id = started["run_id"]
        replay_start = time.monotonic()
        last_status: dict[str, Any] = {}
        deadline = replay_start + 600
        while time.monotonic() < deadline:
            current_rss = descendants_rss_mb(process.pid)
            peak_bytes = max(peak_bytes, current_rss)
            samples += 1
            status_payload = request_json(base, "/api/status?run_id=" + image_run_id)
            last_status = status_payload["video"]
            if not last_status.get("running"):
                break
            time.sleep(0.2)
        if last_status.get("running"):
            request_json(base, "/api/video/stop", {})
            raise TimeoutError("Image replay did not complete in 600 seconds")
        elapsed = time.monotonic() - replay_start

        run_list = request_json(base, "/api/runs?limit=50")
        text_run = next(item for item in run_list if item["run_id"] == text_run_id)
        image_run = next(item for item in run_list if item["run_id"] == image_run_id)
        frames = request_json(base, "/api/frames?limit=200&run_id=" + image_run_id + "&source_mode=image_inference")
        if not frames:
            raise RuntimeError("Completed image run has no frame rows")
        first_ts = min(row["ts"] for row in frames)
        last_ts = max(row["ts"] for row in frames)
        metrics_ui = request_json(base, "/api/evaluation/detections?run_id=" + image_run_id)
        selected_status = request_json(base, "/api/status?run_id=" + image_run_id)
        text_scoped_status = request_json(base, "/api/status?run_id=" + text_run_id)
        cumulative_status = request_json(base, "/api/status")

        object_search = request_json(
            base,
            "/api/frames?limit=200&q=car&run_id=" + image_run_id + "&source_mode=image_inference",
        )
        exact_source_search = request_json(
            base,
            "/api/frames?limit=10&q=source%20frame%20184&run_id=" + image_run_id + "&source_mode=image_inference",
        )
        time_search = request_json(
            base,
            "/api/search?" + urlencode({
                "q": "car", "start": first_ts, "end": last_ts, "run_id": image_run_id,
            }),
        )["frames"]
        conversation_id = "acceptance-run-" + image_run_id
        count_answer = request_json(base, "/api/agent/query", {
            "question": "How many car detections were indexed?",
            "run_id": image_run_id,
            "conversation_id": conversation_id,
        })
        latest_time = last_ts[11:16]
        follow_up = request_json(base, "/api/agent/query", {
            "question": f"What about them at {latest_time}?",
            "run_id": image_run_id,
            "conversation_id": conversation_id,
        })
        abstention = request_json(base, "/api/agent/query", {
            "question": "How many fire detections were indexed?",
            "run_id": image_run_id,
            "conversation_id": conversation_id,
        })
        map_image = request_json(base, "/api/site-map?run_id=" + image_run_id)
        audit_rows = request_json(base, "/api/audit?limit=300&run_id=" + image_run_id)
        summary = request_json(base, "/api/run-summary?run_id=" + image_run_id)

        telemetered = [row for row in frames if row.get("telemetry_source") == f"simulated_profile:{profile['id']}"]
        no_zone_gps = all(row.get("zone") is None and row.get("drone_lat") is None and row.get("drone_lon") is None for row in frames)
        expected_frames = int(started["total"])
        measured_metrics = {
            key: metrics_ui.get(key)
            for key in ("frames_evaluated", "prediction_boxes", "annotation_boxes", "true_positives", "false_positives", "false_negatives", "precision", "recall", "f1", "iou_threshold")
        }
        detector_latency = last_status.get("timings", {}).get("detector_inference_ms_total")
        checks = [
            check("text scenario completes as an isolated run", text_run.get("status") == "complete" and text_run.get("frame_count") == 9,
                  {"run_id": text_run_id, "frames": text_run.get("frame_count"), "alerts": text_run.get("alert_count")}),
            check("changed frame step creates the expected sampled count", image_run.get("status") == "complete" and len(frames) == expected_frames and expected_frames == 62,
                  {"run_id": image_run_id, "source_frames": image_run.get("metadata", {}).get("source_frame_count"), "frame_step": STEP, "expected": expected_frames, "indexed": len(frames)}),
            check("all indexed image samples carry simulated telemetry with no location", len(telemetered) == expected_frames and no_zone_gps,
                  {"telemetry_rows": len(telemetered), "profile": profile, "all_zone_gps_absent": no_zone_gps}),
            check("selected-run and cumulative frame scopes differ correctly", selected_status["counts"]["frames"] == expected_frames and text_scoped_status["counts"]["frames"] == 9 and cumulative_status["counts"]["frames"] == expected_frames + 9,
                  {"image_selected": selected_status["counts"]["frames"], "text_selected": text_scoped_status["counts"]["frames"], "all_saved": cumulative_status["counts"]["frames"]}),
            check("object, exact-source-frame, and time-window search return evidence", bool(object_search) and any(row.get("source_frame") == 184 for row in exact_source_search) and bool(time_search),
                  {"object_hits": len(object_search), "source_frame_184_hits": len(exact_source_search), "time_window_hits": len(time_search)}),
            check("analyst answers from tools, applies follow-up context, and abstains", count_answer.get("tool") and follow_up.get("context_applied") is True and "no matching" in abstention.get("answer", "").lower(),
                  {"count_tool": count_answer.get("tool"), "count_answer": count_answer.get("answer"), "follow_up_tool": follow_up.get("tool"), "follow_up_context_applied": follow_up.get("context_applied"), "abstention": abstention.get("answer")}),
            check("image run remains unlocated and audit/summary evidence exists", map_image.get("location_status") == "unavailable" and bool(audit_rows) and bool(summary.get("sentence")),
                  {"map_location_status": map_image.get("location_status"), "audit_events": len(audit_rows), "summary": summary.get("sentence")}),
            check("evaluation endpoint scores exactly the selected run's image frames", metrics_ui.get("frames_evaluated") == expected_frames and metrics_ui.get("run_id") == image_run_id,
                  measured_metrics),
        ]
        result = {
            "created_at_utc": launched_at,
            "test_type": "isolated local API replay exercising the same controls and backend path used by the Replay page; browser UI itself was not automated in this run",
            "database_path": str(DB.relative_to(ROOT)),
            "audit_path": str(AUDIT.relative_to(ROOT)),
            "api_build": selected_status.get("build_id"),
            "project_default_database": selected_status.get("database", {}).get("project_default"),
            "text_run_id": text_run_id,
            "image_run_id": image_run_id,
            "image_sequence": SEQUENCE,
            "source_frames": image_run.get("metadata", {}).get("source_frame_count"),
            "frame_step": STEP,
            "sampled_frames": expected_frames,
            "interval_seconds": 1.0,
            "caption_enabled": False,
            "telemetry_profile": profile,
            "simulation_timestamp_start": first_ts,
            "simulation_timestamp_end": last_ts,
            "elapsed_seconds": round(elapsed, 3),
            "memory": {
                "baseline_process_tree_rss_mb": round(baseline_bytes / (1024 * 1024), 1),
                "peak_process_tree_rss_mb": round(peak_bytes / (1024 * 1024), 1),
                "sampling_interval_ms": 200,
                "samples": samples,
                "scope": "API server process plus descendants; excludes browser, model cache disk, and other applications.",
            },
            "detector_latency_total_ms": detector_latency,
            "detector_latency_mean_ms": round(float(detector_latency or 0) / max(1, expected_frames), 2),
            "evaluation": measured_metrics,
            "checks": checks,
            "status": "passed" if all(item["passed"] for item in checks) else "partial",
            "limitations": [
                "This is a local API acceptance replay with the same server endpoints used by the UI; it is not a fresh visual browser interaction.",
                "The dataset contains ordered JPGs. Replay timestamps and telemetry alignment are synthetic; they are not source capture time or real flight telemetry.",
                "Detector evaluation reflects one sampled sequence and the selected run only.",
            ],
        }
        OUT.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["status"] == "passed" else 2
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        log.close()


if __name__ == "__main__":
    raise SystemExit(main())
