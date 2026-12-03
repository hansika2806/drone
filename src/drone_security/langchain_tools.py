"""Bounded LangChain tools for evidence-only database queries.

The tool layer has no language model. A deterministic intent router chooses
from these tools so answers remain tied to stored rows.
"""

from __future__ import annotations

import json
from typing import Any

from .storage import FrameDatabase

try:
    from langchain_core.tools import StructuredTool
except ImportError:  # Keep the local API readable before optional deps are installed.
    StructuredTool = None  # type: ignore[assignment,misc]


class EvidenceToolRegistry:
    def __init__(self, database: FrameDatabase):
        self.database = database
        self.handlers: dict[str, Any] = {}
        self.tools: dict[str, Any] = {}

        def frame_search(query: str, run_id: str = "", source_mode: str = "") -> str:
            rows = database.search_frames(
                query, 100, run_id=run_id or None, source_mode=source_mode or None
            )
            return json.dumps({"evidence": rows}, default=str)

        def frame_filter(
            run_id: str = "", zone: str = "", date: str = "",
            time_start: str = "", time_end: str = "",
        ) -> str:
            rows = database.query_frames(
                200,
                run_id=run_id or None,
                zone=zone or None,
                date=date or None,
                time_start=time_start or None,
                time_end=time_end or None,
            )
            return json.dumps({"evidence": rows}, default=str)

        def object_search(
            label: str, run_id: str = "", zone: str = "", date: str = "",
            time_start: str = "", time_end: str = "",
        ) -> str:
            rows = database.query_objects(
                label,
                200,
                run_id=run_id or None,
                zone=zone or None,
                date=date or None,
                time_start=time_start or None,
                time_end=time_end or None,
            )
            return json.dumps({"evidence": rows}, default=str)

        def event_search(
            label: str = "", run_id: str = "", zone: str = "", date: str = "",
            time_start: str = "", time_end: str = "",
        ) -> str:
            rows = database.query_events(
                200,
                label=label or None,
                run_id=run_id or None,
                zone=zone or None,
                date=date or None,
                time_start=time_start or None,
                time_end=time_end or None,
            )
            return json.dumps({"evidence": rows}, default=str)

        def alert_search(
            run_id: str = "", zone: str = "", date: str = "", rule: str = "",
            time_start: str = "", time_end: str = "",
        ) -> str:
            rows = database.query_alerts(
                200,
                rules=(rule,) if rule else (),
                run_id=run_id or None,
                zone=zone or None,
                date=date or None,
                time_start=time_start or None,
                time_end=time_end or None,
            )
            return json.dumps({"evidence": rows}, default=str)

        def entry_count(
            label: str = "", run_id: str = "", zone: str = "", date: str = "",
            time_start: str = "", time_end: str = "",
        ) -> str:
            count = database.count_entries(
                label=label or None,
                run_id=run_id or None,
                zone=zone or None,
                date=date or None,
                time_start=time_start or None,
                time_end=time_end or None,
            )
            rows = [
                row for row in database.query_events(
                    200,
                    label=label or None,
                    run_id=run_id or None,
                    zone=zone or None,
                    date=date or None,
                    time_start=time_start or None,
                    time_end=time_end or None,
                )
                if row.get("type") in {"appeared", "reentered"} and row.get("zone")
            ][:8]
            return json.dumps({"count": count, "evidence": rows}, default=str)

        def summary_list(run_id: str = "") -> str:
            return json.dumps(
                {"evidence": database.list_summaries(50, run_id or None)}, default=str
            )

        def object_counts(run_id: str = "") -> str:
            return json.dumps(
                {"counts": database.object_counts(run_id or None)}, default=str
            )

        def candidate_frame_search(run_id: str = "") -> str:
            rows = database.candidate_frame_evidence(run_id or None, limit=8)
            return json.dumps({"evidence": rows}, default=str)

        def object_count(
            label: str = "", run_id: str = "", zone: str = "", date: str = "",
            time_start: str = "", time_end: str = "",
        ) -> str:
            totals = database.count_objects(
                label or None,
                run_id=run_id or None,
                zone=zone or None,
                date=date or None,
                time_start=time_start or None,
                time_end=time_end or None,
            )
            evidence = database.query_objects(
                label or "",
                8,
                run_id=run_id or None,
                zone=zone or None,
                date=date or None,
                time_start=time_start or None,
                time_end=time_end or None,
            )
            return json.dumps({**totals, "evidence": evidence}, default=str)

        definitions = {
            "frame_search": (frame_search, "Search indexed frame descriptions and objects."),
            "frame_filter": (frame_filter, "Filter indexed frames by run, zone, date, or time."),
            "object_search": (object_search, "Find stored object detections by label and context."),
            "event_search": (event_search, "Search recorded, zone-qualified context events."),
            "alert_search": (alert_search, "Search alerts produced by configured rules."),
            "entry_count": (entry_count, "Count entries only when a property zone is known."),
            "summary_list": (summary_list, "List stored summaries for a selected run."),
            "object_counts": (object_counts, "Count labels in stored model or scenario object rows."),
            "object_count": (object_count, "Count stored object rows and frames for a label and context."),
            "candidate_frame_search": (candidate_frame_search, "Rank stored frame evidence for cautious manual review."),
        }
        self.handlers = {name: definition[0] for name, definition in definitions.items()}
        if StructuredTool is not None:
            self.tools = {
                name: StructuredTool.from_function(
                    func=function,
                    name=name,
                    description=description,
                )
                for name, (function, description) in definitions.items()
            }

    @property
    def langchain_available(self) -> bool:
        return StructuredTool is not None

    def invoke(self, name: str, **arguments: Any) -> dict[str, Any]:
        if name not in self.handlers:
            raise ValueError(f"Unknown evidence tool: {name}")
        result = self.tools[name].invoke(arguments) if self.langchain_available else self.handlers[name](**arguments)
        if isinstance(result, str):
            return json.loads(result)
        if isinstance(result, dict):
            return result
        raise TypeError(f"Evidence tool {name} returned an unsupported result")
