from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from .models import Entity


ZONE_ALIASES = {
    "gate": "main gate",
    "main gate": "main gate",
    "garage": "garage",
    "perimeter": "perimeter",
    "loading dock": "loading dock",
    "loading bay": "loading dock",
}
LABEL_TERMS = {
    "person": ("person", "people", "man", "woman", "pedestrian", "pedestrain", "padestrian"),
    "truck": ("truck", "pickup", "pick-up", "picup", "pickup truck", "f150", "f-150"),
    "car": ("car", "sedan"),
    "van": ("van",),
    "vehicle": ("vehicle", "vehicles", "vehical", "vechicle", "vechical"),
    "drone": ("drone", "uav"),
    "smoke": ("smoke",),
    "fire": ("fire", "flames"),
}
COLORS = ("blue", "black", "white", "red", "silver", "gray", "grey", "green", "yellow")


def normalize_zone(value: str | None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = re.sub(r"\s+", " ", value.strip().lower())
    for alias, zone in ZONE_ALIASES.items():
        if alias in normalized:
            return zone
    return normalized


class FrameParser:
    """Turn scenario descriptions into stable, low-confidence structured entities."""

    def __init__(self) -> None:
        self._generated_ids: dict[str, int] = defaultdict(int)
        self._identity_ids: dict[tuple[str, str, str], str] = {}

    def parse(self, record: dict[str, Any]) -> tuple[str, list[Entity]]:
        description = str(record.get("frame") or record.get("description") or "").strip()
        telemetry = record.get("telemetry") or {}
        fallback_zone = normalize_zone(telemetry.get("zone"))

        explicit = record.get("entities")
        if explicit is not None:
            if not isinstance(explicit, list):
                raise ValueError("entities must be a list when provided")
            return description, [
                Entity.from_mapping(item, fallback_zone)
                for item in explicit
                if isinstance(item, dict)
            ]

        lower = description.lower()
        explicit_id = re.search(r"\[\s*id\s*=\s*([a-z0-9_.-]+)\s*\]", lower)
        zone = normalize_zone(next((z for z in ZONE_ALIASES if z in lower), fallback_zone))
        color = next((c for c in COLORS if re.search(rf"\b{c}\b", lower)), None)
        found: list[str] = []
        for label, terms in LABEL_TERMS.items():
            if any(self._positive_mention(lower, term) for term in terms):
                found.append(label)
        if not found and re.search(r"\bunknown object\b|\bunidentified object\b", lower):
            found.append("unknown")

        entities: list[Entity] = []
        for label in found:
            model_name = "Ford F150" if "ford" in lower and label == "truck" else None
            name = " ".join(part for part in (color.title() if color else "", model_name or label.title()) if part)
            identity_key = (label, color or "", zone or "")
            if explicit_id:
                entity_id = explicit_id.group(1)
            elif identity_key in self._identity_ids:
                entity_id = self._identity_ids[identity_key]
            else:
                self._generated_ids[label] += 1
                entity_id = f"{label}_{self._generated_ids[label]}"
                self._identity_ids[identity_key] = entity_id
            entities.append(
                Entity(
                    entity_id=entity_id,
                    label=label,
                    name=name,
                    zone=zone,
                    color=color,
                    confidence=0.65,
                    source="text_parser",
                )
            )
        return description, entities

    @staticmethod
    def _positive_mention(text: str, term: str) -> bool:
        for match in re.finditer(rf"\b{re.escape(term)}\b", text):
            prefix = text[max(0, match.start() - 36):match.start()]
            if re.search(r"\b(?:no|not|without|never)\s+(?:\w+\s+){0,2}$", prefix):
                continue
            return True
        return False
