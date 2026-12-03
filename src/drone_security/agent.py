from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .parser import ZONE_ALIASES, normalize_zone
from .storage import FrameDatabase
from .langchain_tools import EvidenceToolRegistry


PROPERTY_UTC_OFFSET = timezone(timedelta(hours=5, minutes=30))
DATE_PATTERN = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
TIME_PATTERN = re.compile(r"\b([01]\d|2[0-3]):([0-5]\d)\b")
LABEL_TERMS = {
    "person": ("person", "people", "pedestrian", "man", "woman"),
    "truck": ("truck", "pickup", "pickup truck", "f150", "f-150", "lorry"),
    "car": ("car", "sedan"),
    "van": ("van",),
    "vehicle": ("vehicle", "vehicles"),
    "smoke": ("smoke",),
    "fire": ("fire", "flames"),
}


class EvidenceQueryAgent:
    """A bounded query router whose answers are built from persisted evidence."""

    def __init__(self, database: FrameDatabase):
        self.database = database
        self.tools = EvidenceToolRegistry(database)

    @staticmethod
    def _filters(question: str) -> dict[str, str | None]:
        normalized = question.lower()
        date_match = DATE_PATTERN.search(normalized)
        date = date_match.group(1) if date_match else None
        if date is None and re.search(r"\btoday\b", normalized):
            date = datetime.now(PROPERTY_UTC_OFFSET).date().isoformat()
        times = [f"{hour}:{minute}" for hour, minute in TIME_PATTERN.findall(normalized)]
        if "night" in normalized and not times:
            times = ["22:00", "06:00"]
        zone = None
        for alias in sorted(ZONE_ALIASES, key=len, reverse=True):
            if re.search(rf"(?<![\w]){re.escape(alias)}(?![\w])", normalized):
                zone = normalize_zone(alias)
                break
        return {
            "date": date,
            "time_start": times[0] if times else None,
            "time_end": times[1] if len(times) > 1 else None,
            "zone": zone,
        }

    @staticmethod
    def _label(question: str) -> str | None:
        normalized = question.lower()
        for label, terms in LABEL_TERMS.items():
            if any(re.search(rf"(?<![\w]){re.escape(term)}(?![\w])", normalized) for term in terms):
                return label
        return None

    @staticmethod
    def _details(rows: list[dict[str, Any]], limit: int = 4) -> str:
        parts = []
        seen: set[tuple[str, str]] = set()
        for row in rows:
            sentence = row.get("sentence") or row.get("description") or row.get("text") or row.get("rule") or "Evidence record"
            timestamp = row.get("ts") or row.get("timestamp") or row.get("ts_from")
            frame_id = row.get("frame_id")
            reference = f"frame {frame_id}" if frame_id is not None else "stored summary"
            key = (str(frame_id if frame_id is not None else timestamp or ""), str(sentence))
            if key in seen:
                continue
            seen.add(key)
            parts.append(f"{timestamp}: {sentence} [{reference}]" if timestamp else f"{sentence} [{reference}]")
            if len(parts) >= limit:
                break
        return "; ".join(parts)

    def answer(
        self,
        question: str,
        *,
        run_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        text = question.strip()
        normalized = text.lower()
        filters: dict[str, Any] = self._filters(normalized)
        label = self._label(normalized)
        context_applied = False
        pronoun_followup = bool(re.search(r"\b(they|them|those|that|there|again|also)\b", normalized))
        prior = self.database.analyst_context(conversation_id, run_id) if conversation_id else None
        if prior and pronoun_followup:
            label = label or prior.get("last_label")
            filters["zone"] = filters["zone"] or prior.get("last_zone")
            filters["date"] = filters["date"] or prior.get("last_date")
            context_applied = any((label, filters["zone"], filters["date"]))

        evidence: list[dict[str, Any]] = []
        tool_name = "frame_search"
        args: dict[str, Any]
        if "summary" in normalized or "summarize" in normalized:
            tool_name, args = "summary_list", {"run_id": run_id or ""}
            payload = self.tools.invoke(tool_name, **args)
            evidence = self._time_filter(payload.get("evidence", []), filters)
            answer = (
                f"Stored summaries for the selected run: {self._details(evidence, 3)}"
                if evidence else "I do not have a matching stored summary for the selected run."
            )
        elif self._asks_recommendation(normalized):
            alert_rows = self.tools.invoke("alert_search", run_id=run_id or "").get("evidence", [])
            if alert_rows:
                evidence = alert_rows[:8]
                simulated = next(
                    (row for row in evidence if (row.get("telemetry_source") or "").startswith("simulated_profile:")),
                    None,
                )
                if simulated:
                    answer = (
                        f"Review the simulated telemetry rule output linked to frame {simulated.get('frame_id')}. "
                        "It validates the configured rule path only; it is not evidence of a real drone condition "
                        "or a visual incident. Check the stored profile sample and threshold before interpreting it."
                    )
                else:
                    answer = (
                        f"Review the saved rule alert linked to frame {evidence[0].get('frame_id')} and verify its "
                        "source record. This deterministic recommendation is limited to the selected run's stored alert evidence."
                    )
                tool_name = "alert_search"
            else:
                tool_name = "candidate_frame_search"
                evidence = self.tools.invoke(tool_name, run_id=run_id or "").get("evidence", [])
                if evidence:
                    first = evidence[0]
                    answer = (
                        f"Manually review frame {first.get('frame_id')} first: it has {first.get('candidate_count')} "
                        f"stored model candidate box(es) for source frame {first.get('source_frame')}. "
                        "These are unverified, unlocated model outputs; there is no evidence here for a property-specific action."
                    )
                else:
                    answer = "I found no stored alerts or candidate rows in this scope, so I cannot ground a recommendation."
        elif label is None and "night" in normalized and not any(term in normalized for term in ("alert", "loiter", "battery", "smoke", "fire", "restricted")):
            event_args = self._event_args("", filters, run_id)
            alert_args = {
                "run_id": run_id or "", "zone": filters["zone"] or "",
                "date": filters["date"] or "", "rule": "",
                "time_start": filters["time_start"] or "", "time_end": filters["time_end"] or "",
            }
            event_rows = self.tools.invoke("event_search", **event_args).get("evidence", [])
            alert_rows = self.tools.invoke("alert_search", **alert_args).get("evidence", [])
            evidence = sorted(event_rows + alert_rows, key=lambda row: row.get("ts", ""), reverse=True)
            tool_name = "event_search + alert_search"
            answer = (
                f"I found {len(evidence)} stored night event(s) and alert(s): {self._details(evidence)}"
                if evidence else "I do not have any zone-qualified events or saved alerts in that night window for the selected run."
            )
        elif self._asks_alerts(normalized):
            rule = self._rule_filter(normalized)
            tool_name, args = "alert_search", {
                "run_id": run_id or "", "zone": filters["zone"] or "",
                "date": filters["date"] or "", "rule": rule,
                "time_start": filters["time_start"] or "", "time_end": filters["time_end"] or "",
            }
            evidence = self.tools.invoke(tool_name, **args).get("evidence", [])
            answer = (
                f"I found {len(evidence)} matching saved alert(s): {self._details(evidence)}"
                if evidence else "I do not have a matching saved alert for the selected run."
            )
        elif label and any(term in normalized for term in ("entry", "entries", "entered", "reentered", "returned", "arrival", "arrived")):
            tool_name, args = "entry_count", {
                "label": label, "run_id": run_id or "", "zone": filters["zone"] or "",
                "date": filters["date"] or "", "time_start": filters["time_start"] or "",
                "time_end": filters["time_end"] or "",
            }
            payload = self.tools.invoke(tool_name, **args)
            evidence = payload.get("evidence", [])
            count = int(payload.get("count", 0))
            answer = (
                f"I found {count} zone-qualified {label} entry event(s): {self._details(evidence)}"
                if count else "I found no zone-qualified entry events for that query. Image-only detections without property-zone data do not count as entries."
            )
        elif any(term in normalized for term in ("count", "how many", "total number")) and (
            label is not None or any(term in normalized for term in ("object", "detection", "candidate"))
        ):
            tool_name = "object_count"
            args = {
                "label": label or "", "run_id": run_id or "", "zone": filters["zone"] or "",
                "date": filters["date"] or "", "time_start": filters["time_start"] or "",
                "time_end": filters["time_end"] or "",
            }
            payload = self.tools.invoke(tool_name, **args)
            evidence = payload.get("evidence", [])
            object_records = int(payload.get("object_records", 0))
            frame_count = int(payload.get("frames", 0))
            label_text = f" {label}" if label else ""
            answer = (
                f"I found {object_records} stored{label_text} object record(s) across {frame_count} frame(s). "
                f"These are repeated per-frame records, not unique identities. Evidence sample: {self._details(evidence, 3)}"
                if object_records else f"I found no matching stored object records{label_text} in the selected run."
            )
        elif label and any(term in normalized for term in ("event", "events", "happen", "happened", "enter", "entered", "return", "returned")):
            tool_name, args = "event_search", self._event_args(label, filters, run_id)
            evidence = self.tools.invoke(tool_name, **args).get("evidence", [])
            answer = (
                f"I found {len(evidence)} zone-qualified {label} event(s): {self._details(evidence)}"
                if evidence else "I do not have a matching zone-qualified event for the selected run."
            )
        elif label:
            tool_name, args = "object_search", {
                "label": label, "run_id": run_id or "", "zone": filters["zone"] or "",
                "date": filters["date"] or "", "time_start": filters["time_start"] or "",
                "time_end": filters["time_end"] or "",
            }
            evidence = self.tools.invoke(tool_name, **args).get("evidence", [])
            answer = (
                f"I found {len(evidence)} indexed {label} detection record(s): {self._details(evidence)}"
                if evidence else "I do not have a matching detection record for the selected run."
            )
        elif "event" in normalized or "happened" in normalized:
            tool_name, args = "event_search", self._event_args("", filters, run_id)
            evidence = self.tools.invoke(tool_name, **args).get("evidence", [])
            answer = (
                f"I found {len(evidence)} zone-qualified event(s): {self._details(evidence)}"
                if evidence else "I do not have a matching zone-qualified event for the selected run."
            )
        elif filters["date"] or filters["time_start"] or filters["zone"]:
            tool_name, args = "frame_filter", {
                "run_id": run_id or "", "zone": filters["zone"] or "",
                "date": filters["date"] or "", "time_start": filters["time_start"] or "",
                "time_end": filters["time_end"] or "",
            }
            evidence = self.tools.invoke(tool_name, **args).get("evidence", [])
            answer = (
                f"I found {len(evidence)} matching indexed frame(s): {self._details(evidence)}"
                if evidence else "I do not have a frame matching that time or place in the selected run."
            )
        else:
            tool_name, args = "frame_search", {"query": text, "run_id": run_id or "", "source_mode": ""}
            evidence = self.tools.invoke(tool_name, **args).get("evidence", [])
            answer = (
                f"I found {len(evidence)} indexed frame(s) matching that text: {self._details(evidence)}"
                if evidence else "I do not have matching evidence in the selected run."
            )

        if conversation_id:
            self.database.save_analyst_context(
                conversation_id, run_id,
                label=label,
                zone=filters["zone"],
                date=filters["date"],
            )
        return {
            "answer": answer,
            "evidence": evidence[:8],
            "tool": tool_name,
            "engine": "langchain_structured_tools" if self.tools.langchain_available else "direct_fallback",
            "langchain_available": self.tools.langchain_available,
            "run_id": run_id,
            "conversation_id": conversation_id,
            "context_applied": context_applied,
        }

    @staticmethod
    def _time_filter(rows: list[dict[str, Any]], filters: dict[str, Any]) -> list[dict[str, Any]]:
        date, start, end = filters["date"], filters["time_start"], filters["time_end"]
        zone = filters["zone"]
        output = []
        for row in rows:
            timestamp = str(row.get("ts") or row.get("timestamp") or row.get("ts_from") or "")
            clock = timestamp[11:16]
            if date and not timestamp.startswith(date):
                continue
            if start and end and not (start <= clock <= end if start <= end else clock >= start or clock <= end):
                continue
            if start and not end and clock != start:
                continue
            if zone and normalize_zone(str(row.get("zone") or "")) != zone:
                continue
            output.append(row)
        return output

    @staticmethod
    def _asks_alerts(question: str) -> bool:
        return any(term in question for term in ("alert", "loiter", "battery", "restricted"))

    @staticmethod
    def _asks_recommendation(question: str) -> bool:
        return any(term in question for term in (
            "recommend", "recommendation", "what should i", "what should we",
            "what do i review", "what should i review", "next step", "review first",
        ))

    @staticmethod
    def _rule_filter(question: str) -> str:
        if "loiter" in question:
            return "night_gate_loitering"
        if "smoke" in question or "fire" in question:
            return "smoke_or_fire"
        if "battery" in question:
            return "low_battery"
        if "restricted" in question:
            return "restricted_zone_at_night"
        return ""

    @staticmethod
    def _event_args(label: str, filters: dict[str, Any], run_id: str | None) -> dict[str, str]:
        return {
            "label": label, "run_id": run_id or "", "zone": filters["zone"] or "",
            "date": filters["date"] or "", "time_start": filters["time_start"] or "",
            "time_end": filters["time_end"] or "",
        }
