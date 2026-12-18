#!/usr/bin/env python3
"""
Generate reproducible per-function bursty traces from an Ilúvatar metadata CSV
augmented with a single `gen_args` column, with repeatable CLI `--override` support.
"""

import argparse
import csv
import math
import random
import shlex
from typing import Dict, List, Tuple

STANDARD_META_COLS = [
    "func_name",
    "cold_dur_ms",
    "warm_dur_ms",
    "mem_mb",
    "image_name",
    "chosen_name",
]


def build_func_arg_parser() -> argparse.ArgumentParser:
    fp = argparse.ArgumentParser(prog="gen_args", add_help=False)
    fp.add_argument("--rps", type=float, default=None, help="Explicit mean RPS")
    fp.add_argument("--cpu-share", type=float, default=None, help="Share of --target-cores")
    fp.add_argument("--process", choices=["poisson", "mmpp", "hawkes", "batch"], default="poisson")
    # MMPP
    fp.add_argument("--ratio", type=float, default=15.0)
    fp.add_argument("--duty", type=float, default=0.10)
    fp.add_argument("--burst-ms", type=float, default=50.0)
    # Hawkes
    fp.add_argument("--branching", type=float, default=0.85)
    fp.add_argument("--decay-ms", type=float, default=15.0)
    # Batch Poisson
    fp.add_argument("--batch-mean", type=float, default=16.0)
    fp.add_argument("--jitter-us", type=float, default=100.0)
    return fp


def parse_overrides(raw_overrides: List[str]) -> Dict[str, str]:
    """Parse repeatable `func_name=flags` strings into a mapping (later entries win)."""
    overrides: Dict[str, str] = {}
    for item in raw_overrides:
        if "=" not in item:
            raise ValueError(f"Invalid --override '{item}': expected format func_name='flags'")
        fname, flags = item.split("=", 1)
        fname = fname.strip()
        if not fname:
            raise ValueError(f"Invalid --override '{item}': function name cannot be empty")
        overrides[fname] = flags.strip()
    return overrides


def generate_mmpp(
    rng: random.Random, duration_sec: float, target_rps: float, ratio: float, duty: float, burst_ms: float
) -> List[float]:
    if target_rps <= 0.0:
        return []
    beta = 1000.0 / burst_ms
    alpha = beta * (duty / (1.0 - duty))
    l_low = target_rps / (1.0 - duty + duty * ratio)
    l_high = ratio * l_low

    in_burst = rng.random() < duty
    t = 0.0
    arrivals: List[float] = []
    while t < duration_sec:
        exit_r, arr_r = (beta, l_high) if in_burst else (alpha, l_low)
        seg_end = min(duration_sec, t + rng.expovariate(exit_r))
        if arr_r > 0.0:
            cur = t
            while True:
                cur += rng.expovariate(arr_r)
                if cur >= seg_end:
                    break
                arrivals.append(cur)
        t = seg_end
        in_burst = not in_burst
    return arrivals


def generate_hawkes(
    rng: random.Random, duration_sec: float, target_rps: float, branching: float, decay_ms: float
) -> List[float]:
    if target_rps <= 0.0:
        return []
    beta = 1000.0 / decay_ms
    alpha = branching * beta
    mu = target_rps * (1.0 - branching)

    t = 0.0
    exc = 0.0
    arrivals: List[float] = []
    while t < duration_sec:
        upper = mu + alpha * exc
        if upper <= 0.0:
            break
        dt = rng.expovariate(upper)
        t_cand = t + dt
        if t_cand >= duration_sec:
            break
        exc *= math.exp(-beta * dt)
        if rng.random() * upper <= mu + alpha * exc:
            arrivals.append(t_cand)
            exc += 1.0
        t = t_cand
    return arrivals


def generate_batch_poisson(
    rng: random.Random, duration_sec: float, target_rps: float, mean_batch: float, jitter_us: float
) -> List[float]:
    if target_rps <= 0.0:
        return []
    trig_rate = target_rps / mean_batch
    jitter_sec = jitter_us / 1_000_000.0
    p = 1.0 / mean_batch

    t = 0.0
    arrivals: List[float] = []
    while True:
        t += rng.expovariate(trig_rate)
        if t >= duration_sec:
            break
        u = max(1e-12, 1.0 - rng.random())
        b = 1 + int(math.floor(math.log(u) / math.log(1.0 - p))) if p < 1.0 else 1
        for _ in range(b):
            ts = t + (rng.random() * jitter_sec if jitter_sec > 0.0 else 0.0)
            if ts < duration_sec:
                arrivals.append(ts)
    arrivals.sort()
    return arrivals


def main() -> None:
    p = argparse.ArgumentParser(description="Generate Ilúvatar traces from metadata CSV with `gen_args` column.")
    p.add_argument("--meta", required=True, help="Input metadata CSV with `gen_args` column")
    p.add_argument("--out", required=True, help="Output Ilúvatar trace CSV")
    p.add_argument("--clean-meta-out", default="", help="Optional stripped metadata CSV for iluvatar_load_gen")
    p.add_argument("--duration-sec", type=float, default=180.0)
    p.add_argument("--target-cores", type=float, default=4.0, help="Core budget for --cpu-share")
    p.add_argument("--scale", type=float, default=1.0, help="Global RPS multiplier")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument(
        "--override",
        action="append",
        default=[],
        metavar="FUNC='FLAGS'",
        help="Repeatable per-function gen_args override (e.g. --override hello='--ratio 30'). Pass '' to disable.",
    )
    args = p.parse_args()

    overrides = parse_overrides(args.override)
    seen_funcs = set()
    func_parser = build_func_arg_parser()
    records: List[Tuple[str, int]] = []
    active_rows: List[Dict[str, str]] = []

    with open(args.meta, newline="") as f:
        for idx, row in enumerate(csv.DictReader(f)):
            fname = row["func_name"].strip()
            if not fname or fname.startswith("#"):
                continue
            seen_funcs.add(fname)

            csv_flags = row.get("gen_args", "").strip()
            if fname in overrides:
                ovr = overrides[fname]
                if ovr == "":
                    continue  # Explicit empty override disables this function
                tokens = shlex.split(csv_flags) + shlex.split(ovr)
            else:
                if not csv_flags:
                    continue
                tokens = shlex.split(csv_flags)

            try:
                f_args = func_parser.parse_args(tokens)
            except SystemExit as exc:
                raise ValueError(f"Invalid gen_args for '{fname}': {' '.join(tokens)}") from exc

            warm_ms = float(row["warm_dur_ms"])
            if f_args.rps is not None:
                base_rps = f_args.rps
            elif f_args.cpu_share is not None:
                base_rps = (f_args.cpu_share * args.target_cores) / (warm_ms / 1000.0)
            else:
                continue

            rps = base_rps * args.scale
            if rps <= 0.0:
                continue

            active_rows.append(row)
            rng = random.Random(f"{args.seed}:{idx}:{fname}")

            if f_args.process == "poisson":
                ts = generate_mmpp(rng, args.duration_sec, rps, 1.0, 0.5, 50.0)
            elif f_args.process == "mmpp":
                ts = generate_mmpp(rng, args.duration_sec, rps, f_args.ratio, f_args.duty, f_args.burst_ms)
            elif f_args.process == "hawkes":
                ts = generate_hawkes(rng, args.duration_sec, rps, f_args.branching, f_args.decay_ms)
            else:
                ts = generate_batch_poisson(rng, args.duration_sec, rps, f_args.batch_mean, f_args.jitter_us)

            cores = (len(ts) / args.duration_sec) * (warm_ms / 1000.0)
            print(f"[{fname:12s}] events={len(ts):6d} | target_rps={rps:7.2f} | offered_cores={cores:5.2f} | {f_args.process}")
            records.extend((fname, int(round(t * 1000.0))) for t in ts)

    unknown = set(overrides) - seen_funcs
    if unknown:
        raise ValueError(f"--override referenced unknown function(s) not in {args.meta}: {', '.join(sorted(unknown))}")

    records.sort(key=lambda r: r[1])
    with open(args.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["func_name", "invoke_time_ms"])
        w.writerows(records)

    if args.clean_meta_out:
        with open(args.clean_meta_out, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(STANDARD_META_COLS)
            for row in active_rows:
                w.writerow([row.get(col, "").strip() for col in STANDARD_META_COLS])

    print(f"Wrote {len(records)} invocations to {args.out}")


if __name__ == "__main__":
    main()
    
