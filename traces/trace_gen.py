#!/usr/bin/env python3
"""Generate a four-class Poisson trace and a matching metadata CSV."""

import argparse
import csv
import math
import random
from pathlib import Path


TRACE_DIR = Path(__file__).resolve().parent
TRACE_CLASSES = ("hello", "gzip_compression", "503.graph-bfs", "pyaes")
# Filename initials are ordered as hello, gzip/zlib, graph-BFS, AES.
CLASS_INITIALS = ("h", "z", "g", "a")
CLASS_OPTIONS = {
    "hello": "hello",
    "gzip_compression": "gzip",
    "503.graph-bfs": "bfs",
    "pyaes": "pyaes",
}
DEFAULT_IAT_MS = {
    "hello": 358.8,
    "gzip_compression": 538.1,
    "503.graph-bfs": 1071.5,
    "pyaes": 2166.0,
}
METADATA_TEMPLATE = TRACE_DIR / "four-functions-metadata.csv"


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--functions", type=int, default=4,
        help="total unique functions, evenly divided across four classes (default: 4)",
    )
    parser.add_argument(
        "--duration-minutes", type=float, default=3.58575,
        help="trace runtime in minutes (default: observed ff-5mins-2x duration)",
    )
    for function, iat in DEFAULT_IAT_MS.items():
        option = CLASS_OPTIONS[function]
        parser.add_argument(
            f"--{option}-iat-ms", type=float, default=iat,
            help=f"mean Poisson inter-arrival time in ms (default: {iat})",
        )
    parser.add_argument(
        "--output-dir", type=Path, default=TRACE_DIR,
        help="directory for the generated trace and matching metadata",
    )
    parser.add_argument(
        "--metadata-template", type=Path, default=METADATA_TEMPLATE,
        help="source metadata containing one row for each workload class",
    )
    parser.add_argument("--seed", type=int, help="optional random seed")
    args = parser.parse_args()
    if args.functions < 4 or args.functions % 4:
        parser.error("--functions must be a multiple of four and at least 4")
    if args.duration_minutes <= 0 or not math.isfinite(args.duration_minutes):
        parser.error("--duration-minutes must be finite and positive")
    if any(
        getattr(args, f"{CLASS_OPTIONS[fn]}_iat_ms") <= 0
        or not math.isfinite(getattr(args, f"{CLASS_OPTIONS[fn]}_iat_ms"))
        for fn in TRACE_CLASSES
    ):
        parser.error("all inter-arrival times must be finite and positive")
    return args


def output_stem(args):
    rates_per_second = [
        1000.0 / getattr(args, f"{CLASS_OPTIONS[fn]}_iat_ms")
        for fn in TRACE_CLASSES
    ]
    initials = "".join(CLASS_INITIALS)
    # Encode rates in tenths of a request per second and runtime in whole minutes.
    parts = [initials, str(args.functions), *(str(round(rate * 10)) for rate in rates_per_second),
             f"{round(args.duration_minutes)}min"]
    return "-".join(parts)


def function_names(function_class, copies):
    return [function_class if i == 0 else f"{function_class}-{i}" for i in range(copies)]


def write_metadata(template_path, output_path, names_by_class):
    with template_path.open(newline="") as source:
        templates = {row["func_name"]: row for row in csv.DictReader(source)}
    if not templates:
        raise ValueError(f"metadata template is empty: {template_path}")
    missing = [fn for fn in TRACE_CLASSES if fn not in templates]
    if missing:
        raise ValueError("metadata template is missing rows for: " + ", ".join(missing))
    fields = list(next(iter(templates.values())))
    with output_path.open("w", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for function_class in TRACE_CLASSES:
            for name in names_by_class[function_class]:
                row = dict(templates[function_class])
                row["func_name"] = name
                writer.writerow(row)


def main():
    args = parse_args()
    copies_per_class = args.functions // len(TRACE_CLASSES)
    duration_ms = args.duration_minutes * 60_000
    rng = random.Random(args.seed)
    rows = []
    names_by_class = {}

    for function_class in TRACE_CLASSES:
        names = function_names(function_class, copies_per_class)
        names_by_class[function_class] = names
        mean_iat_ms = getattr(args, f"{CLASS_OPTIONS[function_class]}_iat_ms")
        for function_name in names:
            time_ms = 0.0
            while True:
                time_ms += rng.expovariate(1.0 / mean_iat_ms)
                if time_ms >= duration_ms:
                    break
                rows.append((function_name, int(round(time_ms))))

    rows.sort(key=lambda row: row[1])
    args.output_dir.mkdir(parents=True, exist_ok=True)
    stem = output_stem(args)
    trace_path = args.output_dir / f"{stem}.csv"
    metadata_path = args.output_dir / f"{stem}-metadata.csv"
    with trace_path.open("w", newline="") as target:
        writer = csv.writer(target, lineterminator="\n")
        writer.writerow(("func_name", "invoke_time_ms"))
        writer.writerows(rows)
    write_metadata(args.metadata_template, metadata_path, names_by_class)
    print(f"Wrote {len(rows)} invocations to {trace_path}")
    print(f"Wrote matching metadata to {metadata_path}")


if __name__ == "__main__":
    main()
