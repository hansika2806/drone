from __future__ import annotations

import argparse
import json
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

ZONES = ("main gate", "garage", "perimeter")
BASE_TIME = datetime(2026, 12, 2, tzinfo=timezone.utc)


def median_query_ms(connection: sqlite3.Connection, sql: str, repetitions: int = 9) -> float:
    samples: list[float] = []
    for _ in range(repetitions):
        started = time.perf_counter()
        cursor = connection.execute(sql, ("main gate",))
        cursor.fetchone()
        cursor.close()
        samples.append((time.perf_counter() - started) * 1000)
    return statistics.median(samples)


def run_size(frame_count: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="flytbase-index-bench-", dir=PROJECT_ROOT / "tmp") as scratch:
        connection = sqlite3.connect(Path(scratch) / "benchmark.sqlite3")
        try:
            connection.execute(
                """CREATE TABLE frames (
                    frame_id INTEGER PRIMARY KEY,
                    ts TEXT NOT NULL,
                    zone TEXT,
                    description TEXT NOT NULL
                )"""
            )
            connection.execute("CREATE INDEX idx_frames_zone ON frames(zone)")
            started = time.perf_counter()
            cursor = connection.cursor()
            batch: list[tuple[object, ...]] = []
            for index in range(frame_count):
                timestamp = (BASE_TIME + timedelta(seconds=index)).isoformat(timespec="seconds")
                zone = ZONES[index % len(ZONES)]
                batch.append((timestamp, zone, f"Synthetic monitoring frame {index} at {zone}"))
                if len(batch) == 2000:
                    cursor.executemany(
                        "INSERT INTO frames(ts, zone, description) VALUES (?, ?, ?)",
                        batch,
                    )
                    batch.clear()
            if batch:
                cursor.executemany(
                    "INSERT INTO frames(ts, zone, description) VALUES (?, ?, ?)",
                    batch,
                )
            cursor.close()
            connection.commit()
            ingest_seconds = time.perf_counter() - started

            indexed_ms = median_query_ms(
                connection,
                "SELECT COUNT(*) FROM frames INDEXED BY idx_frames_zone WHERE zone=?",
            )
            full_scan_ms = median_query_ms(
                connection,
                "SELECT COUNT(*) FROM frames NOT INDEXED WHERE zone=?",
            )
            count_cursor = connection.execute(
                "SELECT COUNT(*) FROM frames WHERE zone=?", ("main gate",)
            )
            matching_rows = count_cursor.fetchone()[0]
            count_cursor.close()
        finally:
            connection.close()
        return {
            "frames": frame_count,
            "ingest_seconds": round(ingest_seconds, 4),
            "ingest_frames_per_second": round(frame_count / ingest_seconds, 1),
            "main_gate_matching_rows": matching_rows,
            "indexed_zone_query_median_ms": round(indexed_ms, 4),
            "forced_full_scan_median_ms": round(full_scan_ms, 4),
            "query_repetitions": 9,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure synthetic SQLite frame-index scale.")
    parser.add_argument("--counts", nargs="+", type=int, default=[10_000, 100_000])
    parser.add_argument("--output", type=Path, help="Optional path to write the JSON results.")
    args = parser.parse_args()
    if any(count <= 0 for count in args.counts):
        parser.error("frame counts must be positive")

    result = {
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "sqlite": __import__("sqlite3").sqlite_version,
            "scope": "Synthetic frame rows in a minimal SQLite frame table; bulk insert; zone index versus forced table scan.",
        },
        "results": [run_size(count) for count in args.counts],
    }
    rendered = json.dumps(result, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
