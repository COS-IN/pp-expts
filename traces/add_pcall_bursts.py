#!/usr/bin/env python3
"""
Sprinkle pcall burst invocations across an existing Ilúvatar trace CSV
and write a sorted output trace CSV.
"""

import argparse
import csv
import random
import re
from pathlib import Path
from typing import List, Tuple

DEFAULT_FUNCS = [
    "pcall-503.graph-bfs4",
]

FUNC_SHORT_ALIASES = {
    "pcall-503.graph-bfs4": "bfs",
    "pcall-503.graph-bfs8": "bfs8",
    "pcall-503.graph-bfs16": "bfs16",
    "pcall-503.graph-bfs32": "bfs32",
    "pcall-hello4": "hello",
    "pcall-gzip_compression4": "gzip",
    "pcall-gzip_compression8": "gzip8",
    "pcall-pyaes4": "pyaes",
    "pcall-pyaes8": "pyaes8",
}


def load_trace(path: Path) -> List[Tuple[str, int]]:
    rows: List[Tuple[str, int]] = []
    with path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if "func_name" not in (reader.fieldnames or []) or "invoke_time_ms" not in (reader.fieldnames or []):
            raise ValueError(f"{path} must have 'func_name,invoke_time_ms' header, got {reader.fieldnames}")
        for row in reader:
            rows.append((row["func_name"].strip(), int(row["invoke_time_ms"])))
    return rows


def generate_burst_times_by_gap(
    rng: random.Random,
    gap_ms: int,
    start_ms: int,
    end_ms: int,
    mode: str,
) -> List[int]:
    if gap_ms <= 0:
        raise ValueError(f"gap_ms ({gap_ms}) must be > 0")
    if end_ms <= start_ms:
        raise ValueError(f"end_ms ({end_ms}) must be > start_ms ({start_ms})")

    times: List[int] = []
    t = start_ms
    while t <= end_ms:
        if mode == "jittered":
            jitter = rng.uniform(-0.15 * gap_ms, 0.15 * gap_ms)
            jt = int(round(max(start_ms, min(end_ms, t + jitter))))
            times.append(jt)
        else:
            times.append(t)
        t += gap_ms
    return sorted(times)


def generate_burst_times_by_count(
    rng: random.Random,
    num_bursts: int,
    start_ms: int,
    end_ms: int,
    mode: str,
) -> List[int]:
    if num_bursts <= 0:
        return []
    if end_ms <= start_ms:
        raise ValueError(f"end_ms ({end_ms}) must be > start_ms ({start_ms})")

    span = end_ms - start_ms
    if mode == "even":
        if num_bursts == 1:
            return [start_ms + span // 2]
        step = span / (num_bursts - 1)
        return [int(round(start_ms + i * step)) for i in range(num_bursts)]

    if mode == "jittered":
        bucket = span / num_bursts
        times = []
        for i in range(num_bursts):
            lo = start_ms + i * bucket
            hi = start_ms + (i + 1) * bucket
            times.append(int(round(rng.uniform(lo, hi))))
        return times

    return sorted(rng.randint(start_ms, end_ms) for _ in range(num_bursts))


def default_output_path(input_path: Path, funcs: List[str], gap_label: str) -> Path:
    if len(funcs) == 1:
        f_tag = FUNC_SHORT_ALIASES.get(funcs[0], funcs[0].removeprefix("pcall-").removesuffix("4"))
    else:
        f_tag = "mix"
    m = re.search(r"(\d+-\d+)$", input_path.stem)
    trace_tag = m.group(1) if m else input_path.stem
    return input_path.with_name(f"pcall-{f_tag}-{trace_tag}-{gap_label}{input_path.suffix}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sprinkle pcall bursts across an existing Ilúvatar trace CSV."
    )
    parser.add_argument(
        "-i", "--input",
        type=Path,
        default=Path(__file__).resolve().parent / "hzga-mmpp-5-6.csv",
        help="Input trace CSV (default: traces/hzga-mmpp-5-6.csv)",
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=None,
        help="Output trace CSV (default: pcall-<func>-<trace>-<gap>.csv in same directory)",
    )
    parser.add_argument(
        "--funcs",
        type=str,
        default=",".join(DEFAULT_FUNCS),
        help="Comma-separated function names to inject (default: pcall-503.graph-bfs4)",
    )
    parser.add_argument(
        "--gap-s",
        type=float,
        default=9.0,
        help="Spacing in seconds between bursts (default: 9.0). Ignored if --num-bursts is set.",
    )
    parser.add_argument(
        "--num-bursts",
        type=int,
        default=None,
        help="Explicit number of burst events (overrides --gap-s)",
    )
    parser.add_argument(
        "--burst-size",
        type=int,
        default=1,
        help="Invocations per burst event (default: 1)",
    )
    parser.add_argument(
        "--burst-spacing-ms",
        type=int,
        default=0,
        help="Spacing in ms between invocations within a burst (default: 0)",
    )
    parser.add_argument(
        "--mode",
        choices=["even", "jittered", "random"],
        default="even",
        help="Burst timestamp placement mode (default: even)",
    )
    parser.add_argument(
        "--start-ms",
        type=int,
        default=None,
        help="Window start in ms (default: margin_ms)",
    )
    parser.add_argument(
        "--end-ms",
        type=int,
        default=None,
        help="Window end in ms (default: max(invoke_time_ms) - margin_ms)",
    )
    parser.add_argument(
        "--margin-ms",
        type=int,
        default=5000,
        help="Default start/end margin in ms when start-ms/end-ms are omitted (default: 5000)",
    )
    parser.add_argument(
        "--selection",
        choices=["round-robin", "shuffled-rr", "random"],
        default="shuffled-rr",
        help="How to assign functions from --funcs to bursts (default: shuffled-rr)",
    )
    parser.add_argument("--seed", type=int, default=42, help="PRNG seed (default: 42)")
    args = parser.parse_args()

    funcs = [f.strip() for f in args.funcs.split(",") if f.strip()]
    if not funcs:
        raise ValueError("--funcs must contain at least one function name")
    if args.burst_size < 1:
        raise ValueError("--burst-size must be >= 1")

    base_rows = load_trace(args.input)
    if not base_rows:
        raise ValueError(f"Input trace {args.input} is empty")

    max_t = max(t for _, t in base_rows)
    start_ms = args.start_ms if args.start_ms is not None else min(args.margin_ms, max_t // 4)
    end_ms = args.end_ms if args.end_ms is not None else max(start_ms + 1, max_t - args.margin_ms)

    rng = random.Random(args.seed)
    if args.num_bursts is not None:
        burst_times = generate_burst_times_by_count(rng, args.num_bursts, start_ms, end_ms, args.mode)
        gap_label = f"n{args.num_bursts}"
    else:
        gap_ms = int(round(args.gap_s * 1000))
        burst_times = generate_burst_times_by_gap(rng, gap_ms, start_ms, end_ms, args.mode)
        gap_label = str(int(args.gap_s)) if args.gap_s.is_integer() else str(args.gap_s)

    n_bursts = len(burst_times)
    if args.selection == "round-robin":
        chosen_funcs = [funcs[i % len(funcs)] for i in range(n_bursts)]
    elif args.selection == "shuffled-rr":
        pool: List[str] = []
        while len(pool) < n_bursts:
            batch = list(funcs)
            rng.shuffle(batch)
            pool.extend(batch)
        chosen_funcs = pool[:n_bursts]
    else:
        chosen_funcs = [rng.choice(funcs) for _ in range(n_bursts)]

    injected: List[Tuple[str, int]] = []
    for t_ms, fname in zip(burst_times, chosen_funcs):
        for k in range(args.burst_size):
            injected.append((fname, t_ms + k * args.burst_spacing_ms))

    combined = [(t, 0, idx, fn) for idx, (fn, t) in enumerate(base_rows)]
    combined.extend((t, 1, idx, fn) for idx, (fn, t) in enumerate(injected))
    combined.sort(key=lambda x: (x[0], x[1], x[2]))

    out_path = args.output or default_output_path(args.input, funcs, gap_label)
    with out_path.open("w", newline="\n", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["func_name", "invoke_time_ms"])
        for t, _, _, fn in combined:
            writer.writerow([fn, t])

    print(f"Input:    {args.input} ({len(base_rows)} invocations, max_t={max_t} ms)")
    print(f"Output:   {out_path} ({len(combined)} invocations, +{len(injected)} injected)")
    print(f"Bursts:   {n_bursts} bursts x {args.burst_size} calls/burst (window [{start_ms}, {end_ms}] ms, mode={args.mode})")
    for t_ms, fname in zip(burst_times, chosen_funcs):
        print(f"  t={t_ms:6d} ms  {fname} x{args.burst_size}")


if __name__ == "__main__":
    main()
