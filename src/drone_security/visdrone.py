from __future__ import annotations

import re
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any


FRAME_NAME = re.compile(r"^(\d{7})\.jpg$")
CATEGORY_NAMES = {
    1: ("person", "Pedestrian"),
    2: ("person", "Person"),
    3: ("vehicle", "Bicycle"),
    4: ("car", "Car"),
    5: ("van", "Van"),
    6: ("truck", "Truck"),
    7: ("vehicle", "Tricycle"),
    8: ("vehicle", "Awning tricycle"),
    9: ("vehicle", "Bus"),
    10: ("vehicle", "Motorcycle"),
}


class VisDroneArchive:
    """Read VisDrone VID sequences from either an extracted folder or a zip file."""

    def __init__(self, archive: Path):
        self.archive = archive
        self.root = "VisDrone2019-VID-val"
        self._dataset_dir: Path | None = None
        self._frames_by_sequence: dict[str, list[int]] | None = None
        self._annotation_cache: dict[str, tuple[dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]]]] = {}

    def _find_dataset_dir(self) -> Path | None:
        if not self.archive.is_dir():
            return None
        candidates = (self.archive, self.archive / self.root)
        return next(
            (candidate for candidate in candidates
             if (candidate / "sequences").is_dir() and (candidate / "annotations").is_dir()),
            None,
        )

    def _ensure_index(self) -> None:
        if self._frames_by_sequence is not None:
            return
        frames: dict[str, list[int]] = defaultdict(list)
        self._dataset_dir = self._find_dataset_dir()
        if self._dataset_dir is not None:
            sequence_root = self._dataset_dir / "sequences"
            for sequence_dir in sequence_root.iterdir():
                if not sequence_dir.is_dir():
                    continue
                for image_path in sequence_dir.iterdir():
                    match = FRAME_NAME.match(image_path.name)
                    if match and image_path.is_file():
                        frames[sequence_dir.name].append(int(match.group(1)))
        elif self.archive.is_file():
            with zipfile.ZipFile(self.archive) as zipped:
                prefix = f"{self.root}/sequences/"
                for info in zipped.infolist():
                    name = info.filename
                    if not name.startswith(prefix) or not name.lower().endswith(".jpg"):
                        continue
                    relative = name[len(prefix):].split("/")
                    if len(relative) != 2:
                        continue
                    match = FRAME_NAME.match(relative[1])
                    if match:
                        frames[relative[0]].append(int(match.group(1)))
        else:
            raise FileNotFoundError(
                f"VisDrone data not found at {self.archive}. Expected the extracted dataset "
                "folder (with sequences/ and annotations/) or VisDrone2019-VID-val.zip."
            )
        self._frames_by_sequence = {
            sequence: sorted(set(indices)) for sequence, indices in frames.items() if indices
        }

    def sequences(self) -> list[dict[str, Any]]:
        self._ensure_index()
        return [
            {"name": sequence, "frame_count": len(indices), "first_frame": indices[0], "last_frame": indices[-1]}
            for sequence, indices in sorted(self._frames_by_sequence.items())
            if indices
        ]

    def frame_indices(self, sequence: str) -> list[int]:
        self._ensure_index()
        if sequence not in self._frames_by_sequence:
            raise ValueError("Unknown VisDrone sequence")
        return list(self._frames_by_sequence[sequence])

    def read_image(self, sequence: str, frame_index: int) -> bytes:
        filename = f"{frame_index:07d}.jpg"
        if not FRAME_NAME.match(filename):
            raise ValueError("Invalid frame filename")
        self._ensure_index()
        if sequence not in self._frames_by_sequence:
            raise ValueError("Unknown VisDrone sequence")
        if frame_index not in self._frames_by_sequence[sequence]:
            raise FileNotFoundError(f"Frame {filename} was not found in the sequence")
        if self._dataset_dir is not None:
            image_path = self._dataset_dir / "sequences" / sequence / filename
            try:
                return image_path.read_bytes()
            except FileNotFoundError as exc:
                raise FileNotFoundError(f"Frame {filename} was not found in the sequence") from exc
        member = f"{self.root}/sequences/{sequence}/{filename}"
        with zipfile.ZipFile(self.archive) as zipped:
            try:
                return zipped.read(member)
            except KeyError as exc:
                raise FileNotFoundError(f"Frame {filename} was not found in the sequence") from exc

    def annotations(self, sequence: str) -> dict[int, list[dict[str, Any]]]:
        return self._parsed_annotations(sequence)[0]

    def ignored_regions(self, sequence: str) -> dict[int, list[dict[str, Any]]]:
        """Return non-scored/ignored annotation boxes separately from valid ground truth."""
        return self._parsed_annotations(sequence)[1]

    def _parsed_annotations(
        self, sequence: str
    ) -> tuple[dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]]]:
        self._ensure_index()
        if sequence not in self._frames_by_sequence:
            raise ValueError("Unknown VisDrone sequence")
        if sequence in self._annotation_cache:
            return self._annotation_cache[sequence]
        if self._dataset_dir is not None:
            annotation_path = self._dataset_dir / "annotations" / f"{sequence}.txt"
            try:
                lines = annotation_path.read_text(encoding="utf-8").splitlines()
            except FileNotFoundError as exc:
                raise FileNotFoundError(f"Annotations were not found for {sequence}") from exc
        else:
            member = f"{self.root}/annotations/{sequence}.txt"
            with zipfile.ZipFile(self.archive) as zipped:
                try:
                    lines = zipped.read(member).decode("utf-8").splitlines()
                except KeyError as exc:
                    raise FileNotFoundError(f"Annotations were not found for {sequence}") from exc
        by_frame: dict[int, list[dict[str, Any]]] = defaultdict(list)
        ignored_by_frame: dict[int, list[dict[str, Any]]] = defaultdict(list)

        for line in lines:
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 10:
                continue
            try:
                frame, target, x, y, width, height, score, category = map(int, parts[:8])
            except ValueError:
                continue
            box = [x, y, width, height]
            if width <= 0 or height <= 0:
                continue
            is_ignored = score <= 0 or category in {0, 11} or category not in CATEGORY_NAMES
            if is_ignored:
                reasons = []
                if score <= 0:
                    reasons.append("score_zero")
                if category == 0:
                    reasons.append("ignored_region_category")
                elif category == 11:
                    reasons.append("others_category")
                elif category not in CATEGORY_NAMES:
                    reasons.append("unsupported_category")
                ignored_by_frame[frame].append({
                    "entity_id": f"{sequence}:ignore:{target}",
                    "label": "ignored_region",
                    "name": "Ignored region" if category == 0 else "Other / ignored annotation",
                    "category_id": category,
                    "ignore_reason": ",".join(reasons),
                    "bbox": box,
                    "source": "visdrone_ignored_annotation",
                })
                continue
            label, name = CATEGORY_NAMES[category]
            by_frame[frame].append(
                {
                    "entity_id": f"{sequence}:gt:{target}",
                    "label": label,
                    "name": name,
                    "confidence": 1.0,
                    "bbox": box,
                    "source": "visdrone_ground_truth",
                }
            )
        result = (dict(by_frame), dict(ignored_by_frame))
        self._annotation_cache[sequence] = result
        return result
