from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path
from statistics import mean
from time import monotonic, sleep
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from drone_security.audit import EventStore
from drone_security.pipeline import DroneSecurityPipeline
from drone_security.storage import FrameDatabase
from drone_security.video_replay import VideoReplayRunner
from drone_security.visdrone import VisDroneArchive


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[position]


def list_run_frames(database: FrameDatabase, run_id: str, page_size: int = 200) -> list[dict[str, Any]]:
    """Read every frame in a run without inheriting the dashboard page-size cap."""
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = database.list_frames(
            limit=page_size,
            offset=offset,
            run_id=run_id,
            source_mode="image_inference",
        )
        rows.extend(page)
        if len(page) < page_size:
            return rows
        offset += len(page)


def evaluate(args: argparse.Namespace) -> dict[str, Any]:
    archive = VisDroneArchive(PROJECT_ROOT / "VisDrone2019-VID-val")
    available = {item["name"] for item in archive.sequences()}
    if args.sequence not in available:
        raise ValueError(f"Unknown sequence {args.sequence!r}; available sequences: {sorted(available)}")

    started = monotonic()
    with tempfile.TemporaryDirectory(prefix="flytbase-visdrone-eval-") as temporary:
        work = Path(temporary)
        database = FrameDatabase(work / "evaluation.sqlite3")
        audit = EventStore(work / "evaluation.jsonl")
        pipeline = DroneSecurityPipeline(database, audit)
        runner = VideoReplayRunner(archive, pipeline, audit)
        initial = runner.start(
            args.sequence,
            interval_seconds=0.0,
            frame_step=args.frame_step,
            confidence_threshold=args.confidence,
            caption_enabled=args.enable_caption,
        )
        run_id = initial["run_id"]
        deadline = monotonic() + args.timeout_seconds
        while runner.status().get("running") and monotonic() < deadline:
            sleep(0.1)
        status = runner.status()
        if status.get("running"):
            runner.stop()
            raise TimeoutError(f"Replay exceeded {args.timeout_seconds} seconds")

        frames = list_run_frames(database, run_id)
        expected_count = status.get("total")
        count_matches_expected = (
            len(frames) == int(expected_count) if expected_count is not None else None
        )
        if status.get("run_status") == "complete" and count_matches_expected is False:
            raise RuntimeError(
                f"Completed replay indexed {len(frames)} frames; expected {expected_count}"
            )
        detector_latencies = [float(row["detector_ms"]) for row in frames if row.get("detector_ms") is not None]
        caption_latencies = [float(row["caption_ms"]) for row in frames if row.get("caption_ms") is not None]
        caption_statuses: dict[str, int] = {}
        for row in frames:
            caption_status = row.get("caption_status")
            if caption_status:
                caption_statuses[str(caption_status)] = caption_statuses.get(str(caption_status), 0) + 1

        confidence_floors = sorted({
            args.confidence,
            *(threshold for threshold in (0.45, 0.55, 0.65, 0.75, 0.85) if threshold > args.confidence),
        })
        threshold_sweep = []
        for floor in confidence_floors:
            metrics = database.detection_metrics(iou_threshold=0.5, run_id=run_id, min_confidence=floor)
            threshold_sweep.append({
                "confidence_floor": floor,
                "prediction_boxes": metrics["prediction_boxes"],
                "ignored_prediction_boxes": metrics["ignored_prediction_boxes"],
                "precision": metrics["precision"],
                "recall": metrics["recall"],
                "f1": metrics["f1"],
                "class_agnostic_f1": database.detection_metrics(
                    iou_threshold=0.5, run_id=run_id, min_confidence=floor, class_agnostic=True,
                )["f1"],
            })

        result = {
            "run_id": run_id,
            "sequence": args.sequence,
            "source_frames": status.get("source_frame_count"),
            "sampled_frames_expected": status.get("total"),
            "sampled_frames_indexed": len(frames),
            "indexed_sample_count_matches_expected": count_matches_expected,
            "latency_sampled_frames": len(detector_latencies),
            "frame_step": args.frame_step,
            "confidence_threshold": args.confidence,
            "caption_enabled": args.enable_caption,
            "status": status.get("run_status"),
            "models": status.get("models"),
            "warnings": status.get("warnings", []),
            "stage_timings": status.get("timings", {}),
            "caption_status_counts": caption_statuses,
            "detector_latency_ms": {
                "mean": mean(detector_latencies) if detector_latencies else None,
                "p95": percentile(detector_latencies, 0.95),
            },
            "caption_latency_ms": {
                "mean": mean(caption_latencies) if caption_latencies else None,
                "count": len(caption_latencies),
            },
            "evaluation_iou_0_5": database.detection_metrics(iou_threshold=0.5, run_id=run_id),
            "class_agnostic_evaluation_iou_0_5": database.detection_metrics(
                iou_threshold=0.5, run_id=run_id, class_agnostic=True,
            ),
            "stored_candidate_threshold_sweep_iou_0_5": threshold_sweep,
            "elapsed_seconds": round(monotonic() - started, 2),
            "scope_note": "One annotated sequence at the stated sampling interval; this is a pilot measurement, not a dataset-wide accuracy claim.",
        }
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a temporary, isolated annotated VisDrone evaluation.")
    parser.add_argument("--sequence", default="uav0000117_02622_v")
    parser.add_argument("--frame-step", type=int, default=30)
    parser.add_argument("--confidence", type=float, default=0.35)
    parser.add_argument("--timeout-seconds", type=float, default=900)
    parser.add_argument("--enable-caption", action="store_true", help="Run the CPU caption model on selected key frames (can be very slow).")
    parser.add_argument("--output", type=Path, help="Optional path for the raw JSON evaluation result.")
    args = parser.parse_args()
    if not 1 <= args.frame_step <= 300:
        parser.error("--frame-step must be between 1 and 300")
    if not 0.1 <= args.confidence <= 0.9:
        parser.error("--confidence must be between 0.1 and 0.9")
    try:
        rendered = json.dumps(evaluate(args), indent=2, ensure_ascii=False)
        if args.output:
            output_path = args.output if args.output.is_absolute() else PROJECT_ROOT / args.output
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, indent=2), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
