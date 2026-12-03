"""Explicit simulated telemetry profiles for image replay.

The profile is derived from the configured text scenario, but only numeric
flight telemetry is reused. Scenario zones, entities, and location claims are
intentionally excluded from image runs. Mapping is by normalized sample order,
not by source capture timestamp.
"""

from __future__ import annotations

import json
from math import floor
from pathlib import Path
from typing import Any

from .pipeline import DEFAULT_SCENARIO


PROFILE_ID = "night_watch_numeric"
PROFILE_ALIGNMENT = "normalized_sample_position_hold"
PROFILE_DESCRIPTION = (
    "Simulated numeric flight telemetry extracted from the configured scenario. "
    "Values are aligned by normalized replay sample position, not synchronized "
    "to the VisDrone capture clock; scenario zones, GPS, and entities are excluded."
)


def _scenario_payload(path: Path = DEFAULT_SCENARIO) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
        raise ValueError(f"Telemetry source must contain scenario records: {path}")
    return payload


def _measurements(path: Path = DEFAULT_SCENARIO) -> list[dict[str, float]]:
    payload = _scenario_payload(path)
    output: list[dict[str, float]] = []
    for record in payload["records"]:
        telemetry = record.get("telemetry") or {}
        values: dict[str, float] = {}
        for key in ("battery", "alt_m"):
            value = telemetry.get(key)
            if value is not None:
                try:
                    values[key] = float(value)
                except (TypeError, ValueError):
                    continue
        if values:
            output.append(values)
    return output


def available_profiles(path: Path = DEFAULT_SCENARIO) -> list[dict[str, Any]]:
    """Describe profiles from the current scenario source, with provenance."""
    payload = _scenario_payload(path)
    values = _measurements(path)
    if not values:
        return []
    try:
        source = path.resolve().relative_to(Path(__file__).resolve().parents[2]).as_posix()
    except ValueError:
        source = path.name
    name = str(payload.get("name") or path.stem)
    return [{
        "id": PROFILE_ID,
        "label": f"{name} · numeric telemetry only",
        "source": source,
        "source_kind": "authored_simulation",
        "measurement_count": len(values),
        "alignment": PROFILE_ALIGNMENT,
        "description": PROFILE_DESCRIPTION,
    }]


def sample_profile(
    profile_id: str | None,
    sample_index: int,
    total_samples: int,
    path: Path = DEFAULT_SCENARIO,
    measurements: list[dict[str, float]] | None = None,
) -> tuple[dict[str, float | None], int | None]:
    """Return one held telemetry measurement and its 1-based source index."""
    if not profile_id:
        return {}, None
    if profile_id != PROFILE_ID:
        raise ValueError(f"Unknown simulated telemetry profile: {profile_id}")
    values = measurements if measurements is not None else _measurements(path)
    if not values:
        raise ValueError("The selected telemetry profile contains no numeric measurements")
    bounded_position = max(1, min(int(sample_index), max(1, int(total_samples))))
    progress = 0.0 if total_samples <= 1 else (bounded_position - 1) / (total_samples - 1)
    selected = min(len(values) - 1, floor(progress * (len(values) - 1)))
    return {**values[selected], "zone": None, "lat": None, "lon": None}, selected + 1


def profile_measurements(profile_id: str | None, path: Path = DEFAULT_SCENARIO) -> list[dict[str, float]]:
    if not profile_id:
        return []
    if profile_id != PROFILE_ID:
        raise ValueError(f"Unknown simulated telemetry profile: {profile_id}")
    return _measurements(path)


def profile_metadata(profile_id: str | None, path: Path = DEFAULT_SCENARIO) -> dict[str, Any] | None:
    if not profile_id:
        return None
    profile = next((item for item in available_profiles(path) if item["id"] == profile_id), None)
    if profile is None:
        raise ValueError(f"Unknown simulated telemetry profile: {profile_id}")
    return profile
