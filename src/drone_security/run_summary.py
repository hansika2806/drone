from __future__ import annotations

from typing import Any

from .storage import FrameDatabase


def _label_phrase(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "no stored object rows"
    labels = [f"{row['label']} ({int(row['count'])})" for row in rows[:4]]
    if len(rows) > 4:
        labels.append(f"{len(rows) - 4} other label groups")
    return ", ".join(labels)


def build_run_summary(database: FrameDatabase, run_id: str | None) -> dict[str, Any]:
    """Build a one-sentence summary and review cue from persisted run records only."""
    if not run_id:
        return {
            "available": False,
            "sentence": "Select one saved run to see its evidence summary.",
            "recommendation": "A run-specific review cue appears after a saved run is selected.",
            "recommendation_evidence": [],
        }

    run = next((item for item in database.list_runs(200) if item["run_id"] == run_id), None)
    if run is None:
        raise LookupError(f"Run {run_id!r} was not found")

    counts = database.counts(run_id)
    labels = database.object_counts(run_id)
    frame_count = int(run.get("frame_count") or 0)
    expected = run.get("expected_frames")
    frame_phrase = f"{frame_count} of {int(expected)} planned samples" if expected is not None else f"{frame_count} indexed frames"
    labels_phrase = _label_phrase(labels)
    source_name = str(run.get("source_name") or "unnamed source")
    metadata = run.get("metadata", {})
    telemetry_profile = metadata.get("telemetry_profile")
    alerts = database.list_alerts(limit=200, run_id=run_id)
    recommendation_evidence: list[dict[str, Any]] = []

    if run.get("mode") == "image_inference":
        source_frames = metadata.get("source_frame_count")
        source_phrase = f"{int(source_frames)} source JPGs" if source_frames is not None else "the available source JPGs"
        detector = str(metadata.get("detector_model") or "configured detector")
        telemetry_phrase = (
            f" It also carries the explicitly simulated profile {telemetry_profile.get('label', telemetry_profile.get('id'))!r}, "
            f"aligned by {telemetry_profile.get('alignment', 'recorded sample order')}; this is not capture-time telemetry."
            if isinstance(telemetry_profile, dict)
            else " No telemetry profile was attached."
        )
        sentence = (
            f"Image replay of {source_name} indexed {frame_phrase} from {source_phrase}; "
            f"{detector} stored {counts['objects']} frame-level candidate rows across {labels_phrase}, "
            f"with {counts['events']} zone-qualified events and {counts['alerts']} rule alerts, "
            "while the dataset provides no mapped property zone or capture-synchronized drone telemetry. "
            "Frame timestamps were generated from replay start and interval because source capture times are unavailable."
            + telemetry_phrase
        )
        simulated_alerts = [row for row in alerts if (row.get("telemetry_source") or "").startswith("simulated_profile:")]
        if simulated_alerts:
            alert = simulated_alerts[0]
            recommendation_evidence = simulated_alerts[:3]
            recommendation = (
                f"Review the simulated telemetry rule output at frame {alert['frame_id']} and its source sample "
                f"before interpreting it. This alert validates the configured rule path only; it is not evidence "
                "of a real drone battery condition or a visual incident."
            )
        elif counts["objects"]:
            recommendation_evidence = database.candidate_frame_evidence(run_id, limit=3)
            if recommendation_evidence:
                top = recommendation_evidence[0]
                source_frame = top.get("source_frame")
                source_ref = f"source frame {int(source_frame):07d}" if source_frame is not None else "the linked source frame"
                confidence = top.get("mean_confidence")
                confidence_phrase = f" (mean model confidence {float(confidence):.0%})" if confidence is not None else ""
                recommendation = (
                    f"Manually review frame {top['frame_id']} ({source_ref}), "
                    f"which stores {top['candidate_count']} model candidate box(es){confidence_phrase}. "
                    "Candidates remain unlocated and are not confirmed events, so this replay cannot support a property-specific action."
                )
            else:
                recommendation = "Model candidate rows exist, but no linked frame evidence could be ranked; inspect the run's Frame index before acting."
        else:
            recommendation = "No model candidate rows are stored; check run status and model warnings before interpreting the empty result."
    elif run.get("mode") == "text":
        sentence = (
            f"Authored scenario {source_name} indexed {frame_phrase} and stored {counts['objects']} entity rows "
            f"across {labels_phrase}, {counts['events']} zone-qualified events, and {counts['alerts']} configured rule alerts; "
            "these are simulated scenario records, not image detections."
        )
        recommendation_evidence = alerts[:3]
        recommendation = (
            f"Review the saved rule alert linked to frame {alerts[0]['frame_id']}; it is a deterministic output from the authored scenario."
            if alerts
            else "No rule alerts were saved, so this scenario run does not support a rule-triggered action."
        )
    else:
        sentence = (
            f"Run {source_name} indexed {frame_phrase} and contains {counts['objects']} stored object rows "
            f"across {labels_phrase}, {counts['events']} zone-qualified events, and {counts['alerts']} alerts."
        )
        recommendation = "Inspect the stored frame evidence and source mode before acting on this run."

    return {
        "available": True,
        "run_id": run_id,
        "mode": run.get("mode"),
        "status": run.get("status"),
        "sentence": sentence,
        "recommendation": recommendation,
        "recommendation_evidence": recommendation_evidence,
        "counts": counts,
        "labels": labels,
        "frame_count": frame_count,
        "expected_frames": expected,
    }
