from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Entity:
    entity_id: str
    label: str
    name: str
    zone: str | None
    color: str | None = None
    confidence: float = 1.0
    source: str = "scenario"
    bbox: tuple[float, float, float, float] | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any], fallback_zone: str | None) -> "Entity":
        label = str(value.get("label") or "unknown").strip().lower()
        zone = value.get("zone") or fallback_zone
        name = str(value.get("name") or label.replace("_", " ").title()).strip()
        try:
            confidence = float(value.get("confidence", 1.0))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(confidence, 1.0))
        raw_bbox = value.get("bbox")
        bbox = None
        if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4:
            try:
                bbox = tuple(float(part) for part in raw_bbox)
            except (TypeError, ValueError):
                bbox = None
        return cls(
            entity_id=str(value.get("id") or value.get("entity_id") or f"{label}_unknown"),
            label=label,
            name=name,
            zone=str(zone).strip().lower() if zone else None,
            color=str(value["color"]).strip().lower() if value.get("color") else None,
            confidence=confidence,
            source=str(value.get("source", "scenario")),
            bbox=bbox,
        )


@dataclass(frozen=True)
class FrameInput:
    timestamp: str
    description: str
    telemetry: dict[str, Any]
    entities: list[Entity]
    source_mode: str = "text"
