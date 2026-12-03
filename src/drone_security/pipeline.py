from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from threading import Event, Lock, Thread
from time import sleep
from typing import Any, Callable

from .audit import EventStore
from .models import Entity
from .parser import FrameParser, normalize_zone
from .rules import ContextRules
from .storage import FrameDatabase


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCENARIO = ROOT / "data" / "scenarios" / "night_watch.json"
DEFAULT_RULES = ROOT / "data" / "config" / "rules.json"
SUMMARY_EVERY = 4


class DroneSecurityPipeline:
    def __init__(self, database: FrameDatabase, audit: EventStore):
        self.database = database
        self.audit = audit
        self.parser = FrameParser()
        rule_settings = json.loads(DEFAULT_RULES.read_text(encoding="utf-8"))
        if not isinstance(rule_settings, dict):
            raise ValueError(f"Rule settings must be a JSON object: {DEFAULT_RULES}")
        self._rule_settings = dict(rule_settings)
        rule_options = {**rule_settings, "restricted_zones": set(rule_settings.get("restricted_zones", []))}
        self.rules = ContextRules(**rule_options)
        self._run_rules: dict[str, ContextRules] = {}
        self._frame_notes: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self._processed: dict[str, int] = defaultdict(int)
        self._lock = Lock()

    def begin_run(self, run_id: str) -> None:
        with self._lock:
            self._frame_notes[run_id] = []
            self._processed[run_id] = 0
            rule_options = {
                **self._rule_settings,
                "restricted_zones": set(self._rule_settings.get("restricted_zones", [])),
            }
            self._run_rules[run_id] = ContextRules(**rule_options)

    def _rules_for_run(self, run_id: str | None) -> ContextRules:
        if not run_id:
            return self.rules
        with self._lock:
            return self._run_rules.setdefault(run_id, self.rules)

    def process_record(
        self, record: dict[str, Any], index: int, run_id: str | None = None
    ) -> dict[str, Any]:
        if not isinstance(record, dict):
            raise ValueError(f"Record {index + 1} must be an object")
        timestamp = str(record.get("time") or record.get("timestamp") or "")
        try:
            parsed_time = datetime.fromisoformat(timestamp)
        except ValueError as exc:
            raise ValueError(f"Record {index + 1} has an invalid ISO timestamp: {timestamp!r}") from exc
        if parsed_time.tzinfo is None:
            raise ValueError(f"Record {index + 1} timestamp must include a timezone offset")

        raw_telemetry = record.get("telemetry") or {}
        if not isinstance(raw_telemetry, dict):
            raise ValueError(f"Record {index + 1} telemetry must be an object")
        telemetry = dict(raw_telemetry)
        for field in ("lat", "lon", "alt_m", "battery"):
            if telemetry.get(field) is not None:
                try:
                    telemetry[field] = float(telemetry[field])
                except (TypeError, ValueError):
                    telemetry[field] = None
        source_mode = str(record.get("source_mode") or "text")
        description, entities = self.parser.parse(record)
        raw_clear_zones = record.get("clear_zones", [])
        if not isinstance(raw_clear_zones, list) or any(not isinstance(zone, str) for zone in raw_clear_zones):
            raise ValueError(f"Record {index + 1} clear_zones must be a list of zone names")
        clear_zones = sorted({zone for value in raw_clear_zones if (zone := normalize_zone(value))})
        if source_mode == "image_inference" and clear_zones:
            raise ValueError("Image frames cannot provide explicit property clear-zone telemetry")
        entity_zones = {normalize_zone(entity.zone) for entity in entities}
        if entity_zones.intersection(clear_zones):
            raise ValueError(f"Record {index + 1} marks a zone both occupied and explicitly clear")
        telemetry["zone"] = telemetry.get("zone") or (entities[0].zone if entities else None)
        description_source = str(record.get("description_source") or "scenario_text")
        run_id = run_id or record.get("run_id")
        image_path = record.get("image_path")
        source_ref = record.get("source_ref")
        frame_id = self.database.add_frame(
            timestamp,
            telemetry,
            description,
            source_mode,
            image_path,
            description_source,
            source_ref,
            run_id=run_id,
            sample_index=record.get("sample_index"),
            source_frame=record.get("source_frame"),
            source_frame_count=record.get("source_frame_count"),
            image_width=record.get("image_width"),
            image_height=record.get("image_height"),
            detector_ms=record.get("detector_ms"),
            ground_truth_available=bool(record.get("ground_truth_available", False)),
            telemetry_source=record.get("telemetry_source"),
            telemetry_sample_index=record.get("telemetry_sample_index"),
        )
        object_rows = []
        for entity in entities:
            payload = {
                "entity_id": entity.entity_id,
                "label": entity.label,
                "name": entity.name,
                "color": entity.color,
                "zone": entity.zone,
                "confidence": entity.confidence,
                "source": entity.source,
                "bbox": entity.bbox,
            }
            object_rows.append(payload)
        self.database.add_objects(frame_id, object_rows)
        ground_truth_rows = []
        for item in record.get("ground_truth", []):
            if isinstance(item, dict):
                ground_truth_rows.append(item)
        self.database.add_ground_truths(frame_id, ground_truth_rows)
        ignored_region_rows = []
        for item in record.get("ignore_regions", []):
            if isinstance(item, dict):
                ignored_region_rows.append(item)
        self.database.add_ignored_regions(frame_id, ignored_region_rows)
        flags = [str(flag) for flag in record.get("flags", []) if flag]
        for flag in flags:
            self.database.add_flag(frame_id, "perception_contradiction", flag)
            self.audit.append(
                "perception/contradiction",
                {"frame_id": frame_id, "run_id": run_id, "source_ref": record.get("source_ref"), "detail": flag},
            )
        for zone in clear_zones:
            detail = f"Explicit clear-zone input from source record: {zone}."
            self.database.add_flag(frame_id, "clear_zone_input", detail)
            self.audit.append(
                "context/zone_clear_input",
                {"frame_id": frame_id, "run_id": run_id, "zone": zone, "source_mode": source_mode},
            )

        events, alerts = self._rules_for_run(str(run_id) if run_id else None).observe(
            parsed_time,
            frame_id,
            entities,
            description,
            telemetry.get("battery"),
            telemetry.get("zone"),
            clear_zones,
        )
        for event in events:
            event_id = self.database.add_event(
                timestamp,
                event.kind,
                event.entity_id,
                event.zone,
                event.sentence,
                frame_id,
            )
            self.audit.append(
                "event/recorded",
                {
                    "event_id": event_id,
                    "frame_id": frame_id,
                    "run_id": run_id,
                    "kind": event.kind,
                    "entity_id": event.entity_id,
                    "zone": event.zone,
                    "sentence": event.sentence,
                },
            )
        saved_alerts = []
        for alert in alerts:
            alert_sentence = alert.sentence
            if str(record.get("telemetry_source") or "").startswith("simulated_profile:"):
                alert_sentence = f"SIMULATED TELEMETRY PROFILE: {alert_sentence}"
            alert_id = self.database.add_alert(
                timestamp,
                alert.rule,
                alert.severity,
                alert_sentence,
                alert.entity_id,
                frame_id,
                zone=alert.zone,
            )
            saved_alerts.append({**alert.__dict__, "sentence": alert_sentence})
            self.audit.append(
                "alert/raised",
                {
                    "alert_id": alert_id,
                    "frame_id": frame_id,
                    "run_id": run_id,
                    "rule": alert.rule,
                    "severity": alert.severity,
                    "entity_id": alert.entity_id,
                    "zone": alert.zone,
                    "sentence": alert_sentence,
                },
            )

        with self._lock:
            key = str(run_id or "__unscoped__")
            self._processed[key] += 1
            self._frame_notes[key].append((timestamp, description))
            if self._processed[key] % SUMMARY_EVERY == 0:
                self._save_rolling_summary(key)

        result = {
            "frame_id": frame_id,
            "timestamp": timestamp,
            "description": description,
            "source_mode": source_mode,
            "description_source": description_source,
            "image_path": image_path,
            "source_ref": source_ref,
            "run_id": run_id,
            "telemetry": telemetry,
            "clear_zones": clear_zones,
            "objects": object_rows,
            "ground_truth": ground_truth_rows,
            "ignore_regions": ignored_region_rows,
            "flags": flags,
            "events": [event.__dict__ for event in events],
            "alerts": saved_alerts,
        }
        self.audit.append("frame/processed", result)
        return result

    def _save_rolling_summary(self, run_id: str) -> None:
        notes = self._frame_notes.get(run_id, [])
        if not notes:
            return
        first_ts, last_ts = notes[0][0], notes[-1][0]
        descriptions = [text for _, text in notes if text]
        summary = "; ".join(descriptions[-SUMMARY_EVERY:])
        self.database.add_summary(first_ts, last_ts, summary, None if run_id == "__unscoped__" else run_id)
        self.audit.append(
            "summary/created",
            {"run_id": run_id, "ts_from": first_ts, "ts_to": last_ts, "text": summary},
        )
        self._frame_notes[run_id] = []

    def flush_summary(self, run_id: str | None = None) -> None:
        with self._lock:
            if run_id is not None:
                self._save_rolling_summary(run_id)
            else:
                for key in list(self._frame_notes):
                    self._save_rolling_summary(key)

    def apply_caption(
        self,
        frame_id: int,
        caption: str,
        source: str,
        flags: list[str],
        status: str,
        caption_ms: float | None = None,
    ) -> None:
        """Store a VLM candidate separately from the detector-derived description."""
        run_id = self.database.frame_run_id(frame_id)
        self.database.update_caption(frame_id, caption, source, status, caption_ms)
        for flag in flags:
            self.database.add_flag(frame_id, "perception_contradiction", flag)
            self.audit.append("perception/contradiction", {"frame_id": frame_id, "run_id": run_id, "detail": flag})
        self.audit.append(
            "caption/generated",
            {"frame_id": frame_id, "run_id": run_id,
             "source": source, "caption": caption, "status": status, "latency_ms": caption_ms},
        )


class ScenarioRunner:
    def __init__(self, pipeline: DroneSecurityPipeline, scenario_path: Path = DEFAULT_SCENARIO):
        self.pipeline = pipeline
        self.scenario_path = scenario_path
        self._thread = None
        self._stop = Event()
        self._lock = Lock()
        self._state: dict[str, Any] = {
            "running": False,
            "current_index": 0,
            "total": 0,
            "rejected_records": 0,
            "current_frame": None,
            "error": None,
        }

    def start(self, interval_seconds: float = 0.7) -> dict[str, Any]:
        with self._lock:
            if self._state["running"]:
                return dict(self._state)
            scenario = json.loads(self.scenario_path.read_text(encoding="utf-8"))
            records = scenario.get("records", [])
            source_name = scenario.get("name", self.scenario_path.stem)
            run_id = self.pipeline.database.create_run(
                "text",
                source_name,
                expected_frames=len(records),
                metadata={"timezone": scenario.get("timezone", "local"), "zones": scenario.get("zones", [])},
            )
            self.pipeline.begin_run(run_id)
            self._stop.clear()
            self._state = {
                "running": True,
                "run_id": run_id,
                "current_index": 0,
                "total": len(records),
                "rejected_records": 0,
                "current_frame": None,
                "error": None,
                "scenario": source_name,
            }
            self._thread = Thread(
                target=self._run,
                args=(records, interval_seconds, run_id),
                daemon=True,
                name="drone-scenario",
            )
            self._thread.start()
            return dict(self._state)

    def stop(self) -> dict[str, Any]:
        self._stop.set()
        return self.status()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def _run(self, records: list[dict[str, Any]], interval_seconds: float, run_id: str) -> None:
        processed = 0
        try:
            for index, record in enumerate(records, start=1):
                if self._stop.is_set():
                    break
                try:
                    result = self.pipeline.process_record(record, index - 1, run_id)
                    processed += 1
                except Exception as exc:
                    self.pipeline.audit.append(
                        "record/rejected",
                        {"run_id": run_id, "record_index": index, "reason": str(exc), "record": record},
                    )
                    with self._lock:
                        self._state["rejected_records"] += 1
                        self._state["current_index"] = index
                    if index < len(records):
                        sleep(interval_seconds)
                    continue
                with self._lock:
                    self._state["current_index"] = index
                    self._state["current_frame"] = result
                self.pipeline.database.update_run(run_id, processed_frames=processed)
                if index < len(records):
                    sleep(interval_seconds)
        except Exception as exc:
            with self._lock:
                self._state["error"] = str(exc)
        finally:
            self.pipeline.flush_summary(run_id)
            error = self._state.get("error")
            stopped = self._stop.is_set()
            status = "failed" if error else "stopped" if stopped and processed < len(records) else "complete"
            self.pipeline.database.update_run(
                run_id,
                status=status,
                processed_frames=processed,
                error=str(error) if error else None,
            )
            with self._lock:
                self._state["running"] = False
                self._state["run_status"] = status


def load_scenario(path: Path = DEFAULT_SCENARIO) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))
