from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from drone_security.audit import EventStore
from drone_security.perception import YolosDetector
from drone_security.pipeline import DroneSecurityPipeline
from drone_security.storage import FrameDatabase
from drone_security.video_replay import VideoReplayRunner
from drone_security.visdrone import VisDroneArchive


MANIFEST_DEFAULT = PROJECT_ROOT / "docs" / "evidence" / "visdrone_model_comparison_holdout.json"
ALTERNATIVE_REPO = "mshamrai/yolov8n-visdrone"
ALTERNATIVE_REVISION = "bc6c08293d86a8002ccf671d2149cb8ea83aee83"


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


class VisDroneYoloV8Detector:
    """Evaluation-only adapter from the VisDrone YOLOv8 checkpoint to project labels."""

    model_id = f"{ALTERNATIVE_REPO}@{ALTERNATIVE_REVISION}"

    def __init__(self, weights: Path, threshold: float):
        self.weights = weights
        self.threshold = threshold
        self._model = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self._model is None:
            from ultralytics import YOLO

            import torch

            torch.set_num_threads(min(4, torch.get_num_threads()))
            self._model = YOLO(str(self.weights))

    @staticmethod
    def _project_label(raw_label: str) -> tuple[str, str] | None:
        label = raw_label.strip().lower().replace("_", "-")
        if label in {"pedestrian", "people", "person"}:
            return "person", "Person"
        if label in {"car", "van", "truck"}:
            return label, label.title()
        if label in {"bicycle", "tricycle", "awning-tricycle", "bus", "motor", "motorcycle"}:
            name = "Motorcycle" if label == "motor" else label.replace("-", " ").title()
            return "vehicle", name
        return None

    def detect(self, image: Any) -> list[Any]:
        from drone_security.models import Entity

        if self._model is None:
            self.load()
        result = self._model.predict(
            source=image,
            imgsz=640,
            conf=self.threshold,
            device="cpu",
            max_det=1000,
            verbose=False,
        )[0]
        if result.boxes is None:
            return []
        output = []
        names = result.names
        for number, box in enumerate(result.boxes, start=1):
            class_id = int(box.cls.item())
            raw_label = str(names[class_id])
            normalized = self._project_label(raw_label)
            if normalized is None:
                continue
            label, name = normalized
            left, top, right, bottom = (float(value) for value in box.xyxy[0].tolist())
            output.append(
                Entity(
                    entity_id=f"candidate-{number}",
                    label=label,
                    name=name,
                    zone=None,
                    confidence=float(box.conf.item()),
                    source=self.model_id,
                    bbox=(left, top, max(0.0, right - left), max(0.0, bottom - top)),
                )
            )
        return output


def _load_manifest(path: Path) -> dict[str, Any]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not manifest.get("declared_before_comparison_inference"):
        raise ValueError("The frame manifest must be marked as declared before model inference")
    if manifest.get("alternative_model_revision") != ALTERNATIVE_REVISION:
        raise ValueError("The manifest's pinned alternative-model revision does not match this evaluator")
    indices = manifest.get("sampled_source_frame_indices")
    if not isinstance(indices, list) or not indices or indices != sorted(set(indices)):
        raise ValueError("The manifest must contain a non-empty, sorted unique frame list")
    return manifest


def _evaluate_worker(manifest: dict[str, Any], model_name: str, weights: Path | None) -> dict[str, Any]:
    sequence = str(manifest["sequence"])
    threshold = float(manifest["confidence_threshold"])
    archive = VisDroneArchive(PROJECT_ROOT / "VisDrone2019-VID-val")
    if model_name == "yolos":
        detector = YolosDetector(threshold=threshold)
    elif model_name == "yolov8-visdrone":
        if weights is None:
            raise ValueError("YOLOv8 VisDrone checkpoint path is required")
        detector = VisDroneYoloV8Detector(weights, threshold)
    else:
        raise ValueError(f"Unsupported comparison model: {model_name}")

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix=f"flytbase-{model_name}-") as work_dir:
        work = Path(work_dir)
        database = FrameDatabase(work / "evaluation.sqlite3")
        audit = EventStore(work / "evaluation.jsonl")
        pipeline = DroneSecurityPipeline(database, audit)
        runner = VideoReplayRunner(archive, pipeline, audit, detector=detector)
        initial = runner.start(
            sequence,
            interval_seconds=0.0,
            frame_step=3,
            confidence_threshold=threshold,
            caption_enabled=False,
            sampled_frame_indices=list(manifest["sampled_source_frame_indices"]),
        )
        run_id = initial["run_id"]
        deadline = time.monotonic() + 900
        while runner.status().get("running") and time.monotonic() < deadline:
            time.sleep(0.1)
        status = runner.status()
        if status.get("running"):
            runner.stop()
            raise TimeoutError("Model replay exceeded 900 seconds")
        frames = database.list_frames(
            limit=len(manifest["sampled_source_frame_indices"]) + 1,
            run_id=run_id,
            source_mode="image_inference",
        )
        metrics = database.detection_metrics(
            iou_threshold=float(manifest["iou_threshold"]), run_id=run_id,
        )
        frame_latencies = [
            float(frame["detector_ms"])
            for frame in frames
            if frame.get("detector_ms") is not None
        ]
        if len(frames) != len(manifest["sampled_source_frame_indices"]):
            raise RuntimeError(
                f"{model_name} stored {len(frames)} frames; expected "
                f"{len(manifest['sampled_source_frame_indices'])}"
            )
        return {
            "status": status.get("run_status"),
            "run_id_temporary_database": run_id,
            "model": status.get("models", {}).get("detector", {}).get("id"),
            "sampled_frames": len(frames),
            "confidence_threshold": threshold,
            "iou_threshold": float(manifest["iou_threshold"]),
            "class_aware": True,
            "metrics": metrics,
            "detector_latency_ms": {
                "mean": mean(frame_latencies) if frame_latencies else None,
                "p50": percentile(frame_latencies, 0.50),
                "p95": percentile(frame_latencies, 0.95),
                "per_frame_count": len(frame_latencies),
            },
            "stage_timings_ms": status.get("timings", {}),
            "warnings": status.get("warnings", []),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "device": "CPU",
            "caption_enabled": False,
        }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _download_alternative_weights() -> Path:
    from huggingface_hub import hf_hub_download

    return Path(
        hf_hub_download(
            repo_id=ALTERNATIVE_REPO,
            filename="best.pt",
            revision=ALTERNATIVE_REVISION,
        )
    )


def _run_measured_worker(
    model_name: str,
    manifest_path: Path,
    weights: Path | None,
) -> dict[str, Any]:
    import psutil

    with tempfile.TemporaryDirectory(prefix=f"flytbase-{model_name}-result-") as work_dir:
        result_path = Path(work_dir) / "result.json"
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--worker-model",
            model_name,
            "--manifest",
            str(manifest_path),
            "--worker-output",
            str(result_path),
        ]
        if weights is not None:
            command.extend(("--weights", str(weights)))
        process = subprocess.Popen(
            command,
            cwd=PROJECT_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "YOLO_VERBOSE": "False"},
        )
        peak_rss = 0
        try:
            psutil = __import__("psutil")
            while process.poll() is None:
                try:
                    root = psutil.Process(process.pid)
                    measured = [root, *root.children(recursive=True)]
                    for item in measured:
                        try:
                            peak_rss = max(peak_rss, int(item.memory_info().rss))
                        except psutil.Error:
                            continue
                except psutil.Error:
                    pass
                time.sleep(0.1)
            log = process.communicate()[0]
            if process.returncode:
                raise RuntimeError(f"{model_name} worker failed:\n{log[-12000:]}")
            if not result_path.exists():
                raise RuntimeError(f"{model_name} worker produced no result JSON:\n{log[-12000:]}")
            result = json.loads(result_path.read_text(encoding="utf-8"))
            result["process_peak_rss_mb"] = round(peak_rss / (1024 * 1024), 1)
            result["measurement_note"] = "Worker process and descendants RSS sampled every 100 ms; excludes the parent controller and other system processes."
            return result
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


def compare(manifest_path: Path) -> dict[str, Any]:
    manifest = _load_manifest(manifest_path)
    weights = _download_alternative_weights()
    weights_sha256 = _sha256(weights)
    results = {
        "hustvl/yolos-tiny": _run_measured_worker("yolos", manifest_path, None),
        f"{ALTERNATIVE_REPO}@{ALTERNATIVE_REVISION}": _run_measured_worker(
            "yolov8-visdrone", manifest_path, weights,
        ),
    }
    results[f"{ALTERNATIVE_REPO}@{ALTERNATIVE_REVISION}"]["weights_sha256"] = weights_sha256
    base = results["hustvl/yolos-tiny"]
    alt = results[f"{ALTERNATIVE_REPO}@{ALTERNATIVE_REVISION}"]
    base_f1 = base["metrics"].get("f1")
    alt_f1 = alt["metrics"].get("f1")
    return {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "manifest_path": str(manifest_path.relative_to(PROJECT_ROOT)),
        "manifest": manifest,
        "runtime": {
            "python": sys.version,
            "ultralytics": __import__("importlib.metadata", fromlist=["version"]).version("ultralytics"),
            "platform": sys.platform,
        },
        "results": results,
        "paired_differences": {
            "f1_alternative_minus_yolos": round(alt_f1 - base_f1, 6)
            if alt_f1 is not None and base_f1 is not None else None,
            "scope": "Exactly the same 61 JPGs, annotation rows, confidence threshold, IoU rule and coarse class mapping.",
        },
        "limitations": [
            "This is a predeclared, frame-disjoint phase sample from one sequence, not an independent sequence-level holdout.",
            "That sequence was included in the earlier pooled detector evaluation and threshold exploration; this comparison is diagnostic, not an untouched benchmark.",
            "The available dataset is ordered JPG frames, so inference consumes decoded image files rather than an MP4 or live stream.",
            "Class-aware evaluation uses the project's fixed coarse mapping; it does not score all ten VisDrone classes independently.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare two CPU detectors on an identical, predeclared VisDrone frame sample.")
    parser.add_argument("--manifest", type=Path, default=MANIFEST_DEFAULT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker-model", choices=("yolos", "yolov8-visdrone"))
    parser.add_argument("--weights", type=Path)
    parser.add_argument("--worker-output", type=Path)
    args = parser.parse_args()
    manifest_path = args.manifest if args.manifest.is_absolute() else PROJECT_ROOT / args.manifest
    try:
        manifest = _load_manifest(manifest_path)
        if args.worker_model:
            result = _evaluate_worker(manifest, args.worker_model, args.weights)
            if not args.worker_output:
                raise ValueError("--worker-output is required in worker mode")
            args.worker_output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            return 0
        result = compare(manifest_path)
        rendered = json.dumps(result, indent=2, ensure_ascii=False)
        if args.output:
            output = args.output if args.output.is_absolute() else PROJECT_ROOT / args.output
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, indent=2), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
