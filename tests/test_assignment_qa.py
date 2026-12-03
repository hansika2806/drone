from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from drone_security.agent import EvidenceQueryAgent
from drone_security.audit import EventStore
from drone_security.models import Entity
from drone_security.pipeline import DroneSecurityPipeline, ScenarioRunner
from drone_security.run_summary import build_run_summary
from drone_security.storage import FrameDatabase
from drone_security.telemetry_profiles import PROFILE_ID, available_profiles, sample_profile
from drone_security.video_replay import VideoReplayRunner
from drone_security.visdrone import VisDroneArchive
from scripts.evaluate_visdrone_run import list_run_frames


class AssignmentQaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.database = FrameDatabase(root / "qa.sqlite3")
        self.audit = EventStore(root / "audit.jsonl")
        self.pipeline = DroneSecurityPipeline(self.database, self.audit)
        self.agent = EvidenceQueryAgent(self.database)
        self.index = 0

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_evaluation_cli_pages_past_dashboard_frame_limit(self) -> None:
        rows = [{"frame_id": frame_id} for frame_id in range(450)]

        class PagedDatabase:
            def list_frames(self, limit: int, offset: int, **_filters: object) -> list[dict[str, int]]:
                return rows[offset:offset + limit]

        indexed = list_run_frames(PagedDatabase(), "eval-run")  # type: ignore[arg-type]
        self.assertEqual(len(indexed), 450)
        self.assertEqual(indexed[0]["frame_id"], 0)
        self.assertEqual(indexed[-1]["frame_id"], 449)

    def test_video_replay_accepts_and_persists_explicit_source_frames(self) -> None:
        image_buffer = BytesIO()
        Image.new("RGB", (24, 24), "gray").save(image_buffer, format="JPEG")
        image_bytes = image_buffer.getvalue()

        class Archive:
            def frame_indices(self, sequence: str) -> list[int]:
                return [1, 2, 3, 4]

            def annotations(self, sequence: str) -> dict[int, list[dict[str, object]]]:
                return {}

            def read_image(self, sequence: str, frame_index: int) -> bytes:
                return image_bytes

        class EmptyDetector:
            model_id = "qa-explicit-sample"
            threshold = 0.35

            def detect(self, image: Image.Image) -> list[Entity]:
                return []

        replay = VideoReplayRunner(
            Archive(), self.pipeline, self.audit, detector=EmptyDetector()  # type: ignore[arg-type]
        )
        started = replay.start(
            "qa-explicit", interval_seconds=0.001, frame_step=3,
            sampled_frame_indices=[2, 4],
        )
        deadline = time.monotonic() + 3
        while replay.status()["running"] and time.monotonic() < deadline:
            time.sleep(0.01)

        self.assertFalse(replay.status()["running"])
        saved_run = next(row for row in self.database.list_runs() if row["run_id"] == started["run_id"])
        self.assertEqual(saved_run["expected_frames"], 2)
        self.assertEqual(saved_run["processed_frames"], 2)
        self.assertEqual(saved_run["metadata"]["frame_selection"], "explicit source-frame index list")
        self.assertEqual(saved_run["metadata"]["sampled_frame_indices"], [2, 4])
        frames = self.database.list_frames(run_id=started["run_id"], limit=10)
        self.assertEqual(sorted(row["source_frame"] for row in frames), [2, 4])

    def test_video_replay_rejects_invalid_explicit_source_frame_selection(self) -> None:
        class Archive:
            def frame_indices(self, sequence: str) -> list[int]:
                return [1, 2, 3]

            def annotations(self, sequence: str) -> dict[int, list[dict[str, object]]]:
                return {}

        replay = VideoReplayRunner(
            Archive(), self.pipeline, self.audit  # type: ignore[arg-type]
        )
        for invalid in ([2, 2], [3, 1], [4], []):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                replay.start("qa-invalid", sampled_frame_indices=list(invalid))

    def test_legacy_run_migration_preserves_rows_and_marks_unknown_boundaries(self) -> None:
        legacy_path = Path(self.temp.name) / "legacy-fixture.sqlite3"
        legacy_database = FrameDatabase(legacy_path)
        legacy_pipeline = DroneSecurityPipeline(
            legacy_database, EventStore(Path(self.temp.name) / "legacy-audit.jsonl")
        )
        legacy_pipeline.process_record(
            self.record("2026-12-02T12:00:00+05:30", "Legacy Blue Ford F150 at garage", self.truck()),
            0,
        )

        migrated = FrameDatabase(legacy_path)
        runs = migrated.list_runs()
        text_group = next(run for run in runs if run["run_id"] == "legacy-text")
        frames = migrated.list_frames(run_id="legacy-text", limit=10)

        self.assertEqual(text_group["frame_count"], 1)
        self.assertTrue(text_group["metadata"]["legacy_group"])
        self.assertFalse(text_group["metadata"]["run_boundaries_known"])
        self.assertEqual(len(frames), 1)
        self.assertIn("Legacy Blue Ford F150", frames[0]["description"])

    def test_detector_load_failure_keeps_source_frame_and_warning(self) -> None:
        image_buffer = BytesIO()
        Image.new("RGB", (24, 24), "gray").save(image_buffer, format="JPEG")
        image_bytes = image_buffer.getvalue()

        class OneFrameArchive:
            def frame_indices(self, sequence: str) -> list[int]:
                return [1]

            def annotations(self, sequence: str) -> dict[int, list[dict[str, object]]]:
                return {}

            def read_image(self, sequence: str, frame_index: int) -> bytes:
                return image_bytes

        class BrokenDetector:
            model_id = "qa-broken-detector"
            threshold = 0.35

            def load(self) -> None:
                raise OSError("weights unavailable for QA")

            def detect(self, image: Image.Image) -> list[Entity]:
                raise AssertionError("detect must not run after detector load fails")

        replay = VideoReplayRunner(
            OneFrameArchive(), self.pipeline, self.audit, detector=BrokenDetector()  # type: ignore[arg-type]
        )
        started = replay.start("qa-model-fallback", frame_step=1)
        deadline = time.monotonic() + 3
        while replay.status()["running"] and time.monotonic() < deadline:
            time.sleep(0.01)

        status = replay.status()
        frames = self.database.list_frames(run_id=started["run_id"], limit=10)
        self.assertFalse(status["running"])
        self.assertEqual(status["run_status"], "complete")
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0]["source_frame"], 1)
        self.assertEqual(self.database.list_objects(frames[0]["frame_id"]), [])
        self.assertIn("Detector unavailable", frames[0]["description"])
        self.assertIn("Detector unavailable: weights unavailable for QA", status["warnings"])

    @staticmethod
    def record(
        timestamp: str,
        description: str,
        entities: list[dict[str, object]] | None = None,
        telemetry: dict[str, object] | None = None,
        ground_truth: list[dict[str, object]] | None = None,
        clear_zones: list[str] | None = None,
    ) -> dict[str, object]:
        return {
            "time": timestamp,
            "frame": description,
            "entities": entities or [],
            "telemetry": telemetry or {},
            "ground_truth": ground_truth or [],
            "clear_zones": clear_zones or [],
        }

    def process(self, record: dict[str, object]) -> dict[str, object]:
        result = self.pipeline.process_record(record, self.index)
        self.index += 1
        return result

    @staticmethod
    def person(zone: str = "main gate") -> list[dict[str, object]]:
        return [{"id": "person-a", "label": "person", "name": "Person", "zone": zone}]

    @staticmethod
    def truck(zone: str = "garage") -> list[dict[str, object]]:
        return [{"id": "truck-a", "label": "truck", "name": "Blue Ford F150", "color": "blue", "zone": zone}]

    def test_noon_truck_is_indexed_with_zone_and_agent_evidence(self) -> None:
        self.process(self.record(
            "2026-12-02T12:00:00+05:30", "Blue Ford F150 at garage", self.truck(),
            {"zone": "garage", "alt_m": 15, "battery": 64},
        ))

        rows = self.database.query_objects("truck", date="2026-12-02", zone="garage")
        answer = self.agent.answer("all truck events at garage on 2026-12-02")

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Blue Ford F150")
        self.assertEqual(rows[0]["zone"], "garage")
        self.assertEqual(answer["tool"], "event_search")
        self.assertEqual(len(answer["evidence"]), 1)
        self.assertIn("frame_id", answer["evidence"][0])

    def test_night_gate_loitering_alert_fires_once_after_one_minute(self) -> None:
        for timestamp in (
            "2026-12-02T00:00:00+05:30",
            "2026-12-02T00:01:00+05:30",
            "2026-12-02T00:02:00+05:30",
        ):
            self.process(self.record(timestamp, "Person standing at main gate", self.person()))

        alerts = [row for row in self.database.list_alerts() if row["rule"] == "night_gate_loitering"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["severity"], "high")

    def test_same_person_at_noon_does_not_trigger_night_rule(self) -> None:
        for timestamp in ("2026-12-02T12:00:00+05:30", "2026-12-02T12:01:00+05:30"):
            self.process(self.record(timestamp, "Person standing at main gate", self.person()))

        self.assertFalse(any(row["rule"] == "night_gate_loitering" for row in self.database.list_alerts()))

    def test_night_window_crosses_midnight(self) -> None:
        self.process(self.record("2026-12-02T23:59:00+05:30", "Person at main gate", self.person()))
        self.process(self.record("2026-12-03T00:01:00+05:30", "Person still at main gate", self.person()))

        alerts = [row for row in self.database.list_alerts() if row["rule"] == "night_gate_loitering"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["ts"], "2026-12-03T00:01:00+05:30")

    def test_repeated_truck_frames_count_once_and_return_counts_as_second_entry(self) -> None:
        from datetime import datetime, timedelta

        start = datetime.fromisoformat("2026-12-02T12:00:00+05:30")
        for offset in range(10):
            timestamp = (start + timedelta(seconds=offset * 10)).isoformat()
            self.process(self.record(timestamp, "Blue Ford F150 remains at garage", self.truck()))
        self.process(self.record(
            "2026-12-02T12:06:31+05:30", "Garage entrance clear",
            clear_zones=["garage"],
        ))
        self.process(self.record("2026-12-02T12:06:40+05:30", "Blue Ford F150 returned to garage", self.truck()))

        entries = self.database.count_entries("truck", date="2026-12-02")
        events = self.database.query_events(100, label="truck", date="2026-12-02")
        self.assertEqual(entries, 2)
        self.assertEqual(sum(event["type"] == "appeared" for event in events), 1)
        self.assertEqual(sum(event["type"] == "reentered" for event in events), 1)

    def test_missing_detections_do_not_establish_that_an_entity_left(self) -> None:
        self.process(self.record("2026-12-02T12:00:00+05:30", "Truck at garage", self.truck()))
        self.process(self.record("2026-12-02T12:08:00+05:30", "Drone observes another zone"))
        self.process(self.record("2026-12-02T12:09:00+05:30", "Truck visible at garage again", self.truck()))

        events = self.database.query_events(100, label="truck", date="2026-12-02")
        entries = self.database.count_entries("truck", date="2026-12-02")
        self.assertEqual(entries, 1)
        self.assertTrue(any(event["type"] == "observation_gap" for event in events))
        self.assertFalse(any(event["type"] in {"left", "absence_confirmed", "reentered"} for event in events))

    def test_smoke_and_low_battery_raise_safety_alerts(self) -> None:
        entities = [{"id": "smoke-a", "label": "smoke", "name": "Smoke", "zone": "perimeter"}]
        self.process(self.record(
            "2026-12-02T18:00:00+05:30", "Smoke visible near the perimeter", entities,
            {"zone": "perimeter", "battery": 19},
        ))

        rules = {row["rule"] for row in self.database.list_alerts()}
        self.assertEqual(rules, {"smoke_or_fire", "low_battery"})

    def test_missing_telemetry_and_unknown_object_are_preserved(self) -> None:
        result = self.process(self.record(
            "2026-12-02T14:00:00+05:30", "Unidentified equipment observed",
            [{"id": "equipment-a", "label": "unclassified_equipment", "name": "Unclassified equipment"}],
        ))

        self.assertIsNone(result["telemetry"]["zone"])
        objects = self.database.query_objects("unclassified_equipment")
        self.assertEqual(len(objects), 1)
        self.assertIsNone(objects[0]["zone"])

    def test_ground_truth_is_stored_separately_from_model_objects(self) -> None:
        result = self.process(self.record(
            "2026-12-02T14:00:00+05:30", "Person visible", self.person("garage"),
            ground_truth=[{"label": "truck", "name": "Annotated truck", "bbox": [10, 20, 30, 40]}],
        ))

        self.assertEqual([row["label"] for row in result["objects"]], ["person"])
        self.assertEqual([row["label"] for row in result["ground_truth"]], ["truck"])
        self.assertEqual(self.database.list_objects(result["frame_id"])[0]["label"], "person")
        self.assertEqual(self.database.list_ground_truth(result["frame_id"])[0]["label"], "truck")

    def test_evaluation_can_filter_stored_candidates_by_confidence(self) -> None:
        run_id = self.database.create_run("image_inference", "QA confidence run")
        frame_id = self.database.add_frame(
            "2026-12-02T14:00:00+05:30", {}, "Scored test frame", "image_inference",
            source_ref="qa/0000001.jpg", run_id=run_id, source_frame=1,
            ground_truth_available=True,
        )
        self.database.add_object(frame_id, {
            "entity_id": "high", "label": "person", "name": "Person",
            "confidence": 0.8, "source": "qa-model", "bbox": (10, 10, 20, 20),
        })
        self.database.add_object(frame_id, {
            "entity_id": "low", "label": "person", "name": "Person",
            "confidence": 0.4, "source": "qa-model", "bbox": (50, 50, 20, 20),
        })
        self.database.add_ground_truth(frame_id, {
            "entity_id": "truth", "label": "person", "name": "Person",
            "bbox": (10, 10, 20, 20),
        })

        baseline = self.database.detection_metrics(run_id=run_id)
        filtered = self.database.detection_metrics(run_id=run_id, min_confidence=0.5)
        self.assertEqual((baseline["prediction_boxes"], baseline["false_positives"]), (2, 1))
        self.assertEqual((filtered["prediction_boxes"], filtered["false_positives"]), (1, 0))
        self.assertEqual(filtered["true_positives"], 1)

    def test_evaluation_excludes_candidates_inside_dataset_ignore_regions(self) -> None:
        run_id = self.database.create_run("image_inference", "QA ignore-region run")
        frame_id = self.database.add_frame(
            "2026-12-02T14:00:00+05:30", {}, "Ignored-region scoring test", "image_inference",
            source_ref="qa/0000001.jpg", run_id=run_id, source_frame=1,
            ground_truth_available=True,
        )
        self.database.add_object(frame_id, {
            "entity_id": "matched", "label": "person", "name": "Person",
            "confidence": 0.8, "source": "qa-model", "bbox": (10, 10, 20, 20),
        })
        self.database.add_object(frame_id, {
            "entity_id": "inside-ignore", "label": "person", "name": "Person",
            "confidence": 0.6, "source": "qa-model", "bbox": (50, 50, 10, 10),
        })
        self.database.add_ground_truth(frame_id, {
            "entity_id": "truth", "label": "person", "name": "Person",
            "bbox": (10, 10, 20, 20),
        })
        self.database.add_ignored_region(frame_id, {
            "entity_id": "ignore-1", "name": "Ignored region", "category_id": 0,
            "ignore_reason": "ignored_region_category", "bbox": (45, 45, 25, 25),
        })

        metrics = self.database.detection_metrics(run_id=run_id)
        self.assertEqual(metrics["raw_prediction_boxes"], 2)
        self.assertEqual(metrics["ignored_prediction_boxes"], 1)
        self.assertEqual(metrics["prediction_boxes"], 1)
        self.assertEqual((metrics["true_positives"], metrics["false_positives"], metrics["false_negatives"]), (1, 0, 0))

    def test_class_agnostic_metric_separates_localization_from_class_label(self) -> None:
        run_id = self.database.create_run("image_inference", "QA class-agnostic run")
        frame_id = self.database.add_frame(
            "2026-12-02T14:00:00+05:30", {}, "Class mapping test", "image_inference",
            source_ref="qa/0000001.jpg", run_id=run_id, source_frame=1,
            ground_truth_available=True,
        )
        self.database.add_object(frame_id, {
            "entity_id": "prediction", "label": "person", "name": "Person",
            "confidence": 0.8, "source": "qa-model", "bbox": (10, 10, 20, 20),
        })
        self.database.add_ground_truth(frame_id, {
            "entity_id": "truth", "label": "truck", "name": "Truck",
            "bbox": (10, 10, 20, 20),
        })

        class_aware = self.database.detection_metrics(run_id=run_id)
        class_agnostic = self.database.detection_metrics(run_id=run_id, class_agnostic=True)
        self.assertEqual(class_aware["f1"], 0.0)
        self.assertEqual(class_agnostic["f1"], 1.0)

    def test_visdrone_parser_preserves_ignored_annotations_separately(self) -> None:
        root = Path(self.temp.name) / "VisDrone2019-VID-val"
        (root / "sequences" / "qa-sequence").mkdir(parents=True)
        (root / "annotations").mkdir()
        (root / "sequences" / "qa-sequence" / "0000001.jpg").write_bytes(b"frame placeholder")
        (root / "annotations" / "qa-sequence.txt").write_text(
            "1,1,10,10,10,10,1,1,0,0\n"
            "1,2,20,20,10,10,0,1,0,0\n"
            "1,3,30,30,10,10,1,0,0,0\n"
            "1,4,40,40,10,10,1,11,0,0\n",
            encoding="utf-8",
        )
        archive = VisDroneArchive(root)

        valid = archive.annotations("qa-sequence")[1]
        ignored = archive.ignored_regions("qa-sequence")[1]
        self.assertEqual(len(valid), 1)
        self.assertEqual(len(ignored), 3)
        self.assertEqual({row["category_id"] for row in ignored}, {0, 1, 11})

    def test_missing_query_evidence_is_reported_without_invention(self) -> None:
        answer = self.agent.answer("Where is the drone right now?")

        self.assertFalse(answer["evidence"])
        self.assertIn("do not have", answer["answer"].lower())

    def test_analyst_evidence_sample_deduplicates_repeated_object_rows_per_frame(self) -> None:
        details = EvidenceQueryAgent._details([
            {"frame_id": 23, "ts": "2026-12-03T08:30:04+05:30", "description": "Car candidates in source frame 184."},
            {"frame_id": 23, "ts": "2026-12-03T08:30:04+05:30", "description": "Car candidates in source frame 184."},
            {"frame_id": 24, "ts": "2026-12-03T08:30:05+05:30", "description": "Car candidates in source frame 199."},
        ])

        self.assertEqual(details.count("[frame 23]"), 1)
        self.assertIn("[frame 24]", details)

    def test_image_frame_is_indexed_before_slow_caption_finishes(self) -> None:
        image_buffer = BytesIO()
        Image.new("RGB", (24, 24), "green").save(image_buffer, format="JPEG")
        image_bytes = image_buffer.getvalue()
        caption_started = threading.Event()
        finish_caption = threading.Event()

        class FakeArchive:
            def frame_indices(self, sequence: str) -> list[int]:
                return [1]

            def annotations(self, sequence: str) -> dict[int, list[dict[str, object]]]:
                return {}

            def read_image(self, sequence: str, frame_index: int) -> bytes:
                return image_bytes

        class FakeDetector:
            model_id = "qa-detector"

            def detect(self, image: Image.Image) -> list[Entity]:
                return [Entity("person-a", "person", "Person", "main gate", bbox=(1, 1, 10, 10))]

        class SlowCaptioner:
            model_id = "qa-captioner"

            def describe(self, image: Image.Image, detections: list[Entity]) -> str:
                caption_started.set()
                finish_caption.wait(timeout=3)
                return "A person is visible in the frame."

        replay = VideoReplayRunner(
            FakeArchive(), self.pipeline, self.audit,
            detector=FakeDetector(), captioner=SlowCaptioner(),
        )
        replay.start("qa-sequence", caption_enabled=True)

        self.assertTrue(caption_started.wait(timeout=2), msg=str(replay.status()))
        self.assertEqual(len(self.database.list_frames()), 1)
        self.assertEqual(replay.status()["current_index"], 1)
        self.assertEqual(replay.status()["stage"], "captioning key frame")

        finish_caption.set()
        deadline = time.monotonic() + 3
        while replay.status()["running"] and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(replay.status()["running"])
        latest = self.database.latest_frame()
        self.assertIn("Detector observed Person", latest["description"])
        self.assertEqual(latest["caption"], "A person is visible in the frame.")
        self.assertEqual(latest["caption_status"], "unreviewed")

    def test_simulated_telemetry_profile_exposes_source_and_excludes_location(self) -> None:
        profiles = available_profiles()
        profile = next(row for row in profiles if row["id"] == PROFILE_ID)
        first, first_index = sample_profile(PROFILE_ID, 1, 2)
        last, last_index = sample_profile(PROFILE_ID, 2, 2)

        self.assertIn("data/scenarios/night_watch.json", profile["source"])
        self.assertIn("normalized_sample_position_hold", profile["alignment"])
        self.assertEqual(first["battery"], 82)
        self.assertEqual(last["battery"], 19)
        self.assertEqual((first_index, last_index), (1, 9))
        self.assertIsNone(first["zone"])
        self.assertIsNone(first["lat"])
        self.assertIsNone(first["lon"])

    def test_image_replay_aligns_simulated_telemetry_and_grounded_recommendation(self) -> None:
        image_buffer = BytesIO()
        Image.new("RGB", (24, 24), "gray").save(image_buffer, format="JPEG")
        image_bytes = image_buffer.getvalue()

        class TwoFrameArchive:
            def frame_indices(self, sequence: str) -> list[int]:
                return [1, 2]

            def annotations(self, sequence: str) -> dict[int, list[dict[str, object]]]:
                return {}

            def read_image(self, sequence: str, frame_index: int) -> bytes:
                return image_bytes

        class EmptyDetector:
            model_id = "qa-detector"
            threshold = 0.35

            def detect(self, image: Image.Image) -> list[Entity]:
                return []

        replay = VideoReplayRunner(
            TwoFrameArchive(), self.pipeline, self.audit, detector=EmptyDetector()
        )
        started = replay.start(
            "qa-sequence", interval_seconds=0.001, frame_step=1,
            telemetry_profile_id=PROFILE_ID,
        )
        deadline = time.monotonic() + 3
        while replay.status()["running"] and time.monotonic() < deadline:
            time.sleep(0.01)

        self.assertFalse(replay.status()["running"])
        frames = self.database.list_frames(run_id=started["run_id"], limit=10)
        self.assertEqual(len(frames), 2)
        first, last = sorted(frames, key=lambda row: row["sample_index"])
        self.assertEqual(first["battery"], 82)
        self.assertEqual(last["battery"], 19)
        self.assertEqual(last["telemetry_source"], f"simulated_profile:{PROFILE_ID}")
        self.assertEqual(last["telemetry_sample_index"], 9)
        self.assertIsNone(last["zone"])
        self.assertIsNone(last["drone_lat"])
        self.assertIsNone(last["drone_lon"])
        self.assertIn("zero candidate boxes", first["description"])
        self.assertIn("Simulated telemetry sample 9", last["description"])

        alerts = self.database.list_alerts(run_id=started["run_id"])
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["rule"], "low_battery")
        self.assertEqual(alerts[0]["frame_id"], last["frame_id"])
        self.assertEqual(alerts[0]["telemetry_source"], f"simulated_profile:{PROFILE_ID}")
        self.assertIn("SIMULATED TELEMETRY PROFILE", alerts[0]["sentence"])

        summary = build_run_summary(self.database, started["run_id"])
        self.assertIn("not capture-time telemetry", summary["sentence"])
        self.assertEqual(summary["recommendation_evidence"][0]["frame_id"], last["frame_id"])
        answer = self.agent.answer("What should I review next?", run_id=started["run_id"])
        self.assertIn("not evidence of a real drone condition", answer["answer"])
        self.assertEqual(answer["evidence"][0]["frame_id"], last["frame_id"])
        self.assertEqual(answer["tool"], "alert_search")

    def test_caption_inference_is_skipped_and_recorded_when_opted_out(self) -> None:
        image_buffer = BytesIO()
        Image.new("RGB", (24, 24), "green").save(image_buffer, format="JPEG")
        image_bytes = image_buffer.getvalue()

        class OneFrameArchive:
            def frame_indices(self, sequence: str) -> list[int]:
                return [1]

            def annotations(self, sequence: str) -> dict[int, list[dict[str, object]]]:
                return {}

            def read_image(self, sequence: str, frame_index: int) -> bytes:
                return image_bytes

        class EmptyDetector:
            model_id = "qa-detector"

            def detect(self, image: Image.Image) -> list[Entity]:
                return []

        class NeverCaptioner:
            model_id = "qa-captioner"

            def describe(self, image: Image.Image, detections: list[Entity]) -> str:
                raise AssertionError("Caption model must not run when opted out")

        replay = VideoReplayRunner(
            OneFrameArchive(), self.pipeline, self.audit,
            detector=EmptyDetector(), captioner=NeverCaptioner(),
        )
        started = replay.start("qa-sequence", caption_enabled=False)
        deadline = time.monotonic() + 3
        while replay.status()["running"] and time.monotonic() < deadline:
            time.sleep(0.01)

        self.assertFalse(replay.status()["running"])
        self.assertEqual(replay.status()["caption_count"], 0)
        run = next(row for row in self.database.list_runs() if row["run_id"] == started["run_id"])
        self.assertFalse(run["metadata"]["caption_enabled"])

    def test_scenario_zone_alert_is_saved_for_the_map(self) -> None:
        run_id = self.database.create_run("text", "QA scenario")
        self.pipeline.begin_run(run_id)
        self.pipeline.process_record(
            self.record("2026-12-02T00:00:00+05:30", "Person at main gate", self.person()),
            0, run_id,
        )
        self.pipeline.process_record(
            self.record("2026-12-02T00:01:00+05:30", "Person still at main gate", self.person()),
            1, run_id,
        )

        alerts = self.database.list_alerts(run_id=run_id)
        activity = self.database.zone_activity(run_id=run_id)
        self.assertEqual(alerts[0]["zone"], "main gate")
        self.assertTrue(any(row["category"] == "alert" and row["zone"] == "main gate" for row in activity))

    def test_image_candidates_remain_unlocated_and_are_separate_from_map_activity(self) -> None:
        run_id = self.database.create_run("image_inference", "QA image run")
        frame_id = self.database.add_frame(
            "2026-12-02T14:00:00+05:30", {}, "Detector observed Person in source frame 0000001.",
            "image_inference", source_ref="VisDrone/sequence/0000001.jpg", run_id=run_id,
            source_frame=1, ground_truth_available=True,
        )
        self.database.add_object(frame_id, {
            "entity_id": "qa-track-1", "label": "person", "name": "Person",
            "confidence": 0.62, "source": "qa-model", "bbox": (1, 2, 10, 12),
        })

        self.assertEqual(self.database.zone_activity(run_id=run_id), [])
        candidates = self.database.visual_observations(run_id)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["frame_id"], frame_id)
        self.assertEqual(candidates[0]["confidence"], 0.62)
        self.assertIsNone(candidates[0].get("zone"))

        from drone_security import api

        with patch.object(api, "database", self.database):
            payload = api.site_map(run_id)
        self.assertEqual(payload["location_status"], "unavailable")
        self.assertEqual(payload["activity"], [])
        self.assertEqual(payload["visual_observations"][0]["frame_id"], frame_id)

    def test_site_map_api_matches_scenario_activity_to_configured_zone(self) -> None:
        run_id = self.database.create_run("text", "QA scenario")
        self.pipeline.begin_run(run_id)
        for index, timestamp in enumerate(("2026-12-02T00:00:00+05:30", "2026-12-02T00:01:00+05:30")):
            self.pipeline.process_record(
                self.record(timestamp, "Person at main gate", self.person()), index, run_id,
            )

        from drone_security import api

        with patch.object(api, "database", self.database):
            payload = api.site_map(run_id)
        self.assertEqual(payload["location_status"], "schematic_zone_context")
        self.assertTrue(payload["activity"])
        self.assertTrue(all(row["map_zone_id"] == "main gate" for row in payload["activity"]))
        self.assertEqual(payload["unmapped_activity_count"], 0)

    def test_image_run_summary_uses_selected_run_records_and_states_context_limit(self) -> None:
        image_run = self.database.create_run(
            "image_inference", "sequence-alpha", expected_frames=1,
            metadata={"source_frame_count": 4, "detector_model": "qa-detector"},
        )
        image_record = self.record(
            "2026-12-02T12:00:00+05:30", "Detector observed Person in source frame 0000001.",
            [{"id": "person-a", "label": "person", "name": "Person"}],
        )
        image_record.update({
            "source_mode": "image_inference", "description_source": "detector_summary",
            "source_ref": "sequence-alpha/0000001.jpg", "source_frame": 1,
            "image_width": 24, "image_height": 24, "ground_truth_available": True,
        })
        self.pipeline.process_record(image_record, 0, image_run)
        self.database.update_run(image_run, status="complete", processed_frames=1)

        other_run = self.database.create_run("text", "other-scenario", expected_frames=1)
        self.pipeline.process_record(
            self.record("2026-12-02T12:01:00+05:30", "Blue truck at garage", self.truck()),
            0, other_run,
        )

        summary = build_run_summary(self.database, image_run)
        self.assertTrue(summary["available"])
        self.assertIn("1 of 1 planned samples", summary["sentence"])
        self.assertIn("4 source JPGs", summary["sentence"])
        self.assertIn("person (1)", summary["sentence"])
        self.assertNotIn("truck", summary["sentence"])
        self.assertIn("no mapped property zone", summary["sentence"])
        self.assertIn("cannot support a property-specific action", summary["recommendation"])

    def test_text_run_summary_labels_authored_records_as_simulated(self) -> None:
        run_id = self.database.create_run("text", "night-watch-fixture", expected_frames=1)
        self.pipeline.process_record(
            self.record("2026-12-02T12:00:00+05:30", "Blue truck at garage", self.truck()),
            0, run_id,
        )
        summary = build_run_summary(self.database, run_id)
        self.assertIn("Authored scenario night-watch-fixture", summary["sentence"])
        self.assertIn("truck (1)", summary["sentence"])
        self.assertIn("simulated scenario records, not image detections", summary["sentence"])

    def test_run_summary_without_selected_run_has_no_data_claim(self) -> None:
        summary = build_run_summary(self.database, None)
        self.assertFalse(summary["available"])
        self.assertIn("Select one saved run", summary["sentence"])

    def test_authored_scenario_does_not_claim_unsourced_gps_coordinates(self) -> None:
        from drone_security.pipeline import DEFAULT_SCENARIO

        scenario = json.loads(DEFAULT_SCENARIO.read_text(encoding="utf-8"))
        self.assertTrue(scenario["records"])
        for record in scenario["records"]:
            telemetry = record.get("telemetry", {})
            self.assertNotIn("lat", telemetry)
            self.assertNotIn("lon", telemetry)

    def test_bad_record_is_rejected_and_scenario_stream_continues(self) -> None:
        root = Path(self.temp.name)
        scenario_path = root / "scenario.json"
        scenario_path.write_text(json.dumps({"name": "QA", "records": [
            {"time": "not-a-time", "frame": "Malformed frame"},
            self.record("2026-12-02T12:00:00+05:30", "Blue Ford F150 at garage", self.truck()),
        ]}), encoding="utf-8")
        runner = ScenarioRunner(self.pipeline, scenario_path)
        state = runner.start(interval_seconds=0.01)
        deadline = time.monotonic() + 3
        while state["running"] and time.monotonic() < deadline:
            time.sleep(0.01)
            state = runner.status()

        self.assertFalse(state["running"])
        self.assertEqual(state["rejected_records"], 1)
        self.assertEqual(len(self.database.list_frames()), 1)
        self.assertEqual(len(self.database.list_objects(self.database.list_frames()[0]["frame_id"])), 1)


if __name__ == "__main__":
    unittest.main()
