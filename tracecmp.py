#!/usr/bin/env python3
"""Create a self-contained per-invocation latency waterfall for two trace runs."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import html
import json
from collections import defaultdict
from pathlib import Path


def only_file(directory: Path, pattern: str) -> Path:
    paths = sorted(directory.glob(pattern))
    if len(paths) != 1:
        raise ValueError(f"expected one {pattern} in {directory}, found {len(paths)}")
    return paths[0]


def read_trace(directory: Path) -> tuple[Path, list[dict[str, str]]]:
    paths = []
    for candidate in sorted(directory.glob("*.csv")):
        if candidate.name.startswith("output-"):
            continue
        with candidate.open(newline="", errors="replace") as source:
            headers = set(csv.DictReader(source).fieldnames or [])
        if {"func_name", "invoke_time_ms"}.issubset(headers):
            paths.append(candidate)
    if len(paths) != 1:
        raise ValueError(f"expected one copied input trace in {directory}, found {len(paths)}")
    path = paths[0]
    with path.open(newline="") as source:
        rows = list(csv.DictReader(source))
    if not rows:
        raise ValueError(f"trace is empty: {path}")
    return path, rows


def number(value: object) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result


def read_invocation_context(
    directory: Path, first_invocation_start: str | None = None
) -> tuple[dict[str, dict], dict[str, dict], str | None]:
    invocation_csv = only_file(directory, "output-*.csv")
    csv_by_tid: dict[str, dict] = {}
    with invocation_csv.open(newline="", errors="replace") as source:
        for row in csv.DictReader(source):
            tid = row.get("tid")
            if tid:
                csv_by_tid[tid] = row

    events: dict[str, dict] = defaultdict(dict)
    worker_logs = [
        path for name in ("worker1.log", "worker.log", "worker_worker1.log")
        for path in (directory / name, directory / "precleanup" / name)
        if path.is_file()
    ]
    log_candidates = []
    for path in worker_logs:
        first_timestamp = None
        handling_count = 0
        try:
            with path.open(errors="replace") as source:
                for line in source:
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    timestamp = entry.get("timestamp")
                    if timestamp and first_timestamp is None:
                        first_timestamp = timestamp
                    if entry.get("fields", {}).get("message") == "Handling invocation request":
                        handling_count += 1
        except OSError:
            continue
        try:
            before_invocation = (
                first_invocation_start is not None and first_timestamp is not None
                and dt.datetime.fromisoformat(first_timestamp)
                <= dt.datetime.fromisoformat(first_invocation_start)
            )
        except ValueError:
            before_invocation = False
        log_candidates.append((path, first_timestamp, handling_count, before_invocation))

    selected_log = None
    worker_start_at = None
    if log_candidates:
        # Prefer the log that actually contains this run's invocation events. If those
        # events were lost, use the closest logged startup timestamp before the first
        # invocation; callers can then mark client-side elapsed times as approximate.
        with_requests = [candidate for candidate in log_candidates if candidate[2] > 0]
        if with_requests:
            selected_log, worker_start_at, _, _ = max(with_requests, key=lambda c: c[2])
        else:
            preceding = [candidate for candidate in log_candidates if candidate[3]]
            pool = preceding or log_candidates
            selected_log, worker_start_at, _, _ = max(
                pool,
                key=lambda c: dt.datetime.fromisoformat(c[1])
                if c[1] else dt.datetime.min,
            )

    if selected_log:
        with selected_log.open(errors="replace") as source:
            for line in source:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                fields = entry.get("fields", {})
                tid = fields.get("tid")
                if not tid:
                    continue
                message = fields.get("message")
                context = events[tid]
                if message == "Handling invocation request":
                    context["received_at"] = entry.get("timestamp")
                elif message == "Enqueueing invocation":
                    context["enqueued_at"] = entry.get("timestamp")
                elif message == "Item starting to execute":
                    context["execution_start"] = entry.get("timestamp")
                    try:
                        inserted = dt.datetime.fromisoformat(fields["insert_time"])
                        removed = dt.datetime.fromisoformat(fields["remove_time"])
                        context["exact_queue_ms"] = (removed - inserted).total_seconds() * 1000
                    except (KeyError, TypeError, ValueError):
                        pass
                elif message == "Invocation complete":
                    context["completed_at"] = entry.get("timestamp")
                    context["fqdn"] = fields.get("fqdn")
                    context["worker_service_e2e_ms"] = (
                        number(fields.get("e2etime")) * 1000
                        if number(fields.get("e2etime")) is not None else None
                    )
                elif message == "Trying to cold start a new container":
                    context["container_start_begin"] = entry.get("timestamp")
                elif message == "Container cold start completed":
                    context["container_start_end"] = entry.get("timestamp")

    for context in events.values():
        start, end = context.get("container_start_begin"), context.get("container_start_end")
        if start and end:
            try:
                context["container_start_ms"] = (
                    dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(start)
                ).total_seconds() * 1000
            except ValueError:
                pass

    return csv_by_tid, events, worker_start_at


def simplify_results(directory: Path) -> dict[str, list[dict]]:
    by_function: dict[str, list[dict]] = defaultdict(list)
    full_json = sorted(directory.glob("output-full-*.json"))
    if full_json:
        if len(full_json) != 1:
            raise ValueError(f"expected one output-full-*.json in {directory}, found {len(full_json)}")
        path = full_json[0]
        with path.open() as source:
            results = json.load(source)
        first_invocation_start = next(
            (item.get("invoke_start") for item in results if item.get("invoke_start")), None
        )
        csv_by_tid, events_by_tid, worker_start_at = read_invocation_context(
            directory, first_invocation_start
        )
        for result_index, item in enumerate(results):
            function = item.get("function_name")
            if not function:
                raise ValueError(f"result {result_index} in {path} has no function_name")
            worker = item.get("worker_response") or {}
            body = item.get("function_output", {}).get("body") or {}
            worker_ms = number(worker.get("duration_us"))
            execution_seconds = number(body.get("latency"))
            e2e_us = number(item.get("client_latency_us"))
            start = item.get("invoke_start")
            tid = item.get("tid", "")
            if not start:
                raise ValueError(f"result {result_index} in {path} has no invoke_start")
            csv_row = csv_by_tid.get(tid, {})
            invocation_events = events_by_tid.get(tid, {})
            invocation_timestamp = invocation_events.get("received_at") or start
            elapsed_since_worker_start_s = None
            if worker_start_at and invocation_timestamp:
                try:
                    elapsed_since_worker_start_s = (
                        dt.datetime.fromisoformat(invocation_timestamp)
                        - dt.datetime.fromisoformat(worker_start_at)
                    ).total_seconds()
                except ValueError:
                    pass
            boot_elapsed_s = None
            if worker_start_at and invocation_events.get("container_start_begin"):
                try:
                    boot_elapsed_s = (
                        dt.datetime.fromisoformat(invocation_events["container_start_begin"])
                        - dt.datetime.fromisoformat(worker_start_at)
                    ).total_seconds()
                except ValueError:
                    pass
            by_function[function].append({
                "start": start,
                "worker_elapsed_s": elapsed_since_worker_start_s,
                "boot_elapsed_s": boot_elapsed_s,
                "worker_elapsed_approx": not bool(invocation_events.get("received_at")),
                "result_index": result_index,
                "tid": tid,
                "success": bool(worker.get("success", False)),
                "cold": bool(body.get("cold", False)),
                "e2e_ms": e2e_us / 1000.0 if e2e_us is not None else None,
                "worker_ms": worker_ms / 1000.0 if worker_ms is not None else None,
                "execution_ms": execution_seconds * 1000.0 if execution_seconds is not None else None,
                "domain": csv_row.get("assigned_domain_id") or None,
                "cpu_utilization": number(worker.get("cpu_utilization")),
                "events": invocation_events,
            })
    else:
        # The load generator's CSV is emitted in trace submission order. It contains
        # the latency fields used below, so full per-invocation JSON is not required.
        _, trace_rows = read_trace(directory)
        invocation_csv = only_file(directory, "output-*.csv")
        _, events_by_tid, worker_start_at = read_invocation_context(directory)
        rows_by_function: dict[str, list[dict[str, str]]] = defaultdict(list)
        with invocation_csv.open(newline="", errors="replace") as source:
            for row in csv.DictReader(source):
                rows_by_function[row.get("function_name", "")].append(row)
        trace_indices: dict[str, list[int]] = defaultdict(list)
        for result_index, row in enumerate(trace_rows):
            trace_indices[row["func_name"]].append(result_index)
        for function, indices in trace_indices.items():
            rows = rows_by_function.get(function, [])
            if len(rows) != len(indices):
                raise ValueError(
                    f"{function}: copied trace has {len(indices)} calls; "
                    f"invocation CSV has {len(rows)} (full JSON is unavailable)"
                )
            for result_index, csv_row in zip(indices, rows):
                tid = csv_row.get("tid", "")
                invocation_events = events_by_tid.get(tid, {})
                invocation_timestamp = invocation_events.get("received_at")
                elapsed_since_worker_start_s = None
                if worker_start_at and invocation_timestamp:
                    try:
                        elapsed_since_worker_start_s = (
                            dt.datetime.fromisoformat(invocation_timestamp)
                            - dt.datetime.fromisoformat(worker_start_at)
                        ).total_seconds()
                    except ValueError:
                        pass
                boot_elapsed_s = None
                if worker_start_at and invocation_events.get("container_start_begin"):
                    try:
                        boot_elapsed_s = (
                            dt.datetime.fromisoformat(invocation_events["container_start_begin"])
                            - dt.datetime.fromisoformat(worker_start_at)
                        ).total_seconds()
                    except ValueError:
                        pass
                e2e_us = number(csv_row.get("e2e_duration_us"))
                worker_us = number(csv_row.get("worker_duration_us"))
                execution_seconds = number(csv_row.get("code_duration_sec"))
                by_function[function].append({
                    "start": "",
                    "worker_elapsed_s": elapsed_since_worker_start_s,
                    "boot_elapsed_s": boot_elapsed_s,
                    "worker_elapsed_approx": not bool(invocation_events.get("received_at")),
                    "result_index": result_index,
                    "tid": tid,
                    "success": csv_row.get("success", "").lower() == "true",
                    "cold": csv_row.get("was_cold", "").lower() == "true",
                    "e2e_ms": e2e_us / 1000.0 if e2e_us is not None else None,
                    "worker_ms": worker_us / 1000.0 if worker_us is not None else None,
                    "execution_ms": execution_seconds * 1000.0 if execution_seconds is not None else None,
                    "domain": csv_row.get("assigned_domain_id") or None,
                    "cpu_utilization": number(csv_row.get("cpu_utilization")),
                    "events": invocation_events,
                })
    for rows in by_function.values():
        rows.sort(key=lambda row: (row["start"], row["result_index"]))
    return by_function


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def pair_runs(first_dir: Path, second_dir: Path) -> tuple[list[dict], str, str]:
    first_dir = first_dir.expanduser().resolve()
    second_dir = second_dir.expanduser().resolve()
    trace_a, rows_a = read_trace(first_dir)
    trace_b, rows_b = read_trace(second_dir)
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    if digest(trace_a) != digest(trace_b):
        raise ValueError("the result directories do not contain identical trace inputs")

    results_a = simplify_results(first_dir)
    results_b = simplify_results(second_dir)
    trace_indices: dict[str, list[int]] = defaultdict(list)
    for trace_index, row in enumerate(rows_a):
        trace_indices[row["func_name"]].append(trace_index)

    paired: list[dict | None] = [None] * len(rows_a)
    for function, indices in trace_indices.items():
        a_rows = results_a.get(function, [])
        b_rows = results_b.get(function, [])
        if len(a_rows) != len(indices) or len(b_rows) != len(indices):
            raise ValueError(
                f"{function}: trace has {len(indices)} calls; "
                f"results have {len(a_rows)} and {len(b_rows)}"
            )
        a_e2e = [row["e2e_ms"] for row in a_rows if row["success"] and row["e2e_ms"] is not None]
        b_e2e = [row["e2e_ms"] for row in b_rows if row["success"] and row["e2e_ms"] is not None]
        ref_p95, ref_p99 = percentile(a_e2e, 0.95), percentile(a_e2e, 0.99)
        new_p95, new_p99 = percentile(b_e2e, 0.95), percentile(b_e2e, 0.99)
        for occurrence, trace_index in enumerate(indices):
            a, b = a_rows[occurrence], b_rows[occurrence]
            paired[trace_index] = {
                "trace_index": trace_index,
                "function": function,
                "occurrence": occurrence + 1,
                "arrival_ms": number(rows_a[trace_index]["invoke_time_ms"]),
                "a": a,
                "b": b,
                "reference_p95_ms": ref_p95,
                "reference_p99_ms": ref_p99,
                "candidate_p95_ms": new_p95,
                "candidate_p99_ms": new_p99,
                "p95_regressed": ref_p95 is not None and new_p95 is not None and new_p95 > ref_p95,
                "p99_regressed": ref_p99 is not None and new_p99 is not None and new_p99 > ref_p99,
            }
    if any(row is None for row in paired):
        raise ValueError("could not pair every trace invocation")
    return paired, first_dir.name, second_dir.name


def make_html(paired: list[dict], first_label: str, second_label: str) -> str:
    payload = json.dumps(paired, separators=(",", ":")).replace("<", "\\u003c")
    summary = []
    by_function: dict[str, list[dict]] = defaultdict(list)
    for call in paired:
        by_function[call["function"]].append(call)
    for function, calls in sorted(by_function.items()):
        a_values = [call["a"]["e2e_ms"] for call in calls
                    if call["a"]["success"] and call["a"]["e2e_ms"] is not None]
        b_values = [call["b"]["e2e_ms"] for call in calls
                    if call["b"]["success"] and call["b"]["e2e_ms"] is not None]
        a_p95, a_p99 = percentile(a_values, .95), percentile(a_values, .99)
        b_p95, b_p99 = percentile(b_values, .95), percentile(b_values, .99)
        summary.append({
            "function": function,
            "count_a": len(a_values),
            "count_b": len(b_values),
            "cold_a": sum(call["a"]["cold"] for call in calls),
            "cold_b": sum(call["b"]["cold"] for call in calls),
            "p95_a": a_p95,
            "p95_b": b_p95,
            "p99_a": a_p99,
            "p99_b": b_p99,
            "p95_regressed": a_p95 is not None and b_p95 is not None and b_p95 > a_p95,
            "p99_regressed": a_p99 is not None and b_p99 is not None and b_p99 > a_p99,
        })
    summary.sort(key=lambda row: (
        max(
            (row["p99_b"] / row["p99_a"] - 1) if row["p99_a"] else 0,
            (row["p95_b"] / row["p95_a"] - 1) if row["p95_a"] else 0,
        ),
        row["function"],
    ), reverse=True)
    summary_payload = json.dumps(summary, separators=(",", ":")).replace("<", "\\u003c")
    summary_rows = []
    for row in summary:
        p95_delta = (
            (row["p95_b"] / row["p95_a"] - 1) * 100
            if row["p95_a"] else None
        )
        p99_delta = (
            (row["p99_b"] / row["p99_a"] - 1) * 100
            if row["p99_a"] else None
        )
        delta_text = lambda value: "n/a" if value is None else f"{value:+.1f}%"
        summary_rows.append(
            f'<tr><td><button class="jump" data-function="{html.escape(row["function"], quote=True)}">'
            f'{html.escape(row["function"])}</button></td>'
            f'<td>{row["count_a"]}/{row["count_b"]}</td>'
            f'<td>{row["cold_a"]}/{row["cold_b"]}</td>'
            f'<td>{row["p95_a"]:.3f}</td><td>{row["p95_b"]:.3f}</td>'
            f'<td class="{"bad" if row["p95_regressed"] else ""}">{delta_text(p95_delta)}</td>'
            f'<td>{row["p99_a"]:.3f}</td><td>{row["p99_b"]:.3f}</td>'
            f'<td class="{"bad" if row["p99_regressed"] else ""}">{delta_text(p99_delta)}</td></tr>'
        )
    summary_html = "\n".join(summary_rows)
    default_function = summary[0]["function"] if summary else ""
    first_label = html.escape(first_label)
    second_label = html.escape(second_label)
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TraceCmp: {first_label} vs {second_label}</title>
<style>
body {{ font: 14px system-ui,sans-serif; margin: 24px; color: #172033; }}
h1 {{ margin-bottom: 6px; }}
.muted {{ color: #586579; }}
.controls {{ display:flex; gap:20px; align-items:center; flex-wrap:wrap; margin:18px 0; }}
select {{ font:inherit; padding:5px 8px; }}
table {{ border-collapse:collapse; margin:12px 0 20px; font-variant-numeric:tabular-nums; }}
th,td {{ border-bottom:1px solid #e2e8f0; padding:5px 9px; text-align:right; }}
th:first-child,td:first-child {{ text-align:left; }}
.bad {{ color:#b91c1c; font-weight:700; }}
.jump {{ border:0; padding:0; color:#1d4ed8; background:transparent; text-decoration:underline; cursor:pointer; font:inherit; }}
.legend {{ display:flex; gap:18px; flex-wrap:wrap; margin:12px 0; }}
.swatch {{ display:inline-block; width:13px; height:13px; margin-right:5px; vertical-align:-2px; }}
#viewport {{ height:70vh; overflow:auto; border:1px solid #cbd5e1; background:white; }}
canvas {{ display:block; }}
#queueTimeline {{ border:1px solid #cbd5e1; background:white; }}
#coldTimeline {{ border:1px solid #cbd5e1; background:white; }}
#detail {{ min-height:5em; padding:10px; margin-top:12px; background:#f1f5f9; white-space:pre-wrap; }}
</style></head><body>
<h1>Per-invocation latency waterfall</h1>
<div class="muted">A: <b>{first_label}</b> &nbsp; B: <b>{second_label}</b></div>
<p class="muted">Calls are paired by trace row: function name and occurrence order within that function. Each pair shows A and B from the same trace request. Hover a pair for its latency changes.</p>
<p class="muted">Bars split end-to-end latency into time outside the worker-to-container call, container-call overhead, and function execution. The outside-call residual includes worker queueing, cold container startup, other worker work, and client/network time; it is not all client time. The first run has no retained worker events, so logged full-worker, queue, and startup timings are available only where logs exist.</p>
<h2>Tail regression scan</h2>
<p class="muted">Percentiles use successful cold and warm invocations. Click a function to inspect it. Red deltas mean the new run's percentile is higher.</p>
<table><thead><tr><th>Function</th><th>Calls A/B</th><th>Cold A/B</th><th>p95 A</th><th>p95 B</th><th>p95 Δ</th><th>p99 A</th><th>p99 B</th><th>p99 Δ</th></tr></thead><tbody>{summary_html}</tbody></table>
<div class="controls">
<label>Function <select id="function"></select></label>
<label>Show <select id="focus"><option value="all">All invocations</option><option value="slower">Slower than paired reference</option><option value="ref95">Above reference p95</option><option value="ref99">Above reference p99</option><option value="new95">At/above candidate p95</option><option value="new99">At/above candidate p99</option></select></label>
<span id="counts"></span></div>
<div class="legend">
<span><i class="swatch" style="background:#93c5fd"></i>Outside worker-to-container call (E2E − call)</span>
<span><i class="swatch" style="background:#fbbf24"></i>Container-call overhead (call − execution)</span>
<span><i class="swatch" style="background:#2563eb"></i>Function execution</span>
<span>A bar is above its paired B bar.</span>
</div>
<h2>Dispatcher queue wait over run time</h2>
<p class="muted">Each dot is one paired invocation with an exact worker-log insert-to-remove queue duration, plotted at request arrival time since worker start. Select a function and focus above to filter points. The vertical scale is clipped at the 99.5th percentile for readability; hover a dot for its trace row and exact wait.</p>
<div class="legend"><span><i class="swatch" style="background:#2563eb"></i>A queue wait</span><span><i class="swatch" style="background:#dc2626"></i>B queue wait</span></div>
<canvas id="queueTimeline" width="1260" height="300"></canvas>
<h2>Cold invocations and container boots over run time</h2>
<p class="muted">Cumulative paired invocation outcomes (dashed) use the load generator's <code>was_cold</code> field at request arrival. Solid lines count worker-log cold-boot attempts at their actual boot-start timestamp. Select a function and focus above to filter.</p>
<div class="legend"><span><i class="swatch" style="background:#2563eb"></i>A boot attempts</span><span><i class="swatch" style="background:#93c5fd"></i>A cold invocations</span><span><i class="swatch" style="background:#dc2626"></i>B boot attempts</span><span><i class="swatch" style="background:#fca5a5"></i>B cold invocations</span></div>
<canvas id="coldTimeline" width="1260" height="300"></canvas>
<div id="viewport"><canvas id="chart"></canvas></div>
<div id="detail" class="muted">Hover a row pair to inspect the invocation.</div>
<script>
const calls={payload};
const summaries={summary_payload};
const labels={{a:{json.dumps(first_label)},b:{json.dumps(second_label)}}};
const menu=document.getElementById('function');
const focus=document.getElementById('focus');
for(const row of summaries){{const o=document.createElement('option');o.value=row.function;o.textContent=row.function+'  [p95 '+(row.p95_regressed?'↑':'=')+', p99 '+(row.p99_regressed?'↑':'=')+']';menu.appendChild(o)}}
menu.value={json.dumps(default_function)};
document.querySelectorAll('.jump').forEach(button=>button.addEventListener('click',()=>{{menu.value=button.dataset.function;draw()}}));
const canvas=document.getElementById('chart'),ctx=canvas.getContext('2d');
const queueCanvas=document.getElementById('queueTimeline'),queueCtx=queueCanvas.getContext('2d');
const coldCanvas=document.getElementById('coldTimeline'),coldCtx=coldCanvas.getContext('2d');
const detail=document.getElementById('detail'),counts=document.getElementById('counts');
const left=190,plotWidth=980,right=1210,top=38,rowHeight=22;
let visible=[];
function matches(call){{
  const a=call.a.e2e_ms,b=call.b.e2e_ms;
  if(a===null||b===null)return focus.value==='all';
  if(focus.value==='slower')return b>a;
  if(focus.value==='ref95')return b>a&&call.p95_regressed&&b>=call.reference_p95_ms;
  if(focus.value==='ref99')return b>a&&call.p99_regressed&&b>=call.reference_p99_ms;
  if(focus.value==='new95')return b>a&&call.candidate_p95_ms!==null&&b>=call.candidate_p95_ms;
  if(focus.value==='new99')return b>a&&call.candidate_p99_ms!==null&&b>=call.candidate_p99_ms;
  return true;
}}
function phase(c){{
  if(!c||c.e2e_ms===null||c.worker_ms===null||c.execution_ms===null)return null;
  return {{client:c.e2e_ms-c.worker_ms,worker:c.worker_ms-c.execution_ms,execution:c.execution_ms}};
}}
function draw(){{
  const f=menu.value;visible=calls.filter(x=>x.function===f&&matches(x));
  drawQueueTimeline(visible);
  drawColdTimeline(visible);
  const maxValue=Math.max(1,...visible.flatMap(x=>[x.a.e2e_ms||0,x.b.e2e_ms||0]))*1.08;
  const height=top+visible.length*rowHeight+32;
  canvas.width=1260;canvas.height=height;canvas.style.width='1260px';canvas.style.height=height+'px';
  ctx.clearRect(0,0,canvas.width,canvas.height);ctx.font='11px system-ui,sans-serif';
  for(let t=0;t<=maxValue;t+=Math.max(1,Math.ceil(maxValue/8))){{
    const x=left+(t/maxValue)*plotWidth;ctx.strokeStyle='#e2e8f0';ctx.beginPath();ctx.moveTo(x,top-8);ctx.lineTo(x,height-20);ctx.stroke();
    ctx.fillStyle='#475569';ctx.fillText(t+' ms',x-10,top-15);
  }}
  visible.forEach((call,i)=>{{
    const y=top+i*rowHeight;
    if(i%2===0){{ctx.fillStyle='#f8fafc';ctx.fillRect(0,y-2,canvas.width,rowHeight)}}
    if(call.p99_regressed&&call.b.e2e_ms>=call.reference_p99_ms&&call.b.e2e_ms>call.a.e2e_ms){{ctx.fillStyle='#fee2e2';ctx.fillRect(0,y-2,5,rowHeight)}}
    else if(call.p95_regressed&&call.b.e2e_ms>=call.reference_p95_ms&&call.b.e2e_ms>call.a.e2e_ms){{ctx.fillStyle='#ffedd5';ctx.fillRect(0,y-2,5,rowHeight)}}
    ctx.fillStyle='#334155';ctx.fillText('#'+call.trace_index+'  '+Number(call.arrival_ms).toFixed(0)+' ms',8,y+8);
    for(const [key,offset,label] of [['a',0,'A'],['b',9,'B']]){{
      const c=call[key],p=phase(c),barY=y+offset;
      ctx.fillStyle='#64748b';ctx.fillText(label,155,barY+7);
      if(!p){{ctx.fillStyle='#b91c1c';ctx.fillText('no timing data',left,barY+7);continue}}
      let x=left;const colors=['#93c5fd','#fbbf24','#2563eb'];
      for(const [j,v] of [p.client,p.worker,p.execution].entries()){{
        const w=Math.max(0,v)/maxValue*plotWidth;ctx.fillStyle=colors[j];ctx.fillRect(x,barY,w,7);x+=w;
      }}
    }}
    const a=call.a.e2e_ms,b=call.b.e2e_ms;
    const delta=(a===null||b===null)?'n/a':((b-a)>=0?'+':'')+(b-a).toFixed(2)+' ms';
    ctx.fillStyle='#334155';ctx.fillText('Δ E2E '+delta,right,y+11);
  }});
  counts.textContent=visible.length+' paired invocations shown; x-axis is latency from request start (ms).';
}}
let queuePoints=[];
function drawQueueTimeline(rows){{
  const left=70,right=1230,top=22,bottom=258,width=right-left,height=bottom-top;
  const valid=[];
  for(const call of rows){{
    for(const key of ['a','b']){{
      const c=call[key],q=c.events.exact_queue_ms,t=c.worker_elapsed_s;
      if(q!==null&&q!==undefined&&t!==null&&t!==undefined&&Number.isFinite(Number(q))&&Number.isFinite(Number(t)))valid.push({{x:Number(t),y:Number(q),key,call}});
    }}
  }}
  const maxX=Math.max(1,...valid.map(p=>p.x));
  const maxY=Math.max(1,percentile(valid.map(p=>p.y),.995)||1);
  queueCanvas.width=1260;queueCanvas.height=300;queueCanvas.style.width='1260px';queueCanvas.style.height='300px';
  queueCtx.clearRect(0,0,1260,300);queueCtx.font='11px system-ui,sans-serif';
  for(let i=0;i<=5;i++){{
    const x=left+width*i/5;queueCtx.strokeStyle='#e2e8f0';queueCtx.beginPath();queueCtx.moveTo(x,top);queueCtx.lineTo(x,bottom);queueCtx.stroke();
    queueCtx.fillStyle='#475569';queueCtx.fillText((maxX*i/5).toFixed(0)+' s',x-10,bottom+18);
  }}
  for(let i=0;i<=4;i++){{
    const y=bottom-height*i/4;queueCtx.strokeStyle='#e2e8f0';queueCtx.beginPath();queueCtx.moveTo(left,y);queueCtx.lineTo(right,y);queueCtx.stroke();
    queueCtx.fillStyle='#475569';queueCtx.fillText((maxY*i/4).toFixed(0)+' ms',8,y+4);
  }}
  queueCtx.save();queueCtx.beginPath();queueCtx.rect(left,top,width,height);queueCtx.clip();
  queuePoints=valid.map(p=>({{...p,px:left+Math.max(0,p.x)/maxX*width,py:bottom-Math.min(maxY,Math.max(0,p.y))/maxY*height}}));
  for(const p of queuePoints){{queueCtx.globalAlpha=.42;queueCtx.fillStyle=p.key==='a'?'#2563eb':'#dc2626';queueCtx.beginPath();queueCtx.arc(p.px,p.py,2,0,Math.PI*2);queueCtx.fill();}}
  queueCtx.restore();queueCtx.globalAlpha=1;
  queueCtx.fillStyle='#334155';queueCtx.fillText('Exact queue samples: '+valid.length+'; points above '+maxY.toFixed(0)+' ms are clipped',left,289);
}}
function drawColdTimeline(rows){{
  const left=70,right=1230,top=22,bottom=258,width=right-left,height=bottom-top,binSeconds=15;
  const series={{aBoot:[],bBoot:[],aCold:[],bCold:[]}};
  let maxX=1;
  for(const call of rows){{
    for(const key of ['a','b']){{
      const c=call[key],t=c.worker_elapsed_s,bootT=c.boot_elapsed_s;
      if(t===null||t===undefined||!Number.isFinite(Number(t)))continue;
      maxX=Math.max(maxX,Number(t));
      const bin=Math.floor(Number(t)/binSeconds);
      if(c.cold)series[key+'Cold'][bin]=(series[key+'Cold'][bin]||0)+1;
      if(bootT!==null&&bootT!==undefined&&Number.isFinite(Number(bootT))){{
        maxX=Math.max(maxX,Number(bootT));const bootBin=Math.floor(Number(bootT)/binSeconds);
        series[key+'Boot'][bootBin]=(series[key+'Boot'][bootBin]||0)+1;
      }}
    }}
  }}
  coldCanvas.width=1260;coldCanvas.height=300;coldCanvas.style.width='1260px';coldCanvas.style.height='300px';coldCtx.clearRect(0,0,1260,300);coldCtx.font='11px system-ui,sans-serif';
  const bins=Math.ceil(maxX/binSeconds),maxCount=Math.max(1,...Object.values(series).flatMap(a=>{{let sum=0;return Array.from({{length:bins}},(_,i)=>sum+=a[i]||0)}}));
  for(let i=0;i<=5;i++){{const x=left+width*i/5;coldCtx.strokeStyle='#e2e8f0';coldCtx.beginPath();coldCtx.moveTo(x,top);coldCtx.lineTo(x,bottom);coldCtx.stroke();coldCtx.fillStyle='#475569';coldCtx.fillText((maxX*i/5).toFixed(0)+' s',x-10,bottom+18)}}
  for(let i=0;i<=4;i++){{const y=bottom-height*i/4;coldCtx.strokeStyle='#e2e8f0';coldCtx.beginPath();coldCtx.moveTo(left,y);coldCtx.lineTo(right,y);coldCtx.stroke();coldCtx.fillStyle='#475569';coldCtx.fillText((maxCount*i/4).toFixed(0),20,y+4)}}
  const colors={{aBoot:'#2563eb',bBoot:'#dc2626',aCold:'#93c5fd',bCold:'#fca5a5'}};
  for(const [name,counts] of Object.entries(series)){{
    let cumulative=0;coldCtx.beginPath();coldCtx.strokeStyle=colors[name];coldCtx.lineWidth=name.endsWith('Boot')?2.5:2;coldCtx.setLineDash(name.endsWith('Cold')?[6,4]:[]);
    for(let i=0;i<bins;i++){{cumulative+=counts[i]||0;const x=left+width*((i+.5)*binSeconds)/maxX,y=bottom-height*cumulative/maxCount;if(i===0)coldCtx.moveTo(x,y);else coldCtx.lineTo(x,y)}}
    coldCtx.stroke();coldCtx.setLineDash([]);
  }}
  coldCtx.fillStyle='#334155';coldCtx.fillText('15-second bins; final counts A/B: boots '+series.aBoot.reduce((a,b)=>a+(b||0),0)+'/'+series.bBoot.reduce((a,b)=>a+(b||0),0)+', cold outcomes '+series.aCold.reduce((a,b)=>a+(b||0),0)+'/'+series.bCold.reduce((a,b)=>a+(b||0),0),left,289);
}}
function n(v){{return v===null||v===undefined||!Number.isFinite(Number(v))?'n/a':Number(v).toFixed(3)+' ms'}}
function pct(a,b){{return a===null||a===undefined||b===null||b===undefined||!Number.isFinite(Number(a))||!Number.isFinite(Number(b))||Number(a)===0?'n/a':((b/a-1)*100>=0?'+':'')+((b/a-1)*100).toFixed(2)+'%'}}
function delta(a,b){{return a===null||a===undefined||b===null||b===undefined||!Number.isFinite(Number(a))||!Number.isFinite(Number(b))?'n/a':n(b-a)}}
function inspect(call){{
  if(!call)return;
  const elapsed=(c)=>c.worker_elapsed_s===null||c.worker_elapsed_s===undefined?'n/a':(c.worker_elapsed_approx?'~':'')+Number(c.worker_elapsed_s).toFixed(3)+' s';
  const nearby=calls.slice(Math.max(0,call.trace_index-3),Math.min(calls.length,call.trace_index+4))
    .filter(x=>x.trace_index!==call.trace_index)
    .map(x=>`#${{x.trace_index}} ${{x.function}} ΔE2E=${{delta(x.a.e2e_ms,x.b.e2e_ms)}} cold=${{x.a.cold?'A':''}}${{x.b.cold?'B':''}}`);
  const queueA=call.a.events.exact_queue_ms,queueB=call.b.events.exact_queue_ms;
  const serviceA=call.a.events.worker_service_e2e_ms,serviceB=call.b.events.worker_service_e2e_ms;
  const startupA=call.a.events.container_start_ms,startupB=call.b.events.container_start_ms;
  const rows=[`Trace row #${{call.trace_index}}, ${{call.function}}, occurrence ${{call.occurrence}}`,
    `Scheduled arrival: ${{call.arrival_ms}} ms`,
    `Since worker start (A/B): ${{elapsed(call.a)}} / ${{elapsed(call.b)}}; ~ means client invoke_start was used because this invocation had no matching worker log event`,
    `${{labels.a}}: cold=${{call.a.cold}}, success=${{call.a.success}}, domain=${{call.a.domain||'n/a'}}, CPU=${{call.a.cpu_utilization??'n/a'}}%, E2E=${{n(call.a.e2e_ms)}}, worker→container call=${{n(call.a.worker_ms)}}, call overhead=${{n(call.a.worker_ms-call.a.execution_ms)}}, execution=${{n(call.a.execution_ms)}}, logged worker E2E=${{n(serviceA)}}, queue=${{n(queueA)}}, container startup=${{n(startupA)}}`,
    `${{labels.b}}: cold=${{call.b.cold}}, success=${{call.b.success}}, domain=${{call.b.domain||'n/a'}}, CPU=${{call.b.cpu_utilization??'n/a'}}%, E2E=${{n(call.b.e2e_ms)}}, worker→container call=${{n(call.b.worker_ms)}}, call overhead=${{n(call.b.worker_ms-call.b.execution_ms)}}, execution=${{n(call.b.execution_ms)}}, logged worker E2E=${{n(serviceB)}}, queue=${{n(queueB)}}, container startup=${{n(startupB)}}`,
    `Δ B−A: E2E=${{delta(call.a.e2e_ms,call.b.e2e_ms)}} (${{pct(call.a.e2e_ms,call.b.e2e_ms)}}); worker→container call=${{delta(call.a.worker_ms,call.b.worker_ms)}}; call overhead=${{delta(call.a.worker_ms-call.a.execution_ms,call.b.worker_ms-call.b.execution_ms)}}; execution=${{delta(call.a.execution_ms,call.b.execution_ms)}} (${{pct(call.a.execution_ms,call.b.execution_ms)}})`,
    `Function thresholds: reference p95/p99=${{n(call.reference_p95_ms)}}/${{n(call.reference_p99_ms)}}; candidate p95/p99=${{n(call.candidate_p95_ms)}}/${{n(call.candidate_p99_ms)}}`,
    `Tail flags: above reference p95=${{call.b.e2e_ms>=call.reference_p95_ms}}, above reference p99=${{call.b.e2e_ms>=call.reference_p99_ms}}`,
    `Nearby trace requests (±3):`,...nearby];
  detail.textContent=rows.join('\\n');
}}
menu.addEventListener('change',draw);focus.addEventListener('change',draw);draw();
canvas.addEventListener('mousemove',event=>{{const rect=canvas.getBoundingClientRect();const y=(event.clientY-rect.top)*(canvas.height/rect.height);const i=Math.floor((y-top)/rowHeight);inspect(visible[i])}});
canvas.addEventListener('mouseleave',()=>{{detail.textContent='Hover a row pair to inspect the invocation.'}});
queueCanvas.addEventListener('mousemove',event=>{{
  const rect=queueCanvas.getBoundingClientRect();const x=(event.clientX-rect.left)*queueCanvas.width/rect.width;const y=(event.clientY-rect.top)*queueCanvas.height/rect.height;
  let best=null,bestD=64;for(const p of queuePoints){{const d=(p.px-x)**2+(p.py-y)**2;if(d<bestD){{best=p;bestD=d}}}}
  if(best){{detail.textContent=`Trace row #${{best.call.trace_index}} ${{best.call.function}}; ${{labels[best.key]}} queue wait=${{best.y.toFixed(3)}} ms at ${{best.x.toFixed(3)}} s since worker start; paired E2E A/B=${{n(best.call.a.e2e_ms)}} / ${{n(best.call.b.e2e_ms)}}`}}
}});
queueCanvas.addEventListener('mouseleave',()=>{{detail.textContent='Hover a row pair or queue point to inspect the invocation.'}});
</script></body></html>'''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path, help="reference result directory")
    parser.add_argument("second", type=Path, help="comparison result directory")
    parser.add_argument("--output", type=Path, help="HTML output path (default: second/tracecmp.html)")
    args = parser.parse_args()
    try:
        paired, first_label, second_label = pair_runs(args.first, args.second)
    except (FileNotFoundError, ValueError, KeyError, json.JSONDecodeError) as error:
        parser.error(str(error))
    output = (args.output or (args.second / "tracecmp.html")).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(make_html(paired, first_label, second_label))
    print(f"Trace comparison: {output} ({len(paired)} paired invocations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
