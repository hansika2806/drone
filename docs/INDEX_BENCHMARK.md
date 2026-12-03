# Synthetic frame-index benchmark

Re-run from the project root:

```powershell
.\.venv\Scripts\python.exe scripts\benchmark_index.py --output docs\index_benchmark_results.json
```

The script bulk-inserts timestamped synthetic rows into a minimal SQLite frame table with the same zone index used by the application. It compares the median of nine exact-zone count queries using that index with a forced full-table scan. The timings below were collected in this workspace on Windows 10, Python 3.11.7, SQLite 3.43.1.

| Synthetic frames | Bulk insert time | Rows / second | Indexed zone query median | Forced full scan median |
|---:|---:|---:|---:|---:|
| 10,000 | 0.0634 s | 157,724.2 | 0.4381 ms | 0.9584 ms |
| 100,000 | 0.8525 s | 117,306.2 | 3.4777 ms | 24.2819 ms |

This isolates SQLite row ingestion and zone-index lookup. The insert bypasses parsing, rules, event writes, and audit logging, so the throughput is **not** an end-to-end application throughput claim. Machine load and filesystem cache affect these small query timings. Raw output is in [`index_benchmark_results.json`](index_benchmark_results.json).
