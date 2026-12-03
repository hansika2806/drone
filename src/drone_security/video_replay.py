from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from typing import Any
from urllib.parse import quote
from collections import Counter

from PIL import Image

from .audit import EventStore
from .perception import (
    CentroidTracker,
    SmolVLMCaptioner,
    YolosDetector,
    caption_contradictions,
    caption_quality_status,
)
from .pipeline import DroneSecurityPipeline
from .telemetry_profiles import profile_measurements, profile_metadata, sample_profile
from .visdrone import VisDroneArchive


PROPERTY_TIMEZONE = "Asia/Kolkata"
PROPERTY_UTC_OFFSET = timezone(timedelta(hours=5, minutes=30))


class VideoReplayRunner:
    """Replay a timestamped image sequence through the shared processing pipeline."""

    def __init__(
        self,
        archive: VisDroneArchive,
        pipeline: DroneSecurityPipeline,
        audit: EventStore,
        detector: YolosDetector | None = None,
        captioner: SmolVLMCaptioner | None = None,
    ):
        self.archive = archive
        self.pipeline = pipeline
        self.audit = audit
        self.detector = detector or YolosDetector()
        self.captioner = captioner or SmolVLMCaptioner()
        self._thread: Thread | None = None
        self._stop = Event()
        self._lock = Lock()
        self._state: dict[str, Any] = {
            "running": False,
            "sequence": None,
            "current_index": 0,
            "total": 0,
            "current_frame": None,
            "stage": "idle",
            "stage_started_at": None,
            "error": None,
        }

    def start(
        self,
        sequence: str,
        interval_seconds: float = 1.0,
        frame_step: int = 30,
        confidence_threshold: float = 0.35,
        caption_enabled: bool = False,
        telemetry_profile_id: str | None = None,
        sampled_frame_indices: list[int] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self._state["running"]:
                return {**self._state, "error": "A video replay is already running."}
            all_frames = self.archive.frame_indices(sequence)
            if not all_frames:
                raise ValueError(f"The selected sequence {sequence!r} contains no frames")
            if sampled_frame_indices is None:
                sampled = all_frames[::frame_step]
                if sampled[-1] != all_frames[-1]:
                    sampled.append(all_frames[-1])
                frame_selection = "configured step plus final source frame"
            else:
                requested = list(sampled_frame_indices)
                if not requested:
                    raise ValueError("An explicit frame selection cannot be empty")
                if any(not isinstance(index, int) or isinstance(index, bool) for index in requested):
                    raise ValueError("Explicit source-frame indices must be integers")
                if requested != sorted(set(requested)):
                    raise ValueError("Explicit source-frame indices must be unique and in ascending order")
                unavailable = sorted(set(requested) - set(all_frames))
                if unavailable:
                    raise ValueError(f"Explicit source-frame indices are unavailable: {unavailable[:10]}")
                sampled = requested
                frame_selection = "explicit source-frame index list"
            annotations = self.archive.annotations(sequence)
            ignored_regions = (
                self.archive.ignored_regions(sequence)
                if hasattr(self.archive, "ignored_regions") else {}
            )
            if hasattr(self.detector, "threshold"):
                self.detector.threshold = confidence_threshold
            telemetry_profile = profile_metadata(telemetry_profile_id)
            run_id = self.pipeline.database.create_run(
                "image_inference",
                sequence,
                expected_frames=len(sampled),
                metadata={
                    "sequence": sequence,
                    "annotation_source": f"VisDrone2019-VID-val/annotations/{sequence}.txt",
                    "annotations_loaded": True,
                    "frame_step": frame_step,
                    "frame_selection": frame_selection,
                    "sampled_frame_indices": sampled,
                    "source_frame_count": len(all_frames),
                    "interval_seconds": interval_seconds,
                    "detector_model": getattr(self.detector, "model_id", type(self.detector).__name__),
                    "confidence_threshold": confidence_threshold,
                    "caption_enabled": caption_enabled,
                    "caption_model": getattr(self.captioner, "model_id", type(self.captioner).__name__),
                    "device": "cpu",
                    "telemetry_profile": telemetry_profile,
                    "timeline": {
                        "timestamp_basis": "generated replay clock",
                        "capture_timestamps_available": False,
                        "interval_seconds": interval_seconds,
                        "telemetry_alignment": (
                            telemetry_profile["alignment"] if telemetry_profile else "no attached telemetry"
                        ),
                    },
                },
            )
            try:
                self.pipeline.begin_run(run_id)
            except Exception as exc:
                self.pipeline.database.update_run(run_id, status="failed", processed_frames=0, error=str(exc))
                self.audit.append(
                    "video/replay_start_failed",
                    {"run_id": run_id, "sequence": sequence, "stage": "initialize", "error": str(exc)},
                )
                raise RuntimeError(f"Replay run {run_id} was created but could not initialize: {exc}") from exc
            self._stop.clear()
            self._state = {
                "running": True,
                "run_id": run_id,
                "sequence": sequence,
                "current_index": 0,
                "total": len(sampled),
                "source_frame_count": len(all_frames),
                "current_source_frame": None,
                "detection_count": 0,
                "alert_count": 0,
                "caption_count": 0,
                "current_frame": None,
                "stage": "starting replay",
                "stage_started_at": datetime.now(PROPERTY_UTC_OFFSET).isoformat(),
                "error": None,
                "frame_step": frame_step,
                "confidence_threshold": confidence_threshold,
                "caption_enabled": caption_enabled,
                "telemetry_profile": telemetry_profile,
                "interval_seconds": interval_seconds,
                "rejected_frames": 0,
                "warnings": [],
                "detector_latency_ms_last": None,
                "caption_latency_ms_last": None,
                "timings": {
                    "detector_model_load_ms": None,
                    "caption_model_load_ms": None,
                    "read_decode_ms_total": 0.0,
                    "detector_inference_ms_total": 0.0,
                    "tracking_ms_total": 0.0,
                    "pipeline_persist_ms_total": 0.0,
                    "caption_generation_ms_total": 0.0,
                    "frame_processing_ms_total": 0.0,
                },
            }
            self._thread = Thread(
                target=self._run,
                args=(run_id, sequence, sampled, annotations, ignored_regions, len(all_frames), interval_seconds, caption_enabled, telemetry_profile_id),
                daemon=True,
                name="visdrone-frame-replay",
            )
            try:
                self._thread.start()
            except Exception as exc:
                self.pipeline.database.update_run(run_id, status="failed", processed_frames=0, error=str(exc))
                self.audit.append(
                    "video/replay_start_failed",
                    {"run_id": run_id, "sequence": sequence, "stage": "worker_start", "error": str(exc)},
                )
                self._state.update({"running": False, "run_status": "failed", "stage": "start failed", "error": str(exc)})
                raise RuntimeError(f"Replay run {run_id} was created but its worker could not start: {exc}") from exc
            return dict(self._state)

    def stop(self) -> dict[str, Any]:
        self._stop.set()
        return self.status()

    def status(self) -> dict[str, Any]:
        with self._lock:
            state = dict(self._state)
        state["models"] = {
            "detector": {
                "id": getattr(self.detector, "model_id", type(self.detector).__name__),
                "loaded": bool(getattr(self.detector, "loaded", False)),
                "device": "cpu",
                "threshold": getattr(self.detector, "threshold", None),
            },
            "captioner": {
                "id": getattr(self.captioner, "model_id", type(self.captioner).__name__),
                "loaded": bool(getattr(self.captioner, "loaded", False)),
                "device": "cpu",
            },
        }
        return state

    def _set_stage(self, stage: str) -> None:
        with self._lock:
            self._state["stage"] = stage
            self._state["stage_started_at"] = datetime.now(PROPERTY_UTC_OFFSET).isoformat()

    def _record_timing(self, name: str, elapsed_ms: float, *, once: bool = False) -> None:
        with self._lock:
            timings = self._state.setdefault("timings", {})
            if once:
                timings[name] = round(elapsed_ms, 2)
            else:
                timings[name] = round(float(timings.get(name) or 0.0) + elapsed_ms, 2)

    @staticmethod
    def _detection_entity(entity: Any) -> dict[str, Any]:
        return {
            "id": entity.entity_id,
            "label": entity.label,
            "name": entity.name,
            "zone": None,
            "confidence": entity.confidence,
            "source": entity.source,
            "bbox": list(entity.bbox) if entity.bbox else None,
        }

    @staticmethod
    def _candidate_description(
        detections: list[Any], source_index: int, threshold: float
    ) -> str:
        if not detections:
            return (
                f"Model returned zero candidate boxes at the configured {threshold:.2f} confidence cutoff "
                f"for source frame {source_index:07d}. This does not establish that the scene is empty."
            )
        counts = Counter(str(item.label) for item in detections)
        labels = ", ".join(f"{label} × {counts[label]}" for label in sorted(counts))
        names = ", ".join(sorted({str(item.name) for item in detections}))
        confidences = [float(item.confidence) for item in detections if item.confidence is not None]
        confidence = (
            f"; mean candidate confidence {sum(confidences) / len(confidences):.0%}"
            if confidences else ""
        )
        return (
            f"Detector observed {names} as model candidates in source frame {source_index:07d} "
            f"({len(detections)} boxes; labels {labels}{confidence}). These are unverified model outputs, "
            "not confirmed scene facts."
        )

    def _run(
        self,
        run_id: str,
        sequence: str,
        frame_indices: list[int],
        annotations: dict[int, list[dict[str, Any]]],
        ignored_regions: dict[int, list[dict[str, Any]]],
        source_frame_count: int,
        interval_seconds: float,
        caption_enabled: bool,
        telemetry_profile_id: str | None,
    ) -> None:
        tracker = CentroidTracker(f"{sequence}:{run_id}")
        previous_track_ids: set[str] = set()
        previous_labels: set[str] = set()
        last_caption_position = 0
        replay_start = datetime.now(PROPERTY_UTC_OFFSET).replace(microsecond=0)
        replay_started = monotonic()
        detector_warning = None
        captioner_warning = None
        try:
            telemetry_measurements = profile_measurements(telemetry_profile_id)
            if hasattr(self.detector, "load"):
                self._set_stage("loading detector")
                model_load_started = monotonic()
                try:
                    self.detector.load()
                    self._record_timing("detector_model_load_ms", (monotonic() - model_load_started) * 1000, once=True)
                except Exception as exc:
                    detector_warning = str(exc)
                    self.audit.append(
                        "detector/unavailable",
                        {"run_id": run_id, "sequence": sequence, "model": getattr(self.detector, "model_id", type(self.detector).__name__), "error": detector_warning},
                    )
                    with self._lock:
                        self._state["warnings"].append(f"Detector unavailable: {detector_warning}")
            for position, source_index in enumerate(frame_indices, start=1):
                if self._stop.is_set():
                    break
                frame_started = monotonic()
                self._set_stage("reading frame")
                read_started = monotonic()
                filename = f"{source_index:07d}.jpg"
                image_bytes = self.archive.read_image(sequence, source_index)
                with Image.open(io.BytesIO(image_bytes)) as opened:
                    image = opened.convert("RGB")
                read_decode_ms = (monotonic() - read_started) * 1000
                self._record_timing("read_decode_ms_total", read_decode_ms)

                self._set_stage("detecting objects")
                detector_started = monotonic()
                try:
                    detections = self.detector.detect(image) if detector_warning is None else []
                except Exception as exc:
                    detector_warning = str(exc)
                    self.audit.append(
                        "detector/unavailable",
                        {"run_id": run_id, "sequence": sequence, "source_frame": source_index, "model": self.detector.model_id, "error": detector_warning},
                    )
                    with self._lock:
                        self._state["warnings"].append(f"Detector unavailable: {detector_warning}")
                    detections = []
                detector_ms = (monotonic() - detector_started) * 1000
                self._record_timing("detector_inference_ms_total", detector_ms)
                tracking_started = monotonic()
                detections = tracker.update(detections, position, image.width, image.height)
                tracking_ms = (monotonic() - tracking_started) * 1000
                self._record_timing("tracking_ms_total", tracking_ms)
                track_ids = {item.entity_id for item in detections}
                labels = {item.label for item in detections}
                new_tracks = track_ids - previous_track_ids
                caption_due = position - last_caption_position >= 5
                key_frame = caption_enabled and (
                    position == 1
                    or (caption_due and (bool(new_tracks) or labels != previous_labels))
                    or position % 10 == 0
                )

                if detector_warning:
                    description = f"Detector unavailable; source frame {source_index:07d} was preserved without model detections."
                else:
                    description = self._candidate_description(
                        detections, source_index, float(getattr(self.detector, "threshold", 0.35))
                    )
                description_source = "detector_unavailable" if detector_warning else "detector_summary"
                flags: list[str] = []

                telemetry, telemetry_sample_index = sample_profile(
                    telemetry_profile_id, position, len(frame_indices), measurements=telemetry_measurements
                )
                if telemetry_profile_id:
                    parts = []
                    if telemetry.get("battery") is not None:
                        parts.append(f"battery {telemetry['battery']:g}%")
                    if telemetry.get("alt_m") is not None:
                        parts.append(f"altitude {telemetry['alt_m']:g} m")
                    description += (
                        f" Simulated telemetry sample {telemetry_sample_index}"
                        + (f": {', '.join(parts)}." if parts else ".")
                    )

                source_ref = f"VisDrone2019-VID-val/sequences/{sequence}/{filename}"
                record = {
                    "time": (replay_start + timedelta(seconds=(position - 1) * interval_seconds)).isoformat(),
                    "telemetry": telemetry,
                    "telemetry_source": f"simulated_profile:{telemetry_profile_id}" if telemetry_profile_id else None,
                    "telemetry_sample_index": telemetry_sample_index,
                    "description": description,
                    "entities": [self._detection_entity(entity) for entity in detections],
                    "ground_truth": annotations.get(source_index, []),
                    "ignore_regions": ignored_regions.get(source_index, []),
                    "source_mode": "image_inference",
                    "description_source": description_source,
                    "source_ref": source_ref,
                    "run_id": run_id,
                    "sample_index": position,
                    "source_frame": source_index,
                    "source_frame_count": source_frame_count,
                    "image_width": image.width,
                    "image_height": image.height,
                    "detector_ms": detector_ms,
                    "ground_truth_available": True,
                    "image_path": f"/api/video/image/{quote(sequence)}/{filename}",
                    "flags": flags,
                }
                pipeline_started = monotonic()
                result = self.pipeline.process_record(record, position - 1, run_id)
                pipeline_ms = (monotonic() - pipeline_started) * 1000
                self._record_timing("pipeline_persist_ms_total", pipeline_ms)
                with self._lock:
                    self._state["current_index"] = position
                    self._state["current_source_frame"] = source_index
                    self._state["detection_count"] += len(detections)
                    self._state["alert_count"] += len(result.get("alerts", []))
                    self._state["current_frame"] = result
                    self._state["detector_latency_ms_last"] = round(detector_ms, 2)

                caption_ms: float | None = None
                if key_frame and captioner_warning is None:
                    last_caption_position = position
                    self._set_stage("captioning key frame")
                    try:
                        if hasattr(self.captioner, "load") and not getattr(self.captioner, "loaded", False):
                            self._set_stage("loading caption model")
                            caption_load_started = monotonic()
                            self.captioner.load()
                            self._record_timing("caption_model_load_ms", (monotonic() - caption_load_started) * 1000, once=True)
                            self._set_stage("captioning key frame")
                        caption_started = monotonic()
                        caption = self.captioner.describe(image, detections)
                        if caption:
                            flags = caption_contradictions(
                                caption, detections, known_zone=record["telemetry"].get("zone")
                            )
                            caption_ms = (monotonic() - caption_started) * 1000
                            self._record_timing("caption_generation_ms_total", caption_ms)
                            caption_status = caption_quality_status(caption, flags)
                            self.pipeline.apply_caption(
                                result["frame_id"], caption, self.captioner.model_id, flags,
                                caption_status, caption_ms,
                            )
                            result["caption"] = caption
                            result["caption_source"] = self.captioner.model_id
                            result["caption_status"] = caption_status
                            result["caption_ms"] = caption_ms
                            result["flags"] = flags
                            with self._lock:
                                self._state["caption_count"] += 1
                                self._state["current_frame"] = result
                                self._state["caption_latency_ms_last"] = round(caption_ms, 2)
                    except Exception as exc:
                        captioner_warning = str(exc)
                        self.audit.append(
                            "caption/unavailable",
                            {"run_id": run_id, "sequence": sequence, "source_frame": source_index, "error": captioner_warning},
                        )
                        with self._lock:
                            self._state["warnings"].append(f"Captioner unavailable: {captioner_warning}")

                self._set_stage("waiting for next sample")

                previous_track_ids = track_ids
                previous_labels = labels
                self.audit.append(
                    "video/frame_sampled",
                    {
                        "sequence": sequence,
                        "run_id": run_id,
                        "source_frame": source_index,
                        "sample_number": position,
                        "source_frame_count": source_frame_count,
                        "detection_count": len(detections),
                        "ground_truth_count": len(annotations.get(source_index, [])),
                        "ignore_region_count": len(ignored_regions.get(source_index, [])),
                        "read_decode_ms": round(read_decode_ms, 2),
                        "detector_ms": round(detector_ms, 2),
                        "tracking_ms": round(tracking_ms, 2),
                        "pipeline_persist_ms": round(pipeline_ms, 2),
                        "caption_ms": round(caption_ms, 2) if caption_ms is not None else None,
                        "telemetry_profile": telemetry_profile_id,
                        "telemetry_sample_index": telemetry_sample_index,
                    },
                )
                self.pipeline.database.update_run(run_id, processed_frames=position)
                self._record_timing("frame_processing_ms_total", (monotonic() - frame_started) * 1000)
                delay = max(0.0, interval_seconds - (monotonic() - frame_started))
                if position < len(frame_indices) and self._stop.wait(delay):
                    break
        except Exception as exc:
            self.audit.append("video/replay_failed", {"run_id": run_id, "sequence": sequence, "error": str(exc)})
            with self._lock:
                self._state["error"] = str(exc)
                self._state["stage_started_at"] = datetime.now(PROPERTY_UTC_OFFSET).isoformat()
        finally:
            try:
                self.pipeline.flush_summary(run_id)
            except Exception as exc:
                self.audit.append(
                    "video/replay_finalize_failed",
                    {"run_id": run_id, "sequence": sequence, "stage": "flush_summary", "error": str(exc)},
                )
                with self._lock:
                    if self._state.get("error") is None:
                        self._state["error"] = f"Could not finalize run summary: {exc}"
            with self._lock:
                error = self._state["error"]
                stopped = self._stop.is_set()
                processed = int(self._state["current_index"])
            status = "failed" if error else "stopped" if stopped and processed < len(frame_indices) else "complete"
            try:
                self.pipeline.database.update_run(
                    run_id,
                    status=status,
                    processed_frames=processed,
                    error=str(error) if error else None,
                )
            except Exception as exc:
                self.audit.append(
                    "video/replay_finalize_failed",
                    {"run_id": run_id, "sequence": sequence, "stage": "update_run_status", "error": str(exc)},
                )
                error = error or f"Could not save final run status: {exc}"
            with self._lock:
                self._state["running"] = False
                self._state["error"] = str(error) if error else None
                self._state["timings"]["total_run_seconds"] = round(monotonic() - replay_started, 2)
                self._state["run_status"] = "failed" if error else status
                if self._state["error"] is None:
                    self._state["stage"] = "complete"
                else:
                    self._state["stage"] = "stopped with error"
                self._state["stage_started_at"] = datetime.now(PROPERTY_UTC_OFFSET).isoformat()
