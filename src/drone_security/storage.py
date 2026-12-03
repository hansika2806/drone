from __future__ import annotations

import sqlite3
import json
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4


class FrameDatabase:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fts5 = True
        self._initialize()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        db = self.connect()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _initialize(self) -> None:
        with self.transaction() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    mode TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    expected_frames INTEGER,
                    processed_frames INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS frames (
                    frame_id INTEGER PRIMARY KEY,
                    ts TEXT NOT NULL,
                    zone TEXT,
                    drone_lat REAL,
                    drone_lon REAL,
                    altitude REAL,
                    battery REAL,
                    telemetry_source TEXT,
                    telemetry_sample_index INTEGER,
                    description TEXT NOT NULL,
                    source_mode TEXT NOT NULL DEFAULT 'text',
                    image_path TEXT,
                    description_source TEXT NOT NULL DEFAULT 'scenario_text',
                    source_ref TEXT,
                    run_id TEXT REFERENCES runs(run_id),
                    sample_index INTEGER,
                    source_frame INTEGER,
                    source_frame_count INTEGER,
                    image_width INTEGER,
                    image_height INTEGER,
                    detector_ms REAL,
                    caption_ms REAL,
                    caption TEXT,
                    caption_source TEXT,
                    caption_status TEXT,
                    ground_truth_available INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS objects (
                    object_id INTEGER PRIMARY KEY,
                    frame_id INTEGER NOT NULL REFERENCES frames(frame_id),
                    entity_id TEXT,
                    label TEXT NOT NULL,
                    name TEXT,
                    color TEXT,
                    zone TEXT,
                    confidence REAL,
                    source TEXT,
                    bbox_x REAL,
                    bbox_y REAL,
                    bbox_w REAL,
                    bbox_h REAL
                );
                CREATE TABLE IF NOT EXISTS ground_truth_objects (
                    ground_truth_id INTEGER PRIMARY KEY,
                    frame_id INTEGER NOT NULL REFERENCES frames(frame_id),
                    entity_id TEXT,
                    label TEXT NOT NULL,
                    name TEXT,
                    confidence REAL,
                    bbox_x REAL,
                    bbox_y REAL,
                    bbox_w REAL,
                    bbox_h REAL,
                    source TEXT NOT NULL DEFAULT 'dataset_annotation'
                );
                CREATE TABLE IF NOT EXISTS ignored_regions (
                    ignored_region_id INTEGER PRIMARY KEY,
                    frame_id INTEGER NOT NULL REFERENCES frames(frame_id),
                    entity_id TEXT,
                    name TEXT,
                    category_id INTEGER,
                    ignore_reason TEXT NOT NULL,
                    bbox_x REAL,
                    bbox_y REAL,
                    bbox_w REAL,
                    bbox_h REAL,
                    source TEXT NOT NULL DEFAULT 'dataset_ignored_annotation'
                );
                CREATE TABLE IF NOT EXISTS frame_flags (
                    flag_id INTEGER PRIMARY KEY,
                    frame_id INTEGER NOT NULL REFERENCES frames(frame_id),
                    kind TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    event_id INTEGER PRIMARY KEY,
                    ts TEXT NOT NULL,
                    type TEXT NOT NULL,
                    entity_id TEXT,
                    zone TEXT,
                    sentence TEXT NOT NULL,
                    frame_id INTEGER REFERENCES frames(frame_id)
                );
                CREATE TABLE IF NOT EXISTS alerts (
                    alert_id INTEGER PRIMARY KEY,
                    ts TEXT NOT NULL,
                    rule TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    sentence TEXT NOT NULL,
                    entity_id TEXT,
                    zone TEXT,
                    frame_id INTEGER REFERENCES frames(frame_id)
                );
                CREATE TABLE IF NOT EXISTS summaries (
                    summary_id INTEGER PRIMARY KEY,
                    ts_from TEXT NOT NULL,
                    ts_to TEXT NOT NULL,
                    text TEXT NOT NULL,
                    run_id TEXT REFERENCES runs(run_id)
                );
                CREATE TABLE IF NOT EXISTS analyst_context (
                    conversation_id TEXT PRIMARY KEY,
                    run_id TEXT,
                    last_label TEXT,
                    last_zone TEXT,
                    last_date TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_frames_ts ON frames(ts);
                CREATE INDEX IF NOT EXISTS idx_frames_zone ON frames(zone);
                CREATE INDEX IF NOT EXISTS idx_objects_label ON objects(label);
                CREATE INDEX IF NOT EXISTS idx_objects_entity ON objects(entity_id);
                CREATE INDEX IF NOT EXISTS idx_ignored_regions_frame ON ignored_regions(frame_id);
                CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
                CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);
                """
            )
            self._add_missing_columns(
                db,
                "frames",
                {
                    "description_source": "TEXT NOT NULL DEFAULT 'scenario_text'",
                    "source_ref": "TEXT",
                    "run_id": "TEXT",
                    "sample_index": "INTEGER",
                    "source_frame": "INTEGER",
                    "source_frame_count": "INTEGER",
                    "image_width": "INTEGER",
                    "image_height": "INTEGER",
                    "detector_ms": "REAL",
                    "caption_ms": "REAL",
                    "caption": "TEXT",
                    "caption_source": "TEXT",
                    "caption_status": "TEXT",
                    "ground_truth_available": "INTEGER NOT NULL DEFAULT 0",
                    "telemetry_source": "TEXT",
                    "telemetry_sample_index": "INTEGER",
                },
            )
            self._add_missing_columns(db, "summaries", {"run_id": "TEXT"})
            self._add_missing_columns(db, "alerts", {"zone": "TEXT"})
            db.execute("CREATE INDEX IF NOT EXISTS idx_frames_run ON frames(run_id, frame_id)")
            self._migrate_legacy_runs(db)
            self._add_missing_columns(
                db,
                "objects",
                {"bbox_x": "REAL", "bbox_y": "REAL", "bbox_w": "REAL", "bbox_h": "REAL"},
            )
            try:
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(description)")
            except sqlite3.OperationalError:
                self.fts5 = False

    @staticmethod
    def _migrate_legacy_runs(db: sqlite3.Connection) -> None:
        """Group old cumulative rows by source while preserving their provenance limits."""
        modes = [
            str(row[0])
            for row in db.execute(
                "SELECT DISTINCT source_mode FROM frames WHERE run_id IS NULL"
            )
        ]
        for mode in modes:
            run_id = f"legacy-{mode}"
            totals = db.execute(
                "SELECT COUNT(*) AS total, MIN(ts) AS first_ts, MAX(ts) AS last_ts "
                "FROM frames WHERE source_mode=? AND run_id IS NULL",
                (mode,),
            ).fetchone()
            total = int(totals[0] or 0)
            if not total:
                continue
            now = datetime.now(timezone.utc).isoformat()
            metadata = {
                "legacy_group": True,
                "run_boundaries_known": False,
                "note": "Existing records were accumulated before run IDs were stored.",
            }
            db.execute(
                """INSERT OR IGNORE INTO runs
                   (run_id, mode, source_name, status, started_at, finished_at,
                    expected_frames, processed_frames, metadata_json)
                   VALUES (?, ?, ?, 'complete', ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    mode,
                    f"Legacy accumulated {mode} records",
                    totals[1] or now,
                    totals[2] or now,
                    total,
                    total,
                    json.dumps(metadata),
                ),
            )
            db.execute(
                "UPDATE frames SET run_id=? WHERE source_mode=? AND run_id IS NULL",
                (run_id, mode),
            )

    def create_run(
        self,
        mode: str,
        source_name: str,
        expected_frames: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        run_id = uuid4().hex
        started_at = datetime.now(timezone.utc).isoformat()
        with self.transaction() as db:
            db.execute(
                """INSERT INTO runs
                   (run_id, mode, source_name, status, started_at, expected_frames, metadata_json)
                   VALUES (?, ?, ?, 'running', ?, ?, ?)""",
                (run_id, mode, source_name, started_at, expected_frames, json.dumps(metadata or {})),
            )
        return run_id

    def update_run(
        self,
        run_id: str,
        *,
        status: str | None = None,
        processed_frames: int | None = None,
        error: str | None = None,
    ) -> None:
        updates: list[str] = []
        args: list[Any] = []
        if status is not None:
            updates.append("status=?")
            args.append(status)
            if status in {"complete", "stopped", "failed"}:
                updates.append("finished_at=?")
                args.append(datetime.now(timezone.utc).isoformat())
        if processed_frames is not None:
            updates.append("processed_frames=?")
            args.append(processed_frames)
        if error is not None:
            updates.append("error=?")
            args.append(error)
        if not updates:
            return
        args.append(run_id)
        with self.transaction() as db:
            db.execute(f"UPDATE runs SET {', '.join(updates)} WHERE run_id=?", tuple(args))

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._rows(
            """SELECT r.*,
                      (SELECT COUNT(*) FROM frames f WHERE f.run_id=r.run_id) AS frame_count,
                      (SELECT COUNT(*) FROM objects o JOIN frames f USING(frame_id)
                       WHERE f.run_id=r.run_id) AS object_count,
                      (SELECT COUNT(*) FROM alerts a JOIN frames f USING(frame_id)
                       WHERE f.run_id=r.run_id) AS alert_count,
                      (SELECT AVG(detector_ms) FROM frames f WHERE f.run_id=r.run_id) AS avg_detector_ms,
                      (SELECT AVG(caption_ms) FROM frames f WHERE f.run_id=r.run_id) AS avg_caption_ms,
                      (SELECT MAX(frame_id) FROM frames f WHERE f.run_id=r.run_id) AS latest_frame_id
               FROM runs r ORDER BY r.started_at DESC LIMIT ?""",
            (limit,),
        )
        for row in rows:
            try:
                row["metadata"] = json.loads(row.pop("metadata_json") or "{}")
            except (TypeError, json.JSONDecodeError):
                row["metadata"] = {}
        return rows

    def object_counts(self, run_id: str | None = None) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        args: list[Any] = []
        self._append_frame_scope(clauses, args, "f", run_id)
        return self._rows(
            "SELECT o.label, COUNT(*) AS count FROM objects o "
            "JOIN frames f ON f.frame_id=o.frame_id WHERE "
            + " AND ".join(clauses)
            + " GROUP BY o.label ORDER BY count DESC, o.label",
            tuple(args),
        )

    def candidate_frame_evidence(
        self, run_id: str | None = None, limit: int = 8
    ) -> list[dict[str, Any]]:
        """Rank frames with stored candidate rows for a cautious review cue."""
        clauses = ["1=1"]
        args: list[Any] = []
        self._append_frame_scope(clauses, args, "f", run_id)
        args.append(max(1, min(int(limit), 50)))
        return self._rows(
            """SELECT f.frame_id, f.run_id, f.ts, f.source_mode, f.source_ref,
                      f.source_frame, f.sample_index, f.description, f.telemetry_source,
                      f.telemetry_sample_index, COUNT(o.object_id) AS candidate_count,
                      AVG(o.confidence) AS mean_confidence,
                      GROUP_CONCAT(DISTINCT o.label) AS candidate_labels
               FROM frames f JOIN objects o ON o.frame_id=f.frame_id
               WHERE """ + " AND ".join(clauses) + " "
            "GROUP BY f.frame_id ORDER BY candidate_count DESC, mean_confidence DESC, f.frame_id ASC LIMIT ?",
            tuple(args),
        )

    def count_objects(
        self,
        label: str | None = None,
        *,
        run_id: str | None = None,
        zone: str | None = None,
        date: str | None = None,
        time_start: str | None = None,
        time_end: str | None = None,
    ) -> dict[str, int]:
        """Count stored object rows and distinct frames; rows are not unique identities."""
        clauses = ["1=1"]
        args: list[Any] = []
        if label == "vehicle":
            clauses.append("lower(o.label) IN ('car','truck','van','vehicle')")
        elif label:
            clauses.append("lower(o.label)=lower(?)")
            args.append(label)
        if zone:
            clauses.append("lower(COALESCE(o.zone, f.zone, ''))=lower(?)")
            args.append(zone)
        if date:
            clauses.append("substr(f.ts, 1, 10)=?")
            args.append(date)
        if time_start and time_end:
            if time_start <= time_end:
                clauses.append("substr(f.ts, 12, 5) BETWEEN ? AND ?")
            else:
                clauses.append("(substr(f.ts, 12, 5) >= ? OR substr(f.ts, 12, 5) <= ?)")
            args.extend((time_start, time_end))
        elif time_start:
            clauses.append("substr(f.ts, 12, 5)=?")
            args.append(time_start)
        self._append_frame_scope(clauses, args, "f", run_id)
        rows = self._rows(
            "SELECT COUNT(*) AS object_records, COUNT(DISTINCT f.frame_id) AS frames "
            "FROM objects o JOIN frames f ON f.frame_id=o.frame_id WHERE " + " AND ".join(clauses),
            tuple(args),
        )
        return {key: int(rows[0][key] or 0) for key in ("object_records", "frames")} if rows else {"object_records": 0, "frames": 0}

    def analyst_context(self, conversation_id: str, run_id: str | None) -> dict[str, Any] | None:
        rows = self._rows(
            "SELECT * FROM analyst_context WHERE conversation_id=? AND run_id IS ?",
            (conversation_id, run_id),
        )
        return rows[0] if rows else None

    def save_analyst_context(
        self,
        conversation_id: str,
        run_id: str | None,
        *,
        label: str | None,
        zone: str | None,
        date: str | None,
    ) -> None:
        with self.transaction() as db:
            db.execute(
                """INSERT INTO analyst_context
                   (conversation_id, run_id, last_label, last_zone, last_date, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(conversation_id) DO UPDATE SET
                     run_id=excluded.run_id, last_label=excluded.last_label,
                     last_zone=excluded.last_zone, last_date=excluded.last_date,
                     updated_at=excluded.updated_at""",
                (conversation_id, run_id, label, zone, date, datetime.now(timezone.utc).isoformat()),
            )

    @staticmethod
    def _add_missing_columns(db: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
        existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        for name, declaration in columns.items():
            if name not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")

    def add_frame(
        self,
        timestamp: str,
        telemetry: dict[str, Any],
        description: str,
        source_mode: str = "text",
        image_path: str | None = None,
        description_source: str = "scenario_text",
        source_ref: str | None = None,
        *,
        run_id: str | None = None,
        sample_index: int | None = None,
        source_frame: int | None = None,
        source_frame_count: int | None = None,
        image_width: int | None = None,
        image_height: int | None = None,
        detector_ms: float | None = None,
        ground_truth_available: bool = False,
        telemetry_source: str | None = None,
        telemetry_sample_index: int | None = None,
    ) -> int:
        with self.transaction() as db:
            cursor = db.execute(
                """INSERT INTO frames(ts, zone, drone_lat, drone_lon, altitude, battery,
                   telemetry_source, telemetry_sample_index, description,
                   source_mode, image_path, description_source, source_ref, run_id, sample_index,
                   source_frame, source_frame_count, image_width, image_height, detector_ms,
                   ground_truth_available)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    timestamp,
                    telemetry.get("zone"),
                    telemetry.get("lat"),
                    telemetry.get("lon"),
                    telemetry.get("alt_m"),
                    telemetry.get("battery"),
                    telemetry_source,
                    telemetry_sample_index,
                    description,
                    source_mode,
                    image_path,
                    description_source,
                    source_ref,
                    run_id,
                    sample_index,
                    source_frame,
                    source_frame_count,
                    image_width,
                    image_height,
                    detector_ms,
                    int(ground_truth_available),
                ),
            )
            frame_id = int(cursor.lastrowid)
            if self.fts5:
                db.execute(
                    "INSERT INTO frames_fts(rowid, description) VALUES (?, ?)",
                    (frame_id, description),
                )
            return frame_id

    def update_frame_description(self, frame_id: int, description: str, source: str) -> None:
        with self.transaction() as db:
            db.execute(
                "UPDATE frames SET description=?, description_source=? WHERE frame_id=?",
                (description, source, frame_id),
            )
            if self.fts5:
                db.execute(
                    "UPDATE frames_fts SET description=? WHERE rowid=?",
                    (description, frame_id),
                )

    def update_caption(
        self,
        frame_id: int,
        caption: str,
        source: str,
        status: str,
        caption_ms: float | None = None,
    ) -> None:
        with self.transaction() as db:
            row = db.execute(
                "SELECT description FROM frames WHERE frame_id=?", (frame_id,)
            ).fetchone()
            if row is None:
                return
            db.execute(
                """UPDATE frames SET caption=?, caption_source=?, caption_status=?, caption_ms=?
                   WHERE frame_id=?""",
                (caption, source, status, caption_ms, frame_id),
            )
            if self.fts5:
                searchable = f"{row['description']} {caption}".strip()
                db.execute(
                    "UPDATE frames_fts SET description=? WHERE rowid=?",
                    (searchable, frame_id),
                )

    def add_object(self, frame_id: int, entity: dict[str, Any]) -> None:
        self.add_objects(frame_id, [entity])

    def add_objects(self, frame_id: int, entities: list[dict[str, Any]]) -> None:
        if not entities:
            return
        with self.transaction() as db:
            db.executemany(
                """INSERT INTO objects(frame_id, entity_id, label, name, color, zone, confidence, source,
                   bbox_x, bbox_y, bbox_w, bbox_h)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [(
                    frame_id,
                    entity.get("entity_id"),
                    entity.get("label", "unknown"),
                    entity.get("name"),
                    entity.get("color"),
                    entity.get("zone"),
                    entity.get("confidence"),
                    entity.get("source"),
                    *(entity.get("bbox") or (None, None, None, None)),
                ) for entity in entities],
            )

    def add_ground_truth(self, frame_id: int, entity: dict[str, Any]) -> None:
        self.add_ground_truths(frame_id, [entity])

    def add_ground_truths(self, frame_id: int, entities: list[dict[str, Any]]) -> None:
        if not entities:
            return
        with self.transaction() as db:
            db.executemany(
                """INSERT INTO ground_truth_objects(frame_id, entity_id, label, name, confidence,
                   bbox_x, bbox_y, bbox_w, bbox_h, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [(
                    frame_id,
                    entity.get("entity_id"),
                    entity.get("label", "unknown"),
                    entity.get("name"),
                    entity.get("confidence"),
                    *(entity.get("bbox") or (None, None, None, None)),
                    entity.get("source", "dataset_annotation"),
                ) for entity in entities],
            )

    def add_ignored_region(self, frame_id: int, region: dict[str, Any]) -> None:
        self.add_ignored_regions(frame_id, [region])

    def add_ignored_regions(self, frame_id: int, regions: list[dict[str, Any]]) -> None:
        if not regions:
            return
        with self.transaction() as db:
            db.executemany(
                """INSERT INTO ignored_regions(frame_id, entity_id, name, category_id, ignore_reason,
                   bbox_x, bbox_y, bbox_w, bbox_h, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [(
                    frame_id,
                    region.get("entity_id"),
                    region.get("name"),
                    region.get("category_id"),
                    region.get("ignore_reason", "dataset_ignored_annotation"),
                    *(region.get("bbox") or (None, None, None, None)),
                    region.get("source", "dataset_ignored_annotation"),
                ) for region in regions],
            )

    def add_flag(self, frame_id: int, kind: str, detail: str) -> None:
        with self.transaction() as db:
            db.execute(
                "INSERT INTO frame_flags(frame_id, kind, detail) VALUES (?, ?, ?)",
                (frame_id, kind, detail),
            )

    def add_event(
        self,
        timestamp: str,
        kind: str,
        entity_id: str | None,
        zone: str | None,
        sentence: str,
        frame_id: int,
    ) -> int:
        with self.transaction() as db:
            cursor = db.execute(
                "INSERT INTO events(ts, type, entity_id, zone, sentence, frame_id) VALUES (?, ?, ?, ?, ?, ?)",
                (timestamp, kind, entity_id, zone, sentence, frame_id),
            )
            return int(cursor.lastrowid)

    def add_alert(
        self,
        timestamp: str,
        rule: str,
        severity: str,
        sentence: str,
        entity_id: str | None,
        frame_id: int,
        zone: str | None = None,
    ) -> int:
        with self.transaction() as db:
            cursor = db.execute(
                "INSERT INTO alerts(ts, rule, severity, sentence, entity_id, zone, frame_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (timestamp, rule, severity, sentence, entity_id, zone, frame_id),
            )
            return int(cursor.lastrowid)

    def add_summary(self, ts_from: str, ts_to: str, text: str, run_id: str | None = None) -> None:
        with self.transaction() as db:
            db.execute(
                "INSERT INTO summaries(ts_from, ts_to, text, run_id) VALUES (?, ?, ?, ?)",
                (ts_from, ts_to, text, run_id),
            )

    def _rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.transaction() as db:
            return [dict(row) for row in db.execute(sql, args).fetchall()]

    @staticmethod
    def _append_frame_scope(
        clauses: list[str], args: list[Any], alias: str, run_id: str | None, source_mode: str | None = None
    ) -> None:
        if run_id:
            clauses.append(f"{alias}.run_id=?")
            args.append(run_id)
        if source_mode:
            clauses.append(f"{alias}.source_mode=?")
            args.append(source_mode)

    def list_frames(
        self,
        limit: int = 100,
        query: str | None = None,
        *,
        run_id: str | None = None,
        source_mode: str | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        args: list[Any] = []
        self._append_frame_scope(clauses, args, "f", run_id, source_mode)
        if query:
            terms = [term.replace('"', '""') for term in query.split() if term.strip()]
            if self.fts5 and terms:
                match = " OR ".join(f'"{term}"' for term in terms)
                clause_count, arg_count = len(clauses), len(args)
                try:
                    clauses.append("frames_fts MATCH ?")
                    args.append(match)
                    args.extend((limit, offset))
                    return self._rows(
                        """SELECT f.* FROM frames f JOIN frames_fts x ON x.rowid=f.frame_id
                           WHERE """ + " AND ".join(clauses) + " ORDER BY f.ts DESC LIMIT ? OFFSET ?",
                        tuple(args),
                    )
                except sqlite3.OperationalError:
                    del clauses[clause_count:]
                    del args[arg_count:]
            like = f"%{query.strip()}%"
            clauses.append("(f.description LIKE ? OR f.caption LIKE ?) COLLATE NOCASE")
            args.extend((like, like))
            args.extend((limit, offset))
            return self._rows(
                f"SELECT f.* FROM frames f WHERE {' AND '.join(clauses)} ORDER BY f.ts DESC LIMIT ? OFFSET ?",
                tuple(args),
            )
        args.extend((limit, offset))
        return self._rows(
            f"SELECT f.* FROM frames f WHERE {' AND '.join(clauses)} ORDER BY f.ts DESC LIMIT ? OFFSET ?",
            tuple(args),
        )

    def search_frames(
        self,
        query: str,
        limit: int = 100,
        *,
        run_id: str | None = None,
        source_mode: str | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Search frame IDs, source references, descriptions, and object fields."""
        clean_query = query.strip()
        if not clean_query:
            return []

        source_match = re.search(r"\bsource(?:\s+frame)?\s*#?\s*(\d+)\b", clean_query, re.IGNORECASE)
        frame_match = re.fullmatch(
            r"\s*(?:frame(?:\s+id)?|record)\s*#?\s*(\d+)(?:\s*[·|,-].*)?\s*",
            clean_query,
            re.IGNORECASE,
        )
        exact_clause = None
        exact_value: int | None = None
        if source_match:
            exact_clause = "f.source_frame=?"
            exact_value = int(source_match.group(1))
        elif frame_match:
            exact_clause = "f.frame_id=?"
            exact_value = int(frame_match.group(1))

        if exact_clause is not None and exact_value is not None:
            clauses = [exact_clause]
            args: list[Any] = [exact_value]
            self._append_frame_scope(clauses, args, "f", run_id, source_mode)
            args.extend((limit, offset))
            return self._rows(
                "SELECT f.* FROM frames f WHERE " + " AND ".join(clauses)
                + " ORDER BY f.ts DESC LIMIT ? OFFSET ?",
                tuple(args),
            )

        needle = f"%{clean_query}%"
        terms = [term.replace('"', '""') for term in clean_query.split() if term.strip()]
        if self.fts5 and terms:
            match = " OR ".join(f'"{term}"' for term in terms)
            clauses = [
                "(f.frame_id IN (SELECT rowid FROM frames_fts WHERE frames_fts MATCH ?) "
                "OR f.description LIKE ? COLLATE NOCASE OR f.caption LIKE ? COLLATE NOCASE "
                "OR f.zone LIKE ? COLLATE NOCASE OR f.ts LIKE ? COLLATE NOCASE "
                "OR f.source_ref LIKE ? COLLATE NOCASE "
                "OR CAST(f.frame_id AS TEXT) LIKE ? COLLATE NOCASE "
                "OR CAST(f.source_frame AS TEXT) LIKE ? COLLATE NOCASE "
                "OR o.label LIKE ? COLLATE NOCASE OR o.name LIKE ? COLLATE NOCASE OR o.color LIKE ? COLLATE NOCASE)"
            ]
            args = [match] + [needle] * 10
            self._append_frame_scope(clauses, args, "f", run_id, source_mode)
            args.extend((limit, offset))
            try:
                return self._rows(
                    """SELECT DISTINCT f.* FROM frames f
                       LEFT JOIN objects o ON o.frame_id=f.frame_id
                       WHERE """ + " AND ".join(clauses) + " ORDER BY f.ts DESC LIMIT ? OFFSET ?",
                    tuple(args),
                )
            except sqlite3.OperationalError:
                pass
        clauses = [
            "(f.description LIKE ? COLLATE NOCASE OR f.caption LIKE ? COLLATE NOCASE "
            "OR f.zone LIKE ? COLLATE NOCASE OR f.ts LIKE ? COLLATE NOCASE "
            "OR f.source_ref LIKE ? COLLATE NOCASE "
            "OR CAST(f.frame_id AS TEXT) LIKE ? COLLATE NOCASE "
            "OR CAST(f.source_frame AS TEXT) LIKE ? COLLATE NOCASE "
            "OR o.label LIKE ? COLLATE NOCASE OR o.name LIKE ? COLLATE NOCASE OR o.color LIKE ? COLLATE NOCASE)"
        ]
        args = [needle] * 10
        self._append_frame_scope(clauses, args, "f", run_id, source_mode)
        args.extend((limit, offset))
        return self._rows(
            """SELECT DISTINCT f.* FROM frames f
               LEFT JOIN objects o ON o.frame_id=f.frame_id
               WHERE """ + " AND ".join(clauses) + " ORDER BY f.ts DESC LIMIT ? OFFSET ?",
            tuple(args),
        )

    def query_frames(
        self,
        limit: int = 100,
        *,
        query: str | None = None,
        label: str | None = None,
        zone: str | None = None,
        date: str | None = None,
        time_start: str | None = None,
        time_end: str | None = None,
        start: str | None = None,
        end: str | None = None,
        run_id: str | None = None,
        source_mode: str | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Run a bounded structured frame query using only supplied filters."""
        clauses = ["1=1"]
        args: list[Any] = []
        self._append_frame_scope(clauses, args, "f", run_id, source_mode)
        if label:
            clauses.append("EXISTS (SELECT 1 FROM objects o WHERE o.frame_id=f.frame_id AND lower(o.label)=lower(?))")
            args.append(label)
        if zone:
            clauses.append("lower(COALESCE(f.zone, ''))=lower(?)")
            args.append(zone)
        if date:
            clauses.append("substr(f.ts, 1, 10)=?")
            args.append(date)
        if time_start and time_end:
            if time_start <= time_end:
                clauses.append("substr(f.ts, 12, 5) BETWEEN ? AND ?")
            else:
                clauses.append("(substr(f.ts, 12, 5) >= ? OR substr(f.ts, 12, 5) <= ?)")
            args.extend((time_start, time_end))
        elif time_start:
            clauses.append("substr(f.ts, 12, 5)=?")
            args.append(time_start)
        if start:
            clauses.append("f.ts >= ?")
            args.append(start)
        if end:
            clauses.append("f.ts <= ?")
            args.append(end)
        if query and query.strip():
            needle = f"%{query.strip()}%"
            clauses.append(
                "(f.description LIKE ? COLLATE NOCASE OR f.zone LIKE ? COLLATE NOCASE "
                "OR EXISTS (SELECT 1 FROM objects oq WHERE oq.frame_id=f.frame_id "
                "AND (oq.label LIKE ? COLLATE NOCASE OR oq.name LIKE ? COLLATE NOCASE OR oq.color LIKE ? COLLATE NOCASE)))"
            )
            args.extend((needle, needle, needle, needle, needle))
        args.extend((limit, offset))
        return self._rows(
            f"SELECT f.* FROM frames f WHERE {' AND '.join(clauses)} ORDER BY f.ts DESC LIMIT ? OFFSET ?",
            tuple(args),
        )

    def list_objects(self, frame_id: int) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM objects WHERE frame_id=? ORDER BY object_id", (frame_id,))

    def list_ground_truth(self, frame_id: int) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT * FROM ground_truth_objects WHERE frame_id=? ORDER BY ground_truth_id",
            (frame_id,),
        )

    def list_ignored_regions(self, frame_id: int) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT * FROM ignored_regions WHERE frame_id=? ORDER BY ignored_region_id",
            (frame_id,),
        )

    def list_flags(self, frame_id: int) -> list[dict[str, Any]]:
        return self._rows("SELECT kind, detail FROM frame_flags WHERE frame_id=? ORDER BY flag_id", (frame_id,))

    def list_events(self, limit: int = 100, run_id: str | None = None) -> list[dict[str, Any]]:
        clauses = ["f.zone IS NOT NULL", "e.zone IS NOT NULL"]
        args: list[Any] = []
        self._append_frame_scope(clauses, args, "f", run_id)
        args.append(limit)
        return self._rows(
            "SELECT e.* FROM events e JOIN frames f ON f.frame_id=e.frame_id "
            f"WHERE {' AND '.join(clauses)} ORDER BY e.ts DESC, e.event_id DESC LIMIT ?",
            tuple(args),
        )

    def query_events(
        self,
        limit: int = 200,
        *,
        label: str | None = None,
        date: str | None = None,
        time_start: str | None = None,
        time_end: str | None = None,
        zone: str | None = None,
        run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["f.zone IS NOT NULL", "e.zone IS NOT NULL"]
        args: list[Any] = []
        if label == "vehicle":
            clauses.append(
                "EXISTS (SELECT 1 FROM objects o WHERE o.frame_id=e.frame_id "
                "AND o.label IN ('truck', 'car', 'van', 'vehicle'))"
            )
        elif label:
            clauses.append(
                "EXISTS (SELECT 1 FROM objects o WHERE o.frame_id=e.frame_id AND lower(o.label)=lower(?))"
            )
            args.append(label)
        _append_time_window(clauses, args, "e.ts", "e.zone", date, time_start, time_end, zone)
        self._append_frame_scope(clauses, args, "f", run_id)
        args.append(limit)
        return self._rows(
            f"SELECT e.* FROM events e JOIN frames f ON f.frame_id=e.frame_id "
            f"WHERE {' AND '.join(clauses)} ORDER BY e.ts DESC, e.event_id DESC LIMIT ?",
            tuple(args),
        )

    def query_alerts(
        self,
        limit: int = 200,
        *,
        rules: tuple[str, ...] = (),
        date: str | None = None,
        time_start: str | None = None,
        time_end: str | None = None,
        zone: str | None = None,
        run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        args: list[Any] = []
        if rules:
            clauses.append(f"a.rule IN ({', '.join('?' for _ in rules)})")
            args.extend(rules)
        _append_time_window(clauses, args, "a.ts", "COALESCE(a.zone, f.zone, '')", date, time_start, time_end, zone)
        self._append_frame_scope(clauses, args, "f", run_id)
        args.append(limit)
        return self._rows(
            f"""SELECT a.alert_id, a.ts, a.rule, a.severity, a.sentence, a.entity_id,
                       COALESCE(a.zone, f.zone) AS zone, a.frame_id,
                       f.telemetry_source, f.telemetry_sample_index
                FROM alerts a LEFT JOIN frames f ON f.frame_id=a.frame_id
                WHERE {' AND '.join(clauses)} ORDER BY a.ts DESC, a.alert_id DESC LIMIT ?""",
            tuple(args),
        )

    def query_objects(
        self,
        label: str | None,
        limit: int = 200,
        *,
        date: str | None = None,
        time_start: str | None = None,
        time_end: str | None = None,
        zone: str | None = None,
        run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        args: list[Any] = []
        if label == "vehicle":
            clauses.append("lower(o.label) IN ('car','truck','van','vehicle')")
        elif label:
            clauses.append("lower(o.label)=lower(?)")
            args.append(label)
        _append_time_window(
            clauses, args, "f.ts", "COALESCE(o.zone, f.zone, '')", date, time_start, time_end, zone
        )
        self._append_frame_scope(clauses, args, "f", run_id)
        args.append(limit)
        return self._rows(
            f"""SELECT f.frame_id, f.ts, COALESCE(o.zone, f.zone) AS zone, f.description,
                       o.label, o.name, o.entity_id
                FROM objects o JOIN frames f ON f.frame_id=o.frame_id
                WHERE {' AND '.join(clauses)} ORDER BY f.ts DESC, f.frame_id DESC LIMIT ?""",
            tuple(args),
        )

    def list_alerts(self, limit: int = 100, run_id: str | None = None) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        args: list[Any] = []
        self._append_frame_scope(clauses, args, "f", run_id)
        args.append(limit)
        return self._rows(
            """SELECT a.alert_id, a.ts, a.rule, a.severity, a.sentence, a.entity_id,
                      COALESCE(a.zone, f.zone) AS zone, a.frame_id,
                      f.telemetry_source, f.telemetry_sample_index
               FROM alerts a LEFT JOIN frames f ON f.frame_id=a.frame_id
               WHERE """ + " AND ".join(clauses) + " ORDER BY a.ts DESC, a.alert_id DESC LIMIT ?",
            tuple(args),
        )

    def zone_activity(self, limit: int = 300, run_id: str | None = None) -> list[dict[str, Any]]:
        """Return only zone-qualified activity from authored text runs for the schematic map."""
        clauses = ["source_mode='text'", "zone IS NOT NULL"]
        args: list[Any] = []
        if run_id:
            clauses.append("run_id=?")
            args.append(run_id)
        args.append(max(1, min(limit, 500)))
        return self._rows(
            """SELECT * FROM (
                   SELECT 'event' AS category, e.event_id AS record_id, e.ts, e.type AS action,
                          e.zone, e.sentence, e.frame_id, f.run_id, f.source_mode, NULL AS severity
                   FROM events e JOIN frames f ON f.frame_id=e.frame_id
                   UNION ALL
                   SELECT 'alert' AS category, a.alert_id AS record_id, a.ts, a.rule AS action,
                          COALESCE(a.zone, f.zone) AS zone, a.sentence, a.frame_id,
                          f.run_id, f.source_mode, a.severity
                   FROM alerts a JOIN frames f ON f.frame_id=a.frame_id
               ) activity
               WHERE """ + " AND ".join(clauses) + " ORDER BY ts DESC, record_id DESC LIMIT ?",
            tuple(args),
        )

    def visual_observations(
        self, run_id: str, limit: int = 100
    ) -> list[dict[str, Any]]:
        """List detector outputs for review without joining annotations or inventing map positions."""
        return self._rows(
            """SELECT f.frame_id, f.ts, f.run_id, f.source_ref, f.source_frame,
                      f.description, o.label, o.name, o.confidence, o.source
               FROM objects o JOIN frames f ON f.frame_id=o.frame_id
               WHERE f.run_id=? AND f.source_mode='image_inference'
               ORDER BY f.frame_id DESC, o.object_id DESC LIMIT ?""",
            (run_id, max(1, min(limit, 300))),
        )

    def list_summaries(self, limit: int = 20, run_id: str | None = None) -> list[dict[str, Any]]:
        if run_id:
            return self._rows(
                "SELECT * FROM summaries WHERE run_id=? ORDER BY ts_from DESC LIMIT ?",
                (run_id, limit),
            )
        return self._rows("SELECT * FROM summaries ORDER BY ts_from DESC LIMIT ?", (limit,))

    def find_objects(
        self, label: str, limit: int = 100, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        clauses = ["lower(o.label)=lower(?)"]
        args: list[Any] = [label]
        self._append_frame_scope(clauses, args, "f", run_id)
        args.append(limit)
        return self._rows(
            """SELECT f.frame_id, f.ts, f.zone, f.description, o.label, o.name, o.entity_id
               FROM objects o JOIN frames f ON f.frame_id=o.frame_id
               WHERE """ + " AND ".join(clauses) + " ORDER BY f.ts DESC LIMIT ?",
            tuple(args),
        )

    def find_object_events(
        self, label: str, limit: int = 100, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        clauses = ["lower(o.label)=lower(?)"]
        args: list[Any] = [label]
        self._append_frame_scope(clauses, args, "f", run_id)
        args.append(limit)
        return self._rows(
            """SELECT DISTINCT e.event_id, e.ts, e.type, e.entity_id, e.zone, e.sentence, e.frame_id
               FROM events e JOIN frames f ON f.frame_id=e.frame_id
               JOIN objects o ON o.frame_id=e.frame_id
               WHERE """ + " AND ".join(clauses) + " ORDER BY e.ts DESC, e.event_id DESC LIMIT ?",
            tuple(args),
        )

    def count_entries(
        self,
        label: str | None = None,
        *,
        date: str | None = None,
        time_start: str | None = None,
        time_end: str | None = None,
        zone: str | None = None,
        run_id: str | None = None,
    ) -> int:
        """Count entry events in SQL without loading the full event history."""
        # A dataset detection has no property-zone context. Never turn an
        # unlocated appearance into a property-entry count.
        clauses = ["e.type IN ('appeared', 'reentered')", "f.zone IS NOT NULL", "e.zone IS NOT NULL"]
        args: list[Any] = []
        if label == "vehicle":
            clauses.append(
                "EXISTS (SELECT 1 FROM objects o WHERE o.frame_id=e.frame_id "
                "AND o.label IN ('truck', 'car', 'van', 'vehicle'))"
            )
        elif label:
            clauses.append(
                "EXISTS (SELECT 1 FROM objects o WHERE o.frame_id=e.frame_id AND lower(o.label)=lower(?))"
            )
            args.append(label)
        if date:
            clauses.append("substr(e.ts, 1, 10)=?")
            args.append(date)
        if time_start and time_end:
            if time_start <= time_end:
                clauses.append("substr(e.ts, 12, 5) BETWEEN ? AND ?")
            else:
                clauses.append("(substr(e.ts, 12, 5) >= ? OR substr(e.ts, 12, 5) <= ?)")
            args.extend((time_start, time_end))
        elif time_start:
            clauses.append("substr(e.ts, 12, 5)=?")
            args.append(time_start)
        if zone:
            clauses.append("lower(COALESCE(e.zone, ''))=lower(?)")
            args.append(zone)
        self._append_frame_scope(clauses, args, "f", run_id)
        rows = self._rows(
            f"SELECT COUNT(DISTINCT e.event_id) AS total FROM events e "
            f"JOIN frames f ON f.frame_id=e.frame_id WHERE {' AND '.join(clauses)}",
            tuple(args),
        )
        return int(rows[0]["total"]) if rows else 0

    def find_vehicle_events(
        self, limit: int = 100, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        clauses = ["o.label IN ('truck', 'car', 'van', 'vehicle')"]
        args: list[Any] = []
        self._append_frame_scope(clauses, args, "f", run_id)
        args.append(limit)
        return self._rows(
            """SELECT DISTINCT e.event_id, e.ts, e.type, e.entity_id, e.zone, e.sentence, e.frame_id
               FROM events e JOIN frames f ON f.frame_id=e.frame_id
               JOIN objects o ON o.frame_id=e.frame_id
               WHERE """ + " AND ".join(clauses) + " ORDER BY e.ts DESC, e.event_id DESC LIMIT ?",
            tuple(args),
        )

    def find_zone(
        self, zone: str, limit: int = 100, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        clauses = ["lower(zone)=lower(?)"]
        args: list[Any] = [zone]
        if run_id:
            clauses.append("run_id=?")
            args.append(run_id)
        args.append(limit)
        return self._rows(
            "SELECT frame_id, ts, zone, description FROM frames WHERE "
            + " AND ".join(clauses)
            + " ORDER BY ts DESC LIMIT ?",
            tuple(args),
        )

    def find_time_range(
        self, start: str, end: str, limit: int = 100, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        clauses = ["ts BETWEEN ? AND ?"]
        args: list[Any] = [start, end]
        if run_id:
            clauses.append("run_id=?")
            args.append(run_id)
        args.append(limit)
        return self._rows(
            "SELECT frame_id, ts, zone, description FROM frames WHERE "
            + " AND ".join(clauses)
            + " ORDER BY ts LIMIT ?",
            tuple(args),
        )

    def counts(self, run_id: str | None = None) -> dict[str, int]:
        queries = {
            "frames": "SELECT COUNT(*) FROM frames WHERE (? IS NULL OR run_id=?)",
            "objects": "SELECT COUNT(*) FROM objects o JOIN frames f USING(frame_id) WHERE (? IS NULL OR f.run_id=?)",
            "events": "SELECT COUNT(*) FROM events e JOIN frames f ON f.frame_id=e.frame_id WHERE f.zone IS NOT NULL AND e.zone IS NOT NULL AND (? IS NULL OR f.run_id=?)",
            "alerts": "SELECT COUNT(*) FROM alerts a JOIN frames f ON f.frame_id=a.frame_id WHERE (? IS NULL OR f.run_id=?)",
        }
        with self.transaction() as db:
            return {
                name: int(db.execute(sql, (run_id, run_id)).fetchone()[0])
                for name, sql in queries.items()
            }

    def detection_metrics(
        self,
        iou_threshold: float = 0.5,
        run_id: str | None = None,
        min_confidence: float | None = None,
        class_agnostic: bool = False,
    ) -> dict[str, Any]:
        frame_ids = [
            int(row["frame_id"])
            for row in self._rows(
                "SELECT frame_id FROM frames WHERE source_mode='image_inference' "
                "AND (ground_truth_available=1 OR EXISTS (SELECT 1 FROM ground_truth_objects gt WHERE gt.frame_id=frames.frame_id)) "
                "AND (? IS NULL OR run_id=?) ORDER BY frame_id",
                (run_id, run_id),
            )
        ]
        total_image_rows = self._rows(
            "SELECT COUNT(*) AS total FROM frames WHERE source_mode='image_inference' AND (? IS NULL OR run_id=?)",
            (run_id, run_id),
        )
        frames_without_ground_truth = max(0, int(total_image_rows[0]["total"]) - len(frame_ids)) if total_image_rows else 0
        if not frame_ids:
            return {
                "frames_evaluated": 0,
                "frames_without_ground_truth": frames_without_ground_truth,
                "prediction_boxes": 0,
                "raw_prediction_boxes": 0,
                "ignored_prediction_boxes": 0,
                "annotation_boxes": 0,
                "iou_threshold": iou_threshold,
                "min_confidence": min_confidence,
                "class_agnostic": class_agnostic,
                "true_positives": 0,
                "false_positives": 0,
                "false_negatives": 0,
                "precision": None,
                "recall": None,
                "f1": None,
                "per_class": {},
            }

        true_positive = false_positive = false_negative = 0
        prediction_count = raw_prediction_count = ignored_prediction_count = annotation_count = 0
        per_class: dict[str, dict[str, int]] = {}
        for frame_id in frame_ids:
            predictions = self.list_objects(frame_id)
            if min_confidence is not None:
                predictions = [
                    row for row in predictions
                    if row.get("confidence") is not None
                    and float(row["confidence"]) >= min_confidence
                ]
            truth = self.list_ground_truth(frame_id)
            ignore_regions = self.list_ignored_regions(frame_id)
            raw_prediction_count += len(predictions)
            annotation_count += len(truth)
            labels = {"all_objects"} if class_agnostic else {str(row["label"]) for row in predictions + truth}
            for label in labels:
                metrics = per_class.setdefault(label, {"tp": 0, "fp": 0, "fn": 0})
                predicted = predictions if class_agnostic else [row for row in predictions if row["label"] == label]
                expected = truth if class_agnostic else [row for row in truth if row["label"] == label]
                pairs = []
                for pred_index, pred in enumerate(predicted):
                    for truth_index, target in enumerate(expected):
                        overlap = _bbox_iou(pred, target)
                        if overlap >= iou_threshold:
                            pairs.append((overlap, pred_index, truth_index))
                pairs.sort(reverse=True)
                matched_predictions: set[int] = set()
                matched_truth: set[int] = set()
                for _, pred_index, truth_index in pairs:
                    if pred_index not in matched_predictions and truth_index not in matched_truth:
                        matched_predictions.add(pred_index)
                        matched_truth.add(truth_index)
                tp = len(matched_predictions)
                unmatched_prediction_indices = set(range(len(predicted))) - matched_predictions
                ignored_prediction_indices = {
                    pred_index for pred_index in unmatched_prediction_indices
                    if any(_bbox_fraction_inside(predicted[pred_index], region) >= iou_threshold for region in ignore_regions)
                }
                ignored_prediction_count += len(ignored_prediction_indices)
                fp = len(unmatched_prediction_indices) - len(ignored_prediction_indices)
                fn = len(expected) - tp
                metrics["tp"] += tp
                metrics["fp"] += fp
                metrics["fn"] += fn
                true_positive += tp
                false_positive += fp
                false_negative += fn
                prediction_count += len(predicted) - len(ignored_prediction_indices)

        precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
        recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
        return {
            "frames_evaluated": len(frame_ids),
            "frames_without_ground_truth": frames_without_ground_truth,
            "prediction_boxes": prediction_count,
            "raw_prediction_boxes": raw_prediction_count,
            "ignored_prediction_boxes": ignored_prediction_count,
            "annotation_boxes": annotation_count,
            "run_id": run_id,
            "iou_threshold": iou_threshold,
            "min_confidence": min_confidence,
            "class_agnostic": class_agnostic,
            "min_confidence": min_confidence,
            "true_positives": true_positive,
            "false_positives": false_positive,
            "false_negatives": false_negative,
            "precision": precision,
            "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
            "per_class": per_class,
        }

    def latest_frame(self, run_id: str | None = None) -> dict[str, Any] | None:
        if run_id:
            rows = self._rows(
                "SELECT * FROM frames WHERE run_id=? ORDER BY frame_id DESC LIMIT 1", (run_id,)
            )
        else:
            rows = self._rows("SELECT * FROM frames ORDER BY frame_id DESC LIMIT 1")
        if not rows:
            return None
        frame = rows[0]
        frame["objects"] = self.list_objects(frame["frame_id"])
        frame["ground_truth"] = self.list_ground_truth(frame["frame_id"])
        frame["ignore_regions"] = self.list_ignored_regions(frame["frame_id"])
        frame["flags"] = self.list_flags(frame["frame_id"])
        return frame

    def get_frame(self, frame_id: int) -> dict[str, Any] | None:
        rows = self._rows("SELECT * FROM frames WHERE frame_id=?", (frame_id,))
        if not rows:
            return None
        frame = rows[0]
        frame["objects"] = self.list_objects(frame_id)
        frame["ground_truth"] = self.list_ground_truth(frame_id)
        frame["ignore_regions"] = self.list_ignored_regions(frame_id)
        frame["flags"] = self.list_flags(frame_id)
        return frame

    def frame_run_id(self, frame_id: int) -> str | None:
        rows = self._rows("SELECT run_id FROM frames WHERE frame_id=?", (frame_id,))
        return str(rows[0]["run_id"]) if rows and rows[0].get("run_id") else None


def _append_time_window(
    clauses: list[str],
    args: list[Any],
    timestamp_column: str,
    zone_column: str,
    date: str | None,
    time_start: str | None,
    time_end: str | None,
    zone: str | None,
) -> None:
    if date:
        clauses.append(f"substr({timestamp_column}, 1, 10)=?")
        args.append(date)
    if time_start and time_end:
        if time_start <= time_end:
            clauses.append(f"substr({timestamp_column}, 12, 5) BETWEEN ? AND ?")
        else:
            clauses.append(
                f"(substr({timestamp_column}, 12, 5) >= ? OR substr({timestamp_column}, 12, 5) <= ?)"
            )
        args.extend((time_start, time_end))
    elif time_start:
        clauses.append(f"substr({timestamp_column}, 12, 5)=?")
        args.append(time_start)
    if zone:
        clauses.append(f"lower({zone_column})=lower(?)")
        args.append(zone)


def _bbox_iou(left: dict[str, Any], right: dict[str, Any]) -> float:
    if any(left.get(key) is None for key in ("bbox_x", "bbox_y", "bbox_w", "bbox_h")):
        return 0.0
    if any(right.get(key) is None for key in ("bbox_x", "bbox_y", "bbox_w", "bbox_h")):
        return 0.0
    x1 = max(float(left["bbox_x"]), float(right["bbox_x"]))
    y1 = max(float(left["bbox_y"]), float(right["bbox_y"]))
    x2 = min(float(left["bbox_x"]) + float(left["bbox_w"]), float(right["bbox_x"]) + float(right["bbox_w"]))
    y2 = min(float(left["bbox_y"]) + float(left["bbox_h"]), float(right["bbox_y"]) + float(right["bbox_h"]))
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    left_area = max(0.0, float(left["bbox_w"])) * max(0.0, float(left["bbox_h"]))
    right_area = max(0.0, float(right["bbox_w"])) * max(0.0, float(right["bbox_h"]))
    union = left_area + right_area - intersection
    return intersection / union if union > 0 else 0.0


def _bbox_fraction_inside(detection: dict[str, Any], region: dict[str, Any]) -> float:
    """Return the detected-box area covered by an ignore annotation (VisDrone overlap rule)."""
    if any(detection.get(key) is None for key in ("bbox_x", "bbox_y", "bbox_w", "bbox_h")):
        return 0.0
    if any(region.get(key) is None for key in ("bbox_x", "bbox_y", "bbox_w", "bbox_h")):
        return 0.0
    x1 = max(float(detection["bbox_x"]), float(region["bbox_x"]))
    y1 = max(float(detection["bbox_y"]), float(region["bbox_y"]))
    x2 = min(
        float(detection["bbox_x"]) + float(detection["bbox_w"]),
        float(region["bbox_x"]) + float(region["bbox_w"]),
    )
    y2 = min(
        float(detection["bbox_y"]) + float(detection["bbox_h"]),
        float(region["bbox_y"]) + float(region["bbox_h"]),
    )
    area = max(0.0, float(detection["bbox_w"])) * max(0.0, float(detection["bbox_h"]))
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    return intersection / area if area > 0 else 0.0
