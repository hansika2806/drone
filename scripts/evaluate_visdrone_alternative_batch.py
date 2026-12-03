from __future__ import annotations

import hashlib
import json
import math
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

import psutil

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from compare_visdrone_models import (  # noqa: E402
    ALTERNATIVE_REVISION,
    VisDroneYoloV8Detector,
    _download_alternative_weights,
)
from drone_security.audit import EventStore  # noqa: E402
from drone_security.pipeline import DroneSecurityPipeline  # noqa: E402
from drone_security.storage import FrameDatabase  # noqa: E402
from drone_security.video_replay import VideoReplayRunner  # noqa: E402
from drone_security.visdrone import VisDroneArchive  # noqa: E402


MANIFEST = PROJECT_ROOT / "docs/evidence/visdrone_additional_sequences_manifest.json"
OUTPUT = PROJECT_ROOT / "docs/evidence/visdrone_additional_sequences_results.json"
PARTIAL_OUTPUT = PROJECT_ROOT / "docs/evidence/visdrone_additional_sequences_partial.json"


def aggregate(metrics: list[dict]) -> dict:
    totals = {
        key: sum(int(item.get(key, 0)) for item in metrics)
        for key in ("frames_evaluated", "prediction_boxes", "annotation_boxes", "true_positives", "false_positives", "false_negatives")
    }
    tp, fp, fn = totals["true_positives"], totals["false_positives"], totals["false_negatives"]
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    totals.update({
        "precision": precision,
        "recall": recall,
        "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
    })
    return totals


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if not manifest.get("declared_before_inference"):
        raise ValueError("Refusing inference because the sequence manifest was not predeclared")
    if manifest.get("alternative_model_revision") != ALTERNATIVE_REVISION:
        raise ValueError("Manifest does not pin the evaluator's model revision")
    if OUTPUT.exists():
        raise FileExistsError(f"Refusing to overwrite prior comparison evidence: {OUTPUT}")

    threshold = float(manifest["confidence_threshold"])
    iou = float(manifest["iou_threshold"])
    weights = _download_alternative_weights()
    digest = hashlib.sha256(weights.read_bytes()).hexdigest()
    detector = VisDroneYoloV8Detector(weights, threshold)
    archive = VisDroneArchive(PROJECT_ROOT / "VisDrone2019-VID-val")
    process = psutil.Process()
    started_all = time.monotonic()
    peak_rss = process.memory_info().rss
    sample_count = 0
    sequence_results = []
    if PARTIAL_OUTPUT.exists():
        partial = json.loads(PARTIAL_OUTPUT.read_text(encoding="utf-8"))
        if partial.get("manifest") != manifest or partial.get("weights_sha256") != digest:
            raise ValueError("Existing partial comparison does not match the fixed manifest and checkpoint")
        sequence_results = list(partial.get("sequence_results", []))
        expected_names = {item["sequence"] for item in manifest["sequences"]}
        if not {entry["sequence"] for entry in sequence_results} <= expected_names:
            raise ValueError("Partial comparison contains a sequence outside the manifest")
        sample_count = sum(int(entry["metrics"].get("frames_evaluated", 0)) for entry in sequence_results)
        print(f"resuming with {len(sequence_results)} completed sequence checkpoint(s)", flush=True)

    with tempfile.TemporaryDirectory(prefix="flytbase-visdrone-alternative-batch-") as temp_dir:
        work = Path(temp_dir)
        database = FrameDatabase(work / "evaluation.sqlite3")
        audit = EventStore(work / "evaluation.jsonl")
        runner = VideoReplayRunner(archive, DroneSecurityPipeline(database, audit), audit, detector=detector)

        for item in manifest["sequences"]:
            sequence = item["sequence"]
            if any(entry["sequence"] == sequence for entry in sequence_results):
                continue
            indices = list(item["sampled_source_frame_indices"])
            initial = runner.start(
                sequence,
                interval_seconds=0.0,
                frame_step=3,
                confidence_threshold=threshold,
                caption_enabled=False,
                sampled_frame_indices=indices,
            )
            if initial.get("error"):
                raise RuntimeError(f"Could not start {sequence}: {initial['error']}")
            run_id = initial["run_id"]
            deadline = time.monotonic() + 900
            while runner.status().get("running") and time.monotonic() < deadline:
                try:
                    peak_rss = max(peak_rss, process.memory_info().rss)
                except psutil.Error:
                    pass
                time.sleep(0.1)
            status = runner.status()
            if status.get("running"):
                runner.stop()
                raise TimeoutError(f"Alternative replay exceeded 900 seconds on {sequence}")
            if status.get("run_status") != "complete":
                raise RuntimeError(f"Alternative replay failed for {sequence}: {status}")

            frames = database.list_frames(
                limit=len(indices) + 1,
                run_id=run_id,
                source_mode="image_inference",
            )
            if len(frames) != len(indices):
                raise RuntimeError(f"{sequence}: stored {len(frames)} frames, expected {len(indices)}")
            metrics = database.detection_metrics(iou_threshold=iou, run_id=run_id)
            latencies = [float(row["detector_ms"]) for row in frames if row.get("detector_ms") is not None]
            sequence_results.append({
                "sequence": sequence,
                "source_frame_count": int(item["source_frame_count"]),
                "sampled_frames_expected": len(indices),
                "sampled_frames_indexed": len(frames),
                "status": status.get("run_status"),
                "metrics": metrics,
                "detector_latency_ms": {
                    "mean": mean(latencies) if latencies else None,
                    "p95": sorted(latencies)[max(0, math.ceil(0.95 * len(latencies)) - 1)] if latencies else None,
                    "count": len(latencies),
                },
            })
            sample_count += len(frames)
            PARTIAL_OUTPUT.write_text(json.dumps({
                "manifest": manifest,
                "weights_sha256": digest,
                "sequence_results": sequence_results,
            }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"completed {sequence}: {len(frames)} frames; F1={metrics.get('f1'):.3f}", flush=True)

    elapsed = time.monotonic() - started_all
    baseline_by_sequence = {}
    for item in manifest["sequences"]:
        baseline_path = PROJECT_ROOT / "docs/evidence" / f"visdrone_{item['sequence']}_step3.json"
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        baseline_by_sequence[item["sequence"]] = baseline["evaluation_iou_0_5"]

    alternative_metrics = aggregate([entry["metrics"] for entry in sequence_results])
    yolos_metrics = aggregate(list(baseline_by_sequence.values()))
    output = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "manifest_path": str(MANIFEST.relative_to(PROJECT_ROOT)),
        "manifest": manifest,
        "model": f"mshamrai/yolov8n-visdrone@{ALTERNATIVE_REVISION}",
        "weights_sha256": digest,
        "runtime": {"python": sys.version, "platform": sys.platform},
        "comparison": {
            "scope": "All six sequences not used in the earlier 61-frame comparison, using the same source indices, annotations, coarse class mapping, confidence threshold and evaluator as the prior YOLOS step-3 sample.",
            "yolos_tiny_baseline_existing_runs": yolos_metrics,
            "alternative_model_new_runs": alternative_metrics,
            "paired_f1_difference": round(alternative_metrics["f1"] - yolos_metrics["f1"], 6),
            "per_sequence": [
                {
                    **entry,
                    "yolos_tiny_baseline": baseline_by_sequence[entry["sequence"]],
                    "f1_difference": round(entry["metrics"]["f1"] - baseline_by_sequence[entry["sequence"]]["f1"], 6),
                }
                for entry in sequence_results
            ],
        },
        "resources": {
            "elapsed_seconds_including_model_load": round(elapsed, 3),
            "mean_detector_latency_ms_per_frame": round(sum(
                entry["detector_latency_ms"]["mean"] * entry["detector_latency_ms"]["count"]
                for entry in sequence_results
                if entry["detector_latency_ms"]["mean"] is not None
            ) / sample_count, 3),
            "sampled_peak_process_rss_mb": round(peak_rss / (1024 * 1024), 1),
            "rss_sampling_interval_ms": 100,
            "sampled_frames": sample_count,
        },
        "limitations": [
            "This comparison uses the same six sequences and source-frame indices previously evaluated with YOLOS-Tiny; the alternative checkpoint has not previously been run on them in this project, but they are not a new dataset split.",
            "The alternative checkpoint's training data and overlap with these validation frames have not been independently established; do not interpret this as leakage-free validation or a deployment guarantee.",
            "Results use the project's fixed coarse label mapping and ignore-aware class-aware IoU evaluator; they are not fine-grained ten-class VisDrone metrics.",
            "Memory is sampled process RSS in one local CPU run, not a stress test or whole-system resource measurement.",
        ],
    }
    OUTPUT.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    PARTIAL_OUTPUT.unlink(missing_ok=True)
    print(json.dumps({"output": str(OUTPUT.relative_to(PROJECT_ROOT)), "comparison": output["comparison"], "resources": output["resources"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
