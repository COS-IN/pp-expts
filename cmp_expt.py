#!/usr/bin/env python3
"""Compare saved analysis summaries for two experiment result directories."""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path

from tracecmp import pair_runs


METRICS = (
    ("End-to-end (ms)", "e2e_duration_us", 1.0 / 1000.0),
    ("Worker-to-container call (ms)", "worker_duration_us", 1.0 / 1000.0),
    ("Container-call overhead (ms)", "container_call_overhead_us", 1.0 / 1000.0),
    ("Execution (ms)", "code_duration_sec", 1000.0),
    ("Full worker service (ms; log)", "worker_service_e2e_us", 1.0 / 1000.0),
    ("Dispatcher queue wait (ms; log)", "dispatcher_queue_wait_us", 1.0 / 1000.0),
    ("Container startup (ms; log)", "container_startup_us", 1.0 / 1000.0),
)
PERCENTILES = ("mean", "p50", "p95", "p99")


def load_run(directory: Path) -> dict:
    directory = directory.expanduser().resolve()
    summary_path = directory / "analysis" / "summary.json"
    functions_path = directory / "analysis" / "function_summary.csv"
    if not summary_path.is_file() or not functions_path.is_file():
        raise FileNotFoundError(
            f"{directory} needs analysis/summary.json and analysis/function_summary.csv; "
            "run scripts/analysis/analyze_results.py first"
        )

    with summary_path.open() as source:
        summary = json.load(source)
    with functions_path.open(newline="") as source:
        rows = list(csv.DictReader(source))

    all_calls = {
        row["function_name"]: row
        for row in rows
        if row.get("invocation_class") == "all"
    }
    cold_calls = {
        row["function_name"]: int(row.get("count", 0))
        for row in rows
        if row.get("invocation_class") == "cold"
    }
    return {
        "directory": directory,
        "label": directory.name,
        "counts": summary["invocations_summary"],
        "all": all_calls,
        "cold": cold_calls,
    }


def number(row: dict, key: str) -> float | None:
    value = row.get(key)
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def weighted_mean(run: dict, column: str, scale: float) -> float | None:
    weighted_sum = 0.0
    count_sum = 0
    for row in run["all"].values():
        count = int(row.get(f"{column}_n") or 0)
        if not count:
            count = int(row.get("count", 0)) if number(row, f"{column}_mean") is not None else 0
        mean = number(row, f"{column}_mean")
        if count > 0 and mean is not None:
            weighted_sum += count * mean * scale
            count_sum += count
    return weighted_sum / count_sum if count_sum else None


def sample_count(run: dict, column: str) -> int:
    return sum(int(row.get(f"{column}_n") or 0) for row in run["all"].values())


def change_percent(first: float | None, second: float | None) -> str:
    if first is None or second is None or first == 0:
        return "n/a"
    return f"{(second / first - 1.0) * 100:+.2f}%"


def fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def fmt_pair(a: float | None, b: float | None) -> str:
    return f"{fmt(a)} / {fmt(b)}"


# TODO: enrich outlier context from worker logs by joining all scheduling records on
# thread ID, then correlate perf/bpftrace and other system logs by time. Preserve the
# relative worker-start timestamp below as the alignment key and show source/coverage.
def ranked_outliers(first: dict, second: dict, limit: int) -> tuple[list[dict], list[dict]]:
    """Return paired candidate calls above their function's reference p95."""
    paired, _, _ = pair_runs(first["directory"], second["directory"])
    outliers = [
        call for call in paired
        if call["a"]["success"] and call["b"]["success"]
        and call["a"]["e2e_ms"] is not None and call["b"]["e2e_ms"] is not None
        and call["reference_p95_ms"] is not None
        and call["b"]["e2e_ms"] > call["a"]["e2e_ms"]
        and call["b"]["e2e_ms"] >= call["reference_p95_ms"]
    ]
    outliers.sort(
        key=lambda call: call["b"]["e2e_ms"] - call["a"]["e2e_ms"],
        reverse=True,
    )
    return (outliers[:limit] if limit else outliers), outliers


def outlier_section(first: dict, second: dict, limit: int) -> list[str]:
    outliers, all_outliers = ranked_outliers(first, second, limit)
    cold_b = sum(call["b"]["cold"] for call in outliers)
    cold_a = sum(call["a"]["cold"] for call in outliers)
    all_cold_b = sum(call["b"]["cold"] for call in all_outliers)
    all_cold_a = sum(call["a"]["cold"] for call in all_outliers)
    delta_for = lambda call: call["b"]["e2e_ms"] - call["a"]["e2e_ms"]
    groups = {
        "Warm in both": [c for c in all_outliers if not c["a"]["cold"] and not c["b"]["cold"]],
        "Cold in A only": [c for c in all_outliers if c["a"]["cold"] and not c["b"]["cold"]],
        "Cold in B only": [c for c in all_outliers if not c["a"]["cold"] and c["b"]["cold"]],
        "Cold in both": [c for c in all_outliers if c["a"]["cold"] and c["b"]["cold"]],
    }
    logged_cold_starts = [
        c["b"]["events"].get("container_start_ms")
        for c in all_outliers
        if c["b"]["cold"] and c["b"]["events"].get("container_start_ms") is not None
    ]
    logged_cold_queues = [
        c["b"]["events"].get("exact_queue_ms")
        for c in all_outliers
        if c["b"]["cold"] and c["b"]["events"].get("exact_queue_ms") is not None
    ]
    heading_limit = f"top {limit}" if limit else "all"
    lines = [
        "",
        "## Paired tail outliers",
        "",
        f"Showing {len(outliers)} of {len(all_outliers)} successful pairs where B is slower than A and B's E2E is at or above that function's A p95. Sorted by largest absolute E2E increase. Cold counts across all flagged pairs are A={all_cold_a}, B={all_cold_b}; among shown rows they are A={cold_a}, B={cold_b}.",
        "This flags candidate tail regressions against each function's reference distribution; cold status and worker log timings help distinguish startup outliers from warm slowdowns. `n/a` means the source run did not retain that per-invocation log event.",
        "`Since worker start` uses the worker's first logger timestamp and the per-TID request timestamp when available. A `~` marks a fallback to the client-side invocation timestamp because its worker request event was unavailable.",
        "",
        "| Cold status | Flagged pairs | Mean Δ E2E (ms) | Sum Δ E2E (ms) |",
        "|---|---:|---:|---:|",
    ]
    for label, calls in groups.items():
        deltas = [delta_for(call) for call in calls]
        lines.append(
            f"| {label} | {len(calls)} | {fmt(statistics.fmean(deltas) if deltas else None)} "
            f"| {fmt(sum(deltas)) if deltas else '0.000'} |"
        )
    lines.extend([
        "",
        f"For B-cold flagged pairs, worker logs contain startup timings for {len(logged_cold_starts)} calls (mean {fmt(statistics.fmean(logged_cold_starts) if logged_cold_starts else None)} ms) and queue timings for {len(logged_cold_queues)} calls (mean {fmt(statistics.fmean(logged_cold_queues) if logged_cold_queues else None)} ms).",
        "",
        f"{heading_limit.capitalize()} by Δ E2E",
        "",
        "| Rank | Trace row | Function / occurrence | Since worker start A/B (s) | Cold A/B | E2E A / B ms (Δ) | Execution A / B ms | Worker call A / B ms | Worker service A / B ms | Queue A / B ms | Startup A / B ms | Domain A/B | CPU A/B % |",
        "|---:|---:|---|---:|:---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for rank, call in enumerate(outliers, 1):
        a, b = call["a"], call["b"]
        delta = b["e2e_ms"] - a["e2e_ms"]
        percent = (delta / a["e2e_ms"] * 100) if a["e2e_ms"] else None
        delta_text = f"{delta:+.3f} ({percent:+.1f}%)" if percent is not None else f"{delta:+.3f}"
        event_a, event_b = a["events"], b["events"]
        queue_a = event_a.get("exact_queue_ms")
        queue_b = event_b.get("exact_queue_ms")
        startup_a = event_a.get("container_start_ms")
        startup_b = event_b.get("container_start_ms")
        service_a = event_a.get("worker_service_e2e_ms")
        service_b = event_b.get("worker_service_e2e_ms")
        elapsed_a = fmt(a.get("worker_elapsed_s"))
        elapsed_b = fmt(b.get("worker_elapsed_s"))
        if a.get("worker_elapsed_approx") and elapsed_a != "n/a":
            elapsed_a = "~" + elapsed_a
        if b.get("worker_elapsed_approx") and elapsed_b != "n/a":
            elapsed_b = "~" + elapsed_b
        lines.append(
            f"| {rank} | {call['trace_index']} | {call['function']} / #{call['occurrence']} "
            f"| {elapsed_a} / {elapsed_b} "
            f"| {int(a['cold'])}/{int(b['cold'])} "
            f"| {fmt(a['e2e_ms'])} / {fmt(b['e2e_ms'])} ({delta_text}) "
            f"| {fmt(a['execution_ms'])} / {fmt(b['execution_ms'])} "
            f"| {fmt(a['worker_ms'])} / {fmt(b['worker_ms'])} "
            f"| {fmt(service_a)} / {fmt(service_b)} "
            f"| {fmt(queue_a)} / {fmt(queue_b)} "
            f"| {fmt(startup_a)} / {fmt(startup_b)} "
            f"| {a['domain'] or 'n/a'}/{b['domain'] or 'n/a'} "
            f"| {fmt(a['cpu_utilization'])}/{fmt(b['cpu_utilization'])} |"
        )
    if not outliers:
        lines.append("| — | — | No paired calls met the outlier criteria | — | — | — | — | — | — | — | — | — | — |")
    return lines


def render(first: dict, second: dict, outlier_limit: int = 50) -> str:
    first_counts = first["counts"]
    second_counts = second["counts"]
    lines = [
        "# Experiment comparison",
        "",
        f"- First: `{first['directory']}`",
        f"- Second: `{second['directory']}`",
        "- Latency statistics include successful cold and warm invocations.",
        "- Percentage change is second relative to first; positive means slower.",
        "- `worker_duration_us` is the worker-to-container call duration, not full worker request time. Container-call overhead is that duration minus function execution.",
        "- Full worker E2E, queue wait, and container startup use per-invocation worker log events. Their sample counts are shown; the first run's worker events were lost during cleanup.",
        "",
        "## Aggregate latency",
        "",
        f"Successful invocations: {first_counts['successful']}/{first_counts['total']} "
        f"→ {second_counts['successful']}/{second_counts['total']}; "
        f"cold: {sum(first['cold'].values())} → {sum(second['cold'].values())}.",
        "",
        "| Metric | Samples A/B | First mean (ms) | Second mean (ms) | Change |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, column, scale in METRICS:
        first_mean = weighted_mean(first, column, scale)
        second_mean = weighted_mean(second, column, scale)
        lines.append(
            f"| {label} | {sample_count(first, column)}/{sample_count(second, column)} "
            f"| {fmt(first_mean)} | {fmt(second_mean)} "
            f"| {change_percent(first_mean, second_mean)} |"
        )

    functions = sorted(set(first["all"]) | set(second["all"]))
    for metric_label, column, scale in METRICS:
        lines.extend([
            "",
            f"## Per-function {metric_label.lower()}",
            "",
            "| Function | Calls A/B | Metric samples A/B | Cold A/B | Mean A (ms) | Mean B (ms) | Mean Δ | "
            "p50 A (ms) | p50 B (ms) | p50 Δ | p95 A (ms) | p95 B (ms) | p95 Δ | "
            "p99 A (ms) | p99 B (ms) | p99 Δ |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for function in functions:
            a = first["all"].get(function, {})
            b = second["all"].get(function, {})
            stats_a = {
                stat: (number(a, f"{column}_{stat}") * scale
                       if number(a, f"{column}_{stat}") is not None else None)
                for stat in PERCENTILES
            }
            stats_b = {
                stat: (number(b, f"{column}_{stat}") * scale
                       if number(b, f"{column}_{stat}") is not None else None)
                for stat in PERCENTILES
            }
            row = [
                function,
                f"{a.get('count', 0)}/{b.get('count', 0)}",
                f"{a.get(f'{column}_n', a.get('count', 0)) or 0}/{b.get(f'{column}_n', b.get('count', 0)) or 0}",
                f"{first['cold'].get(function, 0)}/{second['cold'].get(function, 0)}",
            ]
            for stat in PERCENTILES:
                row.extend((fmt(stats_a[stat]), fmt(stats_b[stat]),
                            change_percent(stats_a[stat], stats_b[stat])))
            lines.append("| " + " | ".join(row) + " |")
    lines.extend(outlier_section(first, second, outlier_limit))
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path, help="baseline result directory")
    parser.add_argument("second", type=Path, help="result directory to compare against baseline")
    parser.add_argument("--output", type=Path, help="also write the Markdown report to this path")
    parser.add_argument("--outliers", type=int, default=50,
                        help="maximum paired tail outliers to include (0 means all; default: 50)")
    args = parser.parse_args()

    if args.outliers < 0:
        parser.error("--outliers must be zero or greater")

    try:
        report = render(load_run(args.first), load_run(args.second))
    except (FileNotFoundError, KeyError, ValueError, json.JSONDecodeError) as error:
        parser.error(str(error))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report)
    print(report, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
