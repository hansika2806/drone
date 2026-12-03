from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from .models import Entity
from .parser import normalize_zone


@dataclass
class EntityState:
    entity_id: str
    label: str
    name: str
    zone: str | None
    first_seen: datetime
    last_seen: datetime
    entries: int = 1
    active: bool = True
    alerted_rules: set[str] = field(default_factory=set)
    last_stayed_event: datetime | None = None


@dataclass(frozen=True)
class RuleEvent:
    kind: str
    entity_id: str | None
    zone: str | None
    sentence: str


@dataclass(frozen=True)
class RuleAlert:
    rule: str
    severity: str
    entity_id: str | None
    sentence: str
    zone: str | None = None


class ContextRules:
    """Stateful entity tracking and deterministic property-security rules."""

    def __init__(
        self,
        loiter_seconds: int = 60,
        reentry_absence_seconds: int = 300,
        tracking_gap_seconds: int = 180,
        stayed_event_seconds: int = 60,
        restricted_zones: set[str] | None = None,
        vehicle_entry_limit: int = 3,
        low_battery_percent: float = 20,
    ):
        self.loiter_seconds = loiter_seconds
        self.reentry_absence = timedelta(seconds=reentry_absence_seconds)
        self.tracking_gap = timedelta(seconds=tracking_gap_seconds)
        self.stayed_event_interval = timedelta(seconds=stayed_event_seconds)
        self.restricted_zones = {normalize_zone(z) for z in (restricted_zones or {"perimeter"})}
        self.vehicle_entry_limit = vehicle_entry_limit
        self.low_battery_percent = low_battery_percent
        self.entities: dict[str, EntityState] = {}
        self.entries_by_day: dict[tuple[str, str], int] = {}
        self.vehicle_entries_by_day: dict[str, int] = {}
        self.vehicle_limit_alerted_days: set[str] = set()
        self._battery_alerted: set[str] = set()

    def reset(self) -> None:
        """Start a clean context window for a new replay or scenario run."""
        self.entities.clear()
        self.entries_by_day.clear()
        self.vehicle_entries_by_day.clear()
        self.vehicle_limit_alerted_days.clear()
        self._battery_alerted.clear()

    @staticmethod
    def _night(ts: datetime) -> bool:
        local_time = ts.timetz().replace(tzinfo=None)
        return local_time >= time(22, 0) or local_time < time(6, 0)

    @staticmethod
    def _clock(ts: datetime) -> str:
        return ts.strftime("%H:%M")

    def observe(
        self,
        ts: datetime,
        frame_id: int,
        entities: list[Entity],
        description: str,
        battery: float | None,
        telemetry_zone: str | None = None,
        clear_zones: list[str] | None = None,
    ) -> tuple[list[RuleEvent], list[RuleAlert]]:
        events: list[RuleEvent] = []
        alerts: list[RuleAlert] = []
        seen_now: set[str] = set()
        day = ts.date().isoformat()
        explicitly_clear = {normalize_zone(zone) for zone in (clear_zones or [])}

        for entity in entities:
            if entity.entity_id in seen_now:
                continue
            seen_now.add(entity.entity_id)
            zone = normalize_zone(entity.zone)
            # A first detector hit without a mapped property zone is a detection,
            # not proof of a property entry or a place-specific security event.
            if zone is None:
                continue
            state = self.entities.get(entity.entity_id)
            new_entry = state is None or not state.active
            reentered = state is not None and not state.active

            if state is not None and state.active:
                gap = ts - state.last_seen
                if gap > self.reentry_absence:
                    gap_minutes = max(1, int(gap.total_seconds() // 60))
                    events.append(
                        RuleEvent(
                            "observation_gap",
                            entity.entity_id,
                            state.zone,
                            f"{state.name} was observed again after a {gap_minutes}-minute gap. "
                            "No explicit clear-zone record confirmed when it left.",
                        )
                    )
                    # A long sampling gap breaks dwell continuity. Without a
                    # clear-zone observation it does not prove the entity left.
                    state.first_seen = ts
                    state.alerted_rules.clear()
                    state.last_stayed_event = None
                elif zone != state.zone:
                    events.append(
                        RuleEvent(
                            "moved",
                            entity.entity_id,
                            zone,
                            f"{state.name} moved to {zone or 'an unknown zone'}, {self._clock(ts)}.",
                        )
                    )
                    state.first_seen = ts
                    state.alerted_rules.clear()
                    state.last_stayed_event = None
                elif gap > self.tracking_gap:
                    # A long frame gap cannot prove continuous presence for loitering.
                    state.first_seen = ts
                    state.alerted_rules.clear()
                    state.last_stayed_event = None

            if new_entry:
                key = (entity.entity_id, day)
                self.entries_by_day[key] = self.entries_by_day.get(key, 0) + 1
                entry_count = self.entries_by_day[key]
                kind = "reentered" if reentered else "appeared"
                sentence = (
                    f"{entity.name} returned to {zone or 'an unknown zone'}, {self._clock(ts)}."
                    if reentered
                    else f"{entity.name} appeared at {zone or 'an unknown zone'}, {self._clock(ts)}."
                )
                events.append(RuleEvent(kind, entity.entity_id, zone, sentence))
                state = EntityState(
                    entity_id=entity.entity_id,
                    label=entity.label,
                    name=entity.name,
                    zone=zone,
                    first_seen=ts,
                    last_seen=ts,
                    entries=entry_count,
                )
                self.entities[entity.entity_id] = state
            else:
                assert state is not None
                state.active = True
                state.last_seen = ts
                state.zone = zone
                state.name = entity.name

            assert state is not None
            dwell = max(0.0, (ts - state.first_seen).total_seconds())
            if (
                dwell >= self.stayed_event_interval.total_seconds()
                and (
                    state.last_stayed_event is None
                    or ts - state.last_stayed_event >= self.stayed_event_interval
                )
            ):
                minutes = max(1, int(dwell // 60))
                events.append(
                    RuleEvent(
                        "stayed",
                        entity.entity_id,
                        zone,
                        f"{entity.name} stayed at {zone or 'an unknown zone'} for about {minutes} minute(s), {self._clock(ts)}.",
                    )
                )
                state.last_stayed_event = ts
            if (
                entity.label == "person"
                and zone == "main gate"
                and self._night(ts)
                and dwell >= self.loiter_seconds
                and "night_gate_loitering" not in state.alerted_rules
            ):
                state.alerted_rules.add("night_gate_loitering")
                alerts.append(
                    RuleAlert(
                        "night_gate_loitering",
                        "high",
                        entity.entity_id,
                        f"Person loitering at main gate, {self._clock(ts)}.",
                        zone=zone,
                    )
                )

            if (
                entity.label in {"person", "truck", "car", "van", "vehicle"}
                and zone in self.restricted_zones
                and self._night(ts)
                and "restricted_zone_at_night" not in state.alerted_rules
            ):
                state.alerted_rules.add("restricted_zone_at_night")
                alerts.append(
                    RuleAlert(
                        "restricted_zone_at_night",
                        "high",
                        entity.entity_id,
                        f"{entity.name} entered the restricted {zone} zone at night, {self._clock(ts)}.",
                        zone=zone,
                    )
                )

            if entity.label in {"truck", "car", "van", "vehicle"} and zone is not None:
                entry_count = self.entries_by_day.get((entity.entity_id, day), 1)
                daily_vehicle_entries = self.vehicle_entries_by_day.get(day, 0)
                if new_entry:
                    daily_vehicle_entries += 1
                    self.vehicle_entries_by_day[day] = daily_vehicle_entries
                if daily_vehicle_entries > self.vehicle_entry_limit and day not in self.vehicle_limit_alerted_days:
                    self.vehicle_limit_alerted_days.add(day)
                    alerts.append(
                        RuleAlert(
                            "vehicle_entry_limit",
                            "info",
                            entity.entity_id,
                            f"Daily vehicle entries exceeded {self.vehicle_entry_limit} at {zone or 'an unknown zone'}, {self._clock(ts)}.",
                            zone=zone,
                        )
                    )

            if entity.label in {"smoke", "fire"}:
                safety_rule = f"smoke_fire:{day}:{zone or 'unknown'}"
                if safety_rule not in state.alerted_rules:
                    state.alerted_rules.add(safety_rule)
                    alerts.append(
                        RuleAlert(
                            "smoke_or_fire",
                            "critical",
                            entity.entity_id,
                            f"Possible {entity.label} detected near {zone or 'an unknown zone'}, {self._clock(ts)}.",
                        zone=zone,
                        )
                    )

        for entity_id, state in self.entities.items():
            if entity_id in seen_now or not state.active:
                continue
            if state.zone not in explicitly_clear:
                continue
            if ts - state.last_seen >= self.reentry_absence:
                state.active = False
                events.append(
                    RuleEvent(
                        "absence_confirmed",
                        entity_id,
                        state.zone,
                        f"The {state.zone or 'unknown'} zone was explicitly reported clear at {self._clock(ts)}; "
                        f"{state.name} was last observed at {self._clock(state.last_seen)}. "
                        "The exact exit time is unknown.",
                    )
                )

        if battery is not None and battery <= self.low_battery_percent:
            mission_key = f"battery:{day}"
            if mission_key not in self._battery_alerted:
                self._battery_alerted.add(mission_key)
                alerts.append(
                    RuleAlert(
                        "low_battery",
                        "high",
                        None,
                        f"Drone battery is low at {battery:.0f}%, {self._clock(ts)}.",
                    zone=normalize_zone(telemetry_zone),
                    )
                )
        elif battery is not None and battery >= self.low_battery_percent + 5:
            self._battery_alerted.clear()

        return events, alerts
