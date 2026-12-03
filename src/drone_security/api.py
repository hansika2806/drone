from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import EvidenceQueryAgent
from .audit import EventStore
from .pipeline import DEFAULT_SCENARIO, DroneSecurityPipeline, ScenarioRunner, load_scenario
from .parser import normalize_zone
from .run_summary import build_run_summary
from .storage import FrameDatabase
from .telemetry_profiles import available_profiles as available_telemetry_profiles
from .video_replay import VideoReplayRunner
from .visdrone import VisDroneArchive


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
SITE_MAP_CONFIG = DATA / "config" / "site_map.json"
DATABASE_PATH = Path(os.environ.get("DRONE_SECURITY_DB_PATH", DATA / "drone_security.sqlite3")).resolve()
AUDIT_PATH = Path(os.environ.get("DRONE_SECURITY_AUDIT_PATH", DATA / "sessions" / "demo.jsonl")).resolve()
database = FrameDatabase(DATABASE_PATH)
audit = EventStore(AUDIT_PATH)
pipeline = DroneSecurityPipeline(database, audit)
runner = ScenarioRunner(pipeline, DEFAULT_SCENARIO)
visdrone_dir = ROOT / "VisDrone2019-VID-val"
visdrone_zip = ROOT / "VisDrone2019-VID-val.zip"
video_archive = VisDroneArchive(visdrone_dir if visdrone_dir.is_dir() else visdrone_zip)
video_runner = VideoReplayRunner(video_archive, pipeline, audit)
agent = EvidenceQueryAgent(database)

app = FastAPI(
    title="Drone Security Analyst",
    version="0.1.0",
    description="Text scenarios and sequential image replay with indexed evidence.",
)

UI_API_BUILD = "timeline-telemetry-13"


class StartSimulationRequest(BaseModel):
    interval_seconds: float = Field(default=0.7, ge=0.1, le=5.0)


class AgentQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    run_id: str | None = Field(default=None, max_length=80)
    conversation_id: str | None = Field(default=None, max_length=80)


class StartVideoRequest(BaseModel):
    sequence: str = Field(min_length=1, max_length=120)
    interval_seconds: float = Field(default=1.0, ge=1.0, le=5.0)
    frame_step: int = Field(default=30, ge=1, le=300)
    confidence_threshold: float = Field(default=0.35, ge=0.1, le=0.9)
    caption_enabled: bool = False
    telemetry_profile_id: str | None = Field(default=None, max_length=80)


@app.get("/api/status")
def status(run_id: str | None = Query(default=None, max_length=80)) -> dict[str, Any]:
    counts = database.counts(run_id)
    try:
        database_target = DATABASE_PATH.relative_to(ROOT).as_posix()
        project_database = DATABASE_PATH == (DATA / "drone_security.sqlite3").resolve()
    except ValueError:
        database_target = DATABASE_PATH.as_posix()
        project_database = False
    try:
        database_bytes = DATABASE_PATH.stat().st_size
    except OSError:
        database_bytes = None
    return {
        "build_id": UI_API_BUILD,
        "service": "online",
        "fts5": database.fts5,
        "database": {
            "target": database_target,
            "project_default": project_database,
            "exists": DATABASE_PATH.is_file(),
            "size_bytes": database_bytes,
        },
        "counts": counts,
        "simulation": runner.status(),
        "video": video_runner.status(),
        "latest_frame": database.latest_frame(run_id),
        "selected_run_id": run_id,
    }


@app.get("/api/runs")
def runs(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
    return database.list_runs(limit)


@app.get("/api/run-summary")
def run_summary(run_id: str | None = Query(default=None, max_length=80)) -> dict[str, Any]:
    try:
        return build_run_summary(database, run_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/scenario")
def scenario() -> dict[str, Any]:
    payload = load_scenario()
    return {
        "name": payload.get("name"),
        "timezone": payload.get("timezone", "local"),
        "zones": payload.get("zones", []),
        "record_count": len(payload.get("records", [])),
        "source": DEFAULT_SCENARIO.relative_to(ROOT).as_posix(),
    }


@app.get("/api/site-map")
def site_map(run_id: str | None = Query(default=None, max_length=80)) -> dict[str, Any]:
    """Return the local schematic and run evidence; never geolocate image-only detections."""
    try:
        layout = json.loads(SITE_MAP_CONFIG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=503, detail=f"Schematic configuration is unavailable: {exc}") from exc

    runs = database.list_runs(200)
    selected = next((item for item in runs if item["run_id"] == run_id), None) if run_id else None
    if run_id and selected is None:
        raise HTTPException(status_code=404, detail="Selected analysis run was not found")

    observations: list[dict[str, Any]] = []
    mapped_activity: list[dict[str, Any]] = []
    unmapped = 0
    if selected and selected.get("mode") == "image_inference":
        observations = database.visual_observations(selected["run_id"], limit=100)
        location_status = "unavailable"
        location_message = (
            "This image run has detector observations but no GPS or property-zone metadata. "
            "No map markers are plotted; open a source frame to inspect each candidate."
        )
    else:
        raw_activity = database.zone_activity(limit=300, run_id=run_id)
        for row in raw_activity:
            if row.get("source_mode") != "text":
                continue
            key = normalize_zone(str(row.get("zone") or ""))
            zone = next((item for item in layout.get("zones", [])
                         if normalize_zone(str(item.get("id") or item.get("name") or "")) == key), None)
            if zone is None:
                unmapped += 1
                continue
            mapped_activity.append({**row, "map_zone_id": zone.get("id")})
        location_status = "schematic_zone_context" if selected else "cumulative_text_zone_context"
        location_message = (
            "Markers summarize records assigned to a named zone in the selected authored scenario. "
            "Their diagram positions are illustrative and do not represent GPS coordinates."
            if selected else
            "Showing zone-qualified records from saved text runs. Select one run to inspect its evidence in isolation."
        )

    return {
        "layout": layout,
        "run": ({key: selected.get(key) for key in ("run_id", "mode", "source_name", "status")} if selected else None),
        "location_status": location_status,
        "location_message": location_message,
        "activity": mapped_activity,
        "unmapped_activity_count": unmapped,
        "visual_observations": observations,
    }


@app.get("/api/frames")
def frames(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=10000000),
    q: str | None = Query(default=None, max_length=160),
    zone: str | None = Query(default=None, max_length=80),
    run_id: str | None = Query(default=None, max_length=80),
    source_mode: str | None = Query(default=None, pattern="^(text|image_inference)$"),
) -> list[dict[str, Any]]:
    if zone:
        result = database.query_frames(limit, offset=offset, zone=zone, run_id=run_id, source_mode=source_mode)
    elif q:
        result = database.search_frames(q, limit, offset=offset, run_id=run_id, source_mode=source_mode)
    else:
        result = database.list_frames(limit, offset=offset, run_id=run_id, source_mode=source_mode)
    for frame in result:
        frame["objects"] = database.list_objects(frame["frame_id"])
        frame["ground_truth"] = database.list_ground_truth(frame["frame_id"])
        frame["ignore_regions"] = database.list_ignored_regions(frame["frame_id"])
        frame["flags"] = database.list_flags(frame["frame_id"])
    return result


@app.get("/api/frames/{frame_id}")
def frame_detail(frame_id: int) -> dict[str, Any]:
    result = database.get_frame(frame_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Frame was not found")
    return result


@app.get("/api/video/sequences")
def video_sequences() -> list[dict[str, Any]]:
    try:
        return video_archive.sequences()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/telemetry/profiles")
def telemetry_profiles() -> list[dict[str, Any]]:
    try:
        return available_telemetry_profiles()
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=503, detail=f"Simulated telemetry profile is unavailable: {exc}") from exc


@app.get("/api/video/image/{sequence}/{filename}")
def video_image(sequence: str, filename: str) -> Response:
    if not filename.endswith(".jpg") or not filename[:-4].isdigit():
        raise HTTPException(status_code=404, detail="Unknown frame")
    try:
        image = video_archive.read_image(sequence, int(filename[:-4]))
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(content=image, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@app.get("/api/events")
def events(
    limit: int = Query(default=50, ge=1, le=200),
    run_id: str | None = Query(default=None, max_length=80),
) -> list[dict[str, Any]]:
    return database.list_events(limit, run_id)


@app.get("/api/alerts")
def alerts(
    limit: int = Query(default=50, ge=1, le=200),
    run_id: str | None = Query(default=None, max_length=80),
) -> list[dict[str, Any]]:
    return database.list_alerts(limit, run_id)


@app.get("/api/summaries")
def summaries(
    limit: int = Query(default=10, ge=1, le=50),
    run_id: str | None = Query(default=None, max_length=80),
) -> list[dict[str, Any]]:
    return database.list_summaries(limit, run_id)


@app.get("/api/evaluation/detections")
def detection_evaluation(run_id: str | None = Query(default=None, max_length=80)) -> dict[str, Any]:
    metrics = database.detection_metrics(iou_threshold=0.5, run_id=run_id)
    metrics["class_agnostic_metrics"] = database.detection_metrics(
        iou_threshold=0.5, run_id=run_id, class_agnostic=True,
    )
    return metrics


@app.get("/api/object-counts")
def object_counts(run_id: str | None = Query(default=None, max_length=80)) -> list[dict[str, Any]]:
    return database.object_counts(run_id)


@app.get("/api/search")
def search(
    q: str = Query(min_length=1, max_length=160),
    start: str | None = None,
    end: str | None = None,
    run_id: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    if start or end:
        return {"frames": database.query_frames(100, query=q, start=start, end=end, run_id=run_id), "query": q}
    return {"frames": database.search_frames(q, 100, run_id=run_id), "query": q}


@app.post("/api/agent/query")
def ask_agent(request: AgentQuestion) -> dict[str, Any]:
    audit.append(
        "tool/call",
        {"name": "evidence_query", "question": request.question,
         "run_id": request.run_id, "conversation_id": request.conversation_id},
    )
    result = agent.answer(
        request.question, run_id=request.run_id, conversation_id=request.conversation_id
    )
    audit.append(
        "tool/result",
        {"name": result.get("tool", "evidence_query"), "run_id": request.run_id,
         "result_count": len(result["evidence"])},
    )
    return result


@app.get("/api/agent/status")
def agent_status() -> dict[str, Any]:
    """Expose the actual bounded query engine instead of implying an LLM is active."""
    return {
        "engine": "langchain_structured_tools" if agent.tools.langchain_available else "direct_fallback",
        "langchain_available": agent.tools.langchain_available,
        "planner": "deterministic_intent_router",
        "tools": sorted(agent.tools.handlers),
    }


@app.post("/api/simulation/start", status_code=202)
def start_simulation(request: StartSimulationRequest) -> dict[str, Any]:
    if video_runner.status().get("running"):
        raise HTTPException(status_code=409, detail="Stop the image replay before starting the text scenario.")
    state = runner.start(request.interval_seconds)
    if state.get("error") and not state.get("running"):
        raise HTTPException(status_code=409, detail=state["error"])
    return state


@app.post("/api/simulation/stop")
def stop_simulation() -> dict[str, Any]:
    return runner.stop()


@app.post("/api/video/start", status_code=202)
def start_video(request: StartVideoRequest) -> dict[str, Any]:
    if runner.status().get("running"):
        raise HTTPException(status_code=409, detail="Stop the text scenario before starting image replay.")
    try:
        state = video_runner.start(
            request.sequence, request.interval_seconds, request.frame_step,
            request.confidence_threshold, request.caption_enabled,
            request.telemetry_profile_id,
        )
        if state.get("error"):
            raise HTTPException(status_code=409, detail=state["error"])
        return state
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        detail: Any = str(exc)
        match = re.search(r"Replay run ([A-Za-z0-9_-]+) was created", str(exc))
        if match:
            detail = {"message": str(exc), "run_id": match.group(1)}
        raise HTTPException(status_code=503, detail=detail) from exc


@app.post("/api/video/stop")
def stop_video() -> dict[str, Any]:
    return video_runner.stop()


@app.get("/api/audit")
def audit_events(
    limit: int = Query(default=80, ge=1, le=300),
    run_id: str | None = Query(default=None, max_length=80),
) -> list[dict[str, Any]]:
    rows = audit.read_all()
    if run_id:
        rows = [row for row in rows if (row.get("data") or {}).get("run_id") == run_id]
    return rows[-limit:]


static_dir = Path(__file__).resolve().parent / "static"
app.mount("/assets", StaticFiles(directory=static_dir), name="assets")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(static_dir / "index.html")
