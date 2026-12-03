from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _metrics_from_counts(tp: int, fp: int, fn: int) -> dict[str, Any]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def _pooled_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {
        key: sum(int(row.get(key, 0)) for row in rows)
        for key in (
            "true_positives", "false_positives", "false_negatives",
            "raw_prediction_boxes", "ignored_prediction_boxes", "prediction_boxes",
            "annotation_boxes", "frames_evaluated", "frames_without_ground_truth",
        )
    }
    counts.update(_metrics_from_counts(
        counts["true_positives"], counts["false_positives"], counts["false_negatives"],
    ))
    return counts


def aggregate(payloads: list[dict[str, Any]], sources: list[str]) -> dict[str, Any]:
    if not payloads:
        raise ValueError("Provide at least one completed evaluation result")
    if any(item.get("status") != "complete" or item.get("warnings") for item in payloads):
        raise ValueError("Only completed evaluations without warnings can be pooled")

    configuration = {
        (item.get("models", {}).get("detector", {}).get("id"),
         item.get("confidence_threshold"), item.get("frame_step"),
         item.get("evaluation_iou_0_5", {}).get("iou_threshold"))
        for item in payloads
    }
    if len(configuration) != 1:
        raise ValueError("Evaluations must use the same detector, confidence cutoff, frame step, and IoU threshold")

    class_aware_rows = [item["evaluation_iou_0_5"] for item in payloads]
    class_agnostic_rows = [item["class_agnostic_evaluation_iou_0_5"] for item in payloads]
    class_aware = _pooled_metrics(class_aware_rows)
    class_agnostic = _pooled_metrics(class_agnostic_rows)

    classes: dict[str, dict[str, int]] = {}
    for item in payloads:
        for label, scores in item["evaluation_iou_0_5"].get("per_class", {}).items():
            totals = classes.setdefault(label, {"tp": 0, "fp": 0, "fn": 0})
            for key in totals:
                totals[key] += int(scores.get(key, 0))
    per_class = {
        label: {**counts, **_metrics_from_counts(counts["tp"], counts["fp"], counts["fn"])}
        for label, counts in sorted(classes.items())
    }

    sweep_by_floor: dict[float, list[dict[str, Any]]] = {}
    for item in payloads:
        ground_truth_count = int(item["evaluation_iou_0_5"]["annotation_boxes"])
        for row in item.get("stored_candidate_threshold_sweep_iou_0_5", []):
            floor = float(row["confidence_floor"])
            tp = round(float(row["recall"]) * ground_truth_count)
            sweep_by_floor.setdefault(floor, []).append({
                "true_positives": tp,
                "false_positives": int(row["prediction_boxes"]) - tp,
                "false_negatives": ground_truth_count - tp,
                "raw_prediction_boxes": int(row["prediction_boxes"]) + int(row["ignored_prediction_boxes"]),
                "ignored_prediction_boxes": int(row["ignored_prediction_boxes"]),
                "prediction_boxes": int(row["prediction_boxes"]),
                "annotation_boxes": ground_truth_count,
                "frames_evaluated": int(item["evaluation_iou_0_5"]["frames_evaluated"]),
                "frames_without_ground_truth": 0,
            })
    confidence_sweep = []
    for floor, rows in sorted(sweep_by_floor.items()):
        pooled = _pooled_metrics(rows)
        confidence_sweep.append({"confidence_floor": floor, **pooled})

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_files": [Path(source).name for source in sources],
        "sequence_count": len(payloads),
        "sequence_runs": [
            {
                "run_id": item["run_id"],
                "sequence": item["sequence"],
                "source_frames": item["source_frames"],
                "sampled_frames": item["sampled_frames_indexed"],
                "frame_step": item["frame_step"],
                "class_aware_iou_0_5": item["evaluation_iou_0_5"],
                "class_agnostic_iou_0_5": item["class_agnostic_evaluation_iou_0_5"],
            }
            for item in payloads
        ],
        "configuration": {
            "detector_model": next(iter(configuration))[0],
            "confidence_threshold": next(iter(configuration))[1],
            "frame_step": next(iter(configuration))[2],
            "iou_threshold": next(iter(configuration))[3],
        },
        "pooled_class_aware_iou_0_5": class_aware,
        "pooled_class_agnostic_iou_0_5": class_agnostic,
        "per_class_class_aware_iou_0_5": per_class,
        "pooled_same_sample_confidence_sweep_iou_0_5": confidence_sweep,
        "scope_note": "Micro-averaged counts from the listed sampled frames across these sequences only; the same-sample confidence sweep is calibration, not independent validation.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Pool compatible raw VisDrone evaluation JSON files by summing metric counts.")
    parser.add_argument("inputs", nargs="+", type=Path, help="Raw JSON files from evaluate_visdrone_run.py")
    parser.add_argument("--output", type=Path, help="Optional path for the pooled JSON result")
    args = parser.parse_args()
    try:
        payloads = [json.loads(path.read_text(encoding="utf-8")) for path in args.inputs]
        result = aggregate(payloads, [str(path) for path in args.inputs])
    except (OSError, json.JSONDecodeError, KeyError, ValueError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
