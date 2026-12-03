from __future__ import annotations

from dataclasses import dataclass, replace
from math import hypot
import re
from typing import Any

from .models import Entity


DETECTOR_MODEL = "hustvl/yolos-tiny"
CAPTION_MODEL = "HuggingFaceTB/SmolVLM-256M-Instruct"
TRACKABLE_LABELS = {"person", "car", "truck", "van", "vehicle"}


def _cached_model_source(model_id: str) -> str:
    """Use an already-cached snapshot without contacting the Hub for metadata."""
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    try:
        return snapshot_download(repo_id=model_id, local_files_only=True)
    except LocalEntryNotFoundError:
        # On a first run, let Transformers download the public model normally.
        return model_id


def _limit_cpu_threads() -> None:
    """Avoid CPU oversubscription on laptops during small-model inference."""
    import torch

    if torch.get_num_threads() > 4:
        torch.set_num_threads(4)


class YolosDetector:
    """CPU object detector. Hugging Face downloads weights on its first use."""

    def __init__(self, model_id: str = DETECTOR_MODEL, threshold: float = 0.35):
        self.model_id = model_id
        self.threshold = threshold
        self._pipeline = None

    @property
    def loaded(self) -> bool:
        return self._pipeline is not None

    def _load(self) -> None:
        if self._pipeline is None:
            from transformers import pipeline

            _limit_cpu_threads()
            model_source = _cached_model_source(self.model_id)
            self._pipeline = pipeline("object-detection", model=model_source, device=-1)

    def load(self) -> None:
        """Load the detector once so model setup can be timed separately from inference."""
        self._load()

    def detect(self, image: Any) -> list[Entity]:
        self._load()
        predictions = self._pipeline(image, threshold=self.threshold)
        output = []
        for number, prediction in enumerate(predictions, start=1):
            raw_label = str(prediction.get("label", "unknown")).lower()
            if raw_label == "person":
                label, name = "person", "Person"
            elif raw_label in {"car", "truck", "van"}:
                label, name = raw_label, raw_label.title()
            elif raw_label in {"bus", "motorcycle", "bicycle"}:
                label, name = "vehicle", raw_label.title()
            else:
                continue
            box = prediction.get("box") or {}
            try:
                left = float(box["xmin"])
                top = float(box["ymin"])
                width = max(0.0, float(box["xmax"]) - left)
                height = max(0.0, float(box["ymax"]) - top)
                confidence = float(prediction.get("score", 0.0))
            except (KeyError, TypeError, ValueError):
                continue
            output.append(
                Entity(
                    entity_id=f"candidate-{number}",
                    label=label,
                    name=name,
                    zone=None,
                    confidence=max(0.0, min(confidence, 1.0)),
                    source=self.model_id,
                    bbox=(left, top, width, height),
                )
            )
        return output


@dataclass
class Track:
    entity_id: str
    label: str
    bbox: tuple[float, float, float, float]
    last_observation: int


class CentroidTracker:
    """Small greedy tracker for linking detections across sampled frames."""

    def __init__(self, namespace: str, max_gap: int = 2):
        self.namespace = namespace
        self.max_gap = max_gap
        self._tracks: list[Track] = []
        self._next_id = 1

    @staticmethod
    def _center(box: tuple[float, float, float, float]) -> tuple[float, float]:
        return box[0] + box[2] / 2, box[1] + box[3] / 2

    @staticmethod
    def _iou(left: tuple[float, float, float, float], right: tuple[float, float, float, float]) -> float:
        x1, y1 = max(left[0], right[0]), max(left[1], right[1])
        x2 = min(left[0] + left[2], right[0] + right[2])
        y2 = min(left[1] + left[3], right[1] + right[3])
        intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        area_left = max(0.0, left[2]) * max(0.0, left[3])
        area_right = max(0.0, right[2]) * max(0.0, right[3])
        union = area_left + area_right - intersection
        return intersection / union if union > 0 else 0.0

    def update(
        self,
        detections: list[Entity],
        observation: int,
        image_width: int,
        image_height: int,
    ) -> list[Entity]:
        diagonal = max(1.0, hypot(image_width, image_height))
        candidates = []
        for detection_index, detection in enumerate(detections):
            if detection.label not in TRACKABLE_LABELS or detection.bbox is None:
                continue
            for track_index, track in enumerate(self._tracks):
                if track.label != detection.label or observation - track.last_observation > self.max_gap:
                    continue
                x1, y1 = self._center(detection.bbox), self._center(track.bbox)
                distance = hypot(x1[0] - y1[0], x1[1] - y1[1]) / diagonal
                overlap = self._iou(detection.bbox, track.bbox)
                if overlap >= 0.01 or distance <= 0.12:
                    candidates.append((distance - overlap * 0.25, detection_index, track_index))
        candidates.sort()

        assigned_detections: dict[int, int] = {}
        used_tracks: set[int] = set()
        for _, detection_index, track_index in candidates:
            if detection_index not in assigned_detections and track_index not in used_tracks:
                assigned_detections[detection_index] = track_index
                used_tracks.add(track_index)

        tracked = []
        for index, detection in enumerate(detections):
            if detection.bbox is None:
                tracked.append(detection)
                continue
            if index in assigned_detections:
                track = self._tracks[assigned_detections[index]]
                track.bbox = detection.bbox
                track.last_observation = observation
            else:
                track = Track(
                    entity_id=f"{self.namespace}:track-{self._next_id}",
                    label=detection.label,
                    bbox=detection.bbox,
                    last_observation=observation,
                )
                self._next_id += 1
                self._tracks.append(track)
            tracked.append(replace(detection, entity_id=track.entity_id))
        self._tracks = [track for track in self._tracks if observation - track.last_observation <= self.max_gap]
        return tracked


class SmolVLMCaptioner:
    """Lazy, CPU-capable key-frame captioner; failures do not block frame indexing."""

    def __init__(self, model_id: str = CAPTION_MODEL):
        self.model_id = model_id
        self._pipeline = None
        self.max_image_side = 256

    @property
    def loaded(self) -> bool:
        return self._pipeline is not None

    def load(self) -> None:
        """Load the caption model once so setup latency is not conflated with generation."""
        if self._pipeline is None:
            from transformers import pipeline

            _limit_cpu_threads()
            model_source = _cached_model_source(self.model_id)
            self._pipeline = pipeline("image-text-to-text", model=model_source, device=-1)

    def describe(self, image: Any, detections: list[Entity]) -> str:
        self.load()
        caption_image = image.copy()
        caption_image.thumbnail((self.max_image_side, self.max_image_side))
        labels = ", ".join(sorted({item.name for item in detections})) or "no supported people or vehicles"
        prompt = (
            "Describe only clearly visible objects in this aerial image in one short sentence. "
            f"Possible people or vehicle candidates from a separate detector: {labels}. "
            "Do not name a property, location, identity, intent, cause, or event over time. "
            "If details are too small or unclear, say that they are unclear."
        )
        messages = [{"role": "user", "content": [{"type": "image", "image": caption_image}, {"type": "text", "text": prompt}]}]
        result = self._pipeline(text=messages, max_new_tokens=32, return_full_text=False)
        generated = result[0].get("generated_text", "") if result else ""
        if isinstance(generated, list):
            for message in reversed(generated):
                if message.get("role") == "assistant":
                    content = message.get("content", "")
                    if isinstance(content, str):
                        return content.strip()
                    if isinstance(content, list):
                        return " ".join(str(item.get("text", "")) for item in content if isinstance(item, dict)).strip()
        return str(generated).strip()


def caption_contradictions(
    caption: str,
    detections: list[Entity],
    known_zone: str | None = None,
) -> list[str]:
    """Flag claims a single sampled frame cannot support."""
    text = caption.lower()
    text = re.sub(
        r"\b(?:no|without|not)\s+(?:any\s+)?(?:(?:visible|supported|detected|present|apparent|observed|identified)\s+)?(?:person|people|pedestrian|man|woman|truck|pickup|lorry|car|sedan|van|vehicle|bus|motorcycle|bicycle|tricycle)s?(?:\s+or\s+(?:person|people|pedestrian|man|woman|truck|pickup|lorry|car|sedan|van|vehicle|bus|motorcycle|bicycle|tricycle)s?)?\b",
        "",
        text,
    )
    detected = {item.label for item in detections}
    claims = {
        "person": r"\b(person|people|pedestrian|man|woman)\b",
        "truck": r"\b(truck|pickup|lorry)\b",
        "car": r"\b(car|sedan)\b",
        "van": r"\bvan\b",
        "vehicle": r"\b(vehicle|bus|motorcycle|bicycle|tricycle)\b",
    }
    contradictions = []
    for label, pattern in claims.items():
        if not re.search(pattern, text):
            continue
        if label == "vehicle":
            supported = bool(detected & {"car", "truck", "van", "vehicle"})
        else:
            supported = label in detected or (label == "person" and "people" in detected)
        if not supported:
            contradictions.append(f"Caption mentions {label}, but the detector did not return that category.")
    if known_zone is None and re.search(r"\b(gate|garage|perimeter|loading dock|loading bay)\b", text):
        contradictions.append("Caption names a property zone, but this frame has no mapped zone telemetry.")
    if re.search(r"\b(loiter(?:ing)?|entered|re-entered|returned|left the property|came back)\b", text):
        contradictions.append("A single sampled frame cannot establish movement or dwell over time.")
    if re.search(r"\b(smoke|fire|flames)\b", text):
        contradictions.append("This detector configuration does not validate smoke or fire claims.")
    return contradictions


def caption_quality_status(caption: str, flags: list[str]) -> str:
    """Quality labels describe review state; none of them means verified."""
    if flags:
        return "conflict"
    words = re.findall(r"[A-Za-z0-9]+", caption)
    if len(words) < 3 or caption.strip().lower() in {"dots", "object", "unknown", ""}:
        return "low_information"
    return "unreviewed"
