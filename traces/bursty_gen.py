#!/usr/bin/env python3
"""Create bursty traces by splicing timed slices or bursting selected functions.

In generated names, a trailing ``a`` on a source label means the burst covers
the entire function class (for example, ``64a``). Per-function burst outputs
omit ``a`` and name the specific function, such as ``hello-1``.

Example:
  python3 bursty_gen.py --segment hzga-16:120 --segment hzga-64:60 \
      --segment hzga-16:120 --output bursty-hzga.csv

Trace arguments may be CSV paths or filename stems in this directory. Each
segment starts at the beginning of its source trace; events are clipped to its
requested duration and shifted to the segment's position in the output.
"""

import argparse
import csv
import math
from pathlib import Path


TRACE_DIR = Path(__file__).resolve().parent


def parse_segment(value):
    try:
        trace, seconds_text = value.rsplit(":", 1)
        seconds = float(seconds_text)
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError("segment must be TRACE:SECONDS")
    if not trace or seconds <= 0:
        raise argparse.ArgumentTypeError("segment trace and positive duration are required")
    return trace, seconds


def resolve_trace(value):
    path = Path(value)
    if not path.is_absolute() and not path.exists():
        path = TRACE_DIR / path
    if path.suffix.lower() != ".csv":
        path = path.with_suffix(".csv")
    if not path.is_file():
        raise FileNotFoundError(f"trace CSV not found: {path}")
    metadata_path = path.with_name(path.stem + "-metadata.csv")
    if not metadata_path.is_file():
        raise FileNotFoundError(f"matching metadata CSV not found: {metadata_path}")
    return path, metadata_path


def trace_label(value):
    """Shorten an Hzga source name for the generated bursty filename."""
    path = Path(value)
    stem = path.stem
    if stem.startswith("hzga-"):
        stem = stem[len("hzga-"):]
    # The 64-function source represents the all-functions workload.
    if stem == "64" or stem.startswith("64-"):
        return "64a"
    return stem.split("-")[0]


def read_csv(path, required=("func_name", "invoke_time_ms")):
    with path.open(newline="") as source:
        reader = csv.DictReader(source)
        if not reader.fieldnames or not set(required).issubset(reader.fieldnames):
            raise ValueError(f"{path} must contain {', '.join(required)} columns")
        return reader.fieldnames, list(reader)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--segment", action="append", type=parse_segment, metavar="TRACE:SECONDS",
        help="legacy whole-trace segment mode; repeat in order",
    )
    parser.add_argument("--base", help="baseline trace for a selected-class burst")
    parser.add_argument("--burst", help="trace supplying burst events")
    parser.add_argument("--burst-seconds", type=float, help="burst duration, centered in the baseline trace")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--function", dest="burst_selection", metavar="NAME",
        help="burst only this exact function name",
    )
    selection.add_argument(
        "--function-class", dest="burst_selection",
        choices=("hello", "gzip_compression", "503.graph-bfs", "pyaes"),
        help="burst all copies in this function class",
    )
    selection.add_argument(
        "--all-classes", dest="burst_selection", action="store_const", const="all-classes",
        help="write one class-wide burst trace for each function class (legacy behavior)",
    )
    selection.add_argument(
        "--all-functions", dest="burst_selection", action="store_const", const="all-functions",
        help="write one single-function burst trace per class (the default)",
    )
    parser.set_defaults(burst_selection="all-functions")
    parser.add_argument("--output-dir", type=Path, default=TRACE_DIR, help="directory for generated files")
    parser.add_argument(
        "--output", type=Path,
        help="output trace CSV (default: TRACEDURATIONph-LABELS.csv in this directory)",
    )
    parser.add_argument(
        "--metadata-output", type=Path,
        help="output metadata CSV (default: OUTPUT stem plus -metadata.csv)",
    )
    args = parser.parse_args()

    burst_mode = args.base is not None or args.burst is not None or args.burst_seconds is not None
    if burst_mode:
        if args.segment or not args.base or not args.burst or not args.burst_seconds:
            parser.error("burst mode requires --base, --burst, and positive --burst-seconds, without --segment")
        if args.burst_seconds <= 0 or not math.isfinite(args.burst_seconds):
            parser.error("--burst-seconds must be finite and positive")
        generate_class_bursts(args)
        return
    if not args.segment:
        parser.error("provide --segment entries or burst-mode arguments")
    if args.burst_selection != "all-functions":
        parser.error("--all-classes and --function-class require --base/--burst burst mode")

    output_path = args.output or args.output_dir / (
        f"{len(args.segment)}ph-" + "-".join(trace_label(name) for name, _ in args.segment) + ".csv"
    )

    event_rows = []
    metadata_rows = {}
    output_offset_ms = 0
    trace_fields = None
    metadata_fields = None

    for trace_name, seconds in args.segment:
        trace_path, metadata_path = resolve_trace(trace_name)
        trace_fields, rows = read_csv(trace_path)
        meta_fields, meta_rows = read_csv(metadata_path)
        if "func_name" not in meta_fields:
            raise ValueError(f"{metadata_path} must contain a func_name column")
        if metadata_fields is None:
            metadata_fields = meta_fields
        elif metadata_fields != meta_fields:
            raise ValueError("source metadata files have different columns")
        for row in meta_rows:
            name = row["func_name"]
            if name in metadata_rows and metadata_rows[name] != row:
                raise ValueError(f"conflicting metadata for function {name!r}")
            metadata_rows[name] = row

        segment_duration_ms = round(seconds * 1000)
        for row in rows:
            source_time_ms = int(row["invoke_time_ms"])
            if 0 <= source_time_ms < segment_duration_ms:
                shifted = dict(row)
                shifted["invoke_time_ms"] = str(output_offset_ms + source_time_ms)
                event_rows.append(shifted)
        output_offset_ms += segment_duration_ms

    event_rows.sort(key=lambda row: int(row["invoke_time_ms"]))
    metadata_output = args.metadata_output or output_path.with_name(output_path.stem + "-metadata.csv")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_output.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=trace_fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(event_rows)
    with metadata_output.open("w", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=metadata_fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(metadata_rows.values())
    print(f"Wrote {len(event_rows)} invocations to {output_path}")
    print(f"Wrote metadata for {len(metadata_rows)} functions to {metadata_output}")


def is_class_function(name, function_class):
    return name == function_class or name.startswith(function_class + "-")


def write_trace(output_path, metadata_output, trace_fields, event_rows, metadata_fields, metadata_rows):
    event_rows.sort(key=lambda row: int(row["invoke_time_ms"]))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_output.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=trace_fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(event_rows)
    with metadata_output.open("w", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=metadata_fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(metadata_rows.values())
    print(f"Wrote {len(event_rows)} invocations to {output_path}")
    print(f"Wrote metadata for {len(metadata_rows)} functions to {metadata_output}")


def generate_class_bursts(args):
    base_path, base_meta_path = resolve_trace(args.base)
    burst_path, burst_meta_path = resolve_trace(args.burst)
    trace_fields, base_rows = read_csv(base_path)
    burst_fields, burst_rows = read_csv(burst_path)
    if trace_fields != burst_fields:
        raise ValueError("baseline and burst traces have different columns")
    metadata_fields, base_meta_rows = read_csv(base_meta_path, required=("func_name",))
    burst_meta_fields, burst_meta_rows = read_csv(burst_meta_path, required=("func_name",))
    if metadata_fields != burst_meta_fields or "func_name" not in metadata_fields:
        raise ValueError("baseline and burst metadata files must have matching columns including func_name")

    # A trace's final event marks its observed duration. Center the burst over
    # that span by default, so half of the baseline is visible before and after.
    total_ms = max(int(row["invoke_time_ms"]) for row in base_rows) + 1
    burst_ms = round(args.burst_seconds * 1000)
    if burst_ms > total_ms:
        raise ValueError(f"burst ({burst_ms} ms) exceeds baseline trace duration ({total_ms} ms)")
    window_start = (total_ms - burst_ms) // 2
    window_end = window_start + burst_ms
    classes = ("hello", "gzip_compression", "503.graph-bfs", "pyaes")
    if args.burst_selection in classes:
        targets = ((args.burst_selection, "class"),)
    elif args.burst_selection == "all-classes":
        targets = tuple((function_class, "class") for function_class in classes)
    elif args.burst_selection == "all-functions":
        targets = tuple((function_class + "-1", "function") for function_class in classes)
    else:
        targets = ((args.burst_selection, "function"),)

    for target, target_type in targets:
        if target_type == "function":
            known_names = {row["func_name"] for row in base_meta_rows + burst_meta_rows}
            if target not in known_names:
                raise ValueError(f"function {target!r} is not present in the source metadata")

        metadata_rows = {}
        for row in base_meta_rows + burst_meta_rows:
            name = row["func_name"]
            if name in metadata_rows and metadata_rows[name] != row:
                raise ValueError(f"conflicting metadata for function {name!r}")
            metadata_rows[name] = row

        is_target = (
            (lambda name: is_class_function(name, target))
            if target_type == "class" else (lambda name: name == target)
        )
        # Remove the target's baseline calls during the window, then insert
        # only its calls from the burst source, shifted into the centered window.
        event_rows = [
            dict(row) for row in base_rows
            if not (window_start <= int(row["invoke_time_ms"]) < window_end
                    and is_target(row["func_name"]))
        ]
        for row in burst_rows:
            source_ms = int(row["invoke_time_ms"])
            if source_ms < burst_ms and is_target(row["func_name"]):
                shifted = dict(row)
                shifted["invoke_time_ms"] = str(window_start + source_ms)
                event_rows.append(shifted)

        if args.output:
            output_path = args.output if len(targets) == 1 else args.output_dir / (
                f"{args.output.stem}-{target}{args.output.suffix or '.csv'}"
            )
        else:
            base_label = trace_label(args.base)
            burst_label = trace_label(args.burst)
            if target_type == "function":
                burst_label = burst_label.removesuffix("a")
            output_path = args.output_dir / f"bursty-{target}-{base_label}-{burst_label}.csv"
        metadata_output = output_path.with_name(output_path.stem + "-metadata.csv")
        write_trace(output_path, metadata_output, trace_fields, event_rows, metadata_fields, metadata_rows)


if __name__ == "__main__":
    main()
