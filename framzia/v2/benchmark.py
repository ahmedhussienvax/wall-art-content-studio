"""Performance measurement and profiling for repeated status work (Task I12)."""
import json
from pathlib import Path
import time
import tracemalloc

from .automation_config import runtime_status
from .automation_plan import automation_overview, automation_status
from .automation_review import list_reviews
from .diagnostics import run_diagnostics
from .safe_io import atomic_write_text, safe_report_destination


def time_operation(fn, *args, **kwargs):
    tracemalloc.start()
    t0 = time.perf_counter()
    result = fn(*args, **kwargs)
    t1 = time.perf_counter()
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    duration_ms = round((t1 - t0) * 1000, 2)
    return result, duration_ms, peak


def run_status_benchmark(root, batch="Batch_001", output_file=None):
    root = Path(root).resolve()
    report = {
        "schema_version": 2,
        "kind": "status-benchmark-report",
        "batch": batch,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "measurements": {},
    }

    # 1. automation_status
    _, dur_status, peak_status = time_operation(automation_status, root, batch)
    report["measurements"]["automation_status"] = {"duration_ms": dur_status, "peak_memory_bytes": peak_status}

    # 2. automation_overview
    _, dur_overview, peak_overview = time_operation(automation_overview, root, batch)
    report["measurements"]["automation_overview"] = {"duration_ms": dur_overview, "peak_memory_bytes": peak_overview}

    # 3. list_reviews
    _, dur, peak = time_operation(list_reviews, root, batch)
    report["measurements"]["list_reviews"] = {"duration_ms": dur, "peak_memory_bytes": peak}

    # 4. runtime_status
    _, dur, peak = time_operation(runtime_status, root)
    report["measurements"]["runtime_status"] = {"duration_ms": dur, "peak_memory_bytes": peak}

    # 5. run_diagnostics
    _, dur, peak = time_operation(run_diagnostics, root, batch=batch, expensive_verify=False)
    report["measurements"]["diagnostics_light"] = {"duration_ms": dur, "peak_memory_bytes": peak}

    report["comparison"] = {
        "status_duration_ms": dur_status,
        "overview_duration_ms": dur_overview,
        "status_peak_memory_bytes": peak_status,
        "overview_peak_memory_bytes": peak_overview,
        "speedup_ratio": round(dur_status / max(0.01, dur_overview), 2),
    }

    total_time = sum(m["duration_ms"] for m in report["measurements"].values())
    report["total_benchmark_time_ms"] = round(total_time, 2)

    if output_file:
        out_path = safe_report_destination(root, output_file)
        atomic_write_text(out_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")

    return report
