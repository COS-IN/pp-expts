#!/usr/bin/env python3
"""
Sample Ilúvatar traces directly from plaintext ECDF CSVs (iat_ms,cdf) and map
each CDF onto real function names present in the master metadata CSV
(e.g. hzga-16-meta.csv).
"""

import argparse
import csv
import math
import os
from collections import defaultdict
from pathlib import Path

import numpy as np

POOLS = {
    "hzga": ["hello", "503.graph-bfs", "pyaes", "gzip_compression"],
    "hsga": ["hello", "503.graph-bfs", "gz-md5", "pyaes"],
    "hzgi": ["hello", "503.graph-bfs", "ml_inference", "gzip_compression"],
    "hsgi": ["hello", "503.graph-bfs", "ml_inference", "gz-md5"],
    "all": ["hello", "503.graph-bfs", "ml_inference", "gz-md5", "pyaes", "gzip_compression"],
}


def load_master_meta(meta_path: Path):
    by_name = {}
    with meta_path.open(newline="") as f:
        for row in csv.DictReader(f):
            name = row["func_name"].strip()
            if name:
                by_name[name] = row
    return by_name


def load_ecdf_csv(path: Path):
    meta = {}
    xs = []
    ys = []
    with path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                body = line[1:].strip()
                if "=" in body:
                    k, v = body.split("=", 1)
                    meta[k.strip()] = v.strip()
                continue
            if line.startswith("iat_ms"):
                continue
            x_s, y_s = line.split(",")
            xs.append(float(x_s))
            ys.append(float(y_s))
    if not xs:
        raise ValueError(f"Empty ECDF file: {path}")
    return np.array(xs, dtype=np.float64), np.array(ys, dtype=np.float64), meta


def sample_ecdf_arrivals(xs, ys, mean_iat_ms, duration_ms, scale, rng):
    a = float(ys[0])
    b = float(ys[-1])
    scaled_mean = max(1e-6, mean_iat_ms * scale)
    expected = max(1, math.ceil(duration_ms / scaled_mean * 1.1))
    u = (b - a) * rng.random(expected) + a
    iats = np.interp(u, ys, xs) * scale
    times = np.cumsum(iats).tolist()
    cur = float(times[-1])
    while cur < duration_ms:
        pt = float(np.interp((b - a) * rng.random() + a, ys, xs)) * scale
        if pt <= 0.0:
            continue
        cur += pt
        times.append(cur)
    return [int(round(t)) for t in times if t < duration_ms]


def map_cdfs_to_functions(cdfs, pool_classes, master_meta, mapping_mode):
    # Sort CDFs by azure warm_dur_ms for deterministic assignment
    ordered = sorted(cdfs, key=lambda c: (float(c["meta"].get("warm_dur_ms", 0)), c["short"]))
    class_warm = {cls: float(master_meta[cls]["warm_dur_ms"]) for cls in pool_classes}
    class_counts = defaultdict(int)
    assignments = []

    for idx, c in enumerate(ordered):
        az_warm = float(c["meta"].get("warm_dur_ms", 0))
        if mapping_mode == "round-robin":
            chosen_cls = pool_classes[idx % len(pool_classes)]
        else:
            # Nearest warm_dur_ms in linear space, breaking ties by fewest copies assigned
            def score(cls):
                dist = abs(az_warm - class_warm[cls])
                return (round(dist, 3), class_counts[cls], cls)
            chosen_cls = min(pool_classes, key=score)

        copy_idx = class_counts[chosen_cls]
        class_counts[chosen_cls] += 1
        func_name = chosen_cls if copy_idx == 0 else f"{chosen_cls}-{copy_idx}"
        if func_name not in master_meta:
            raise ValueError(
                f"Mapped function '{func_name}' not found in master metadata "
                f"(only {copy_idx} copies exist for class '{chosen_cls}')"
            )
        assignments.append((c, chosen_cls, func_name))
    return assignments


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cdfs-dir", type=Path, required=True, help="Directory containing *_ecdf.csv files")
    p.add_argument("--meta", type=Path, default=Path(__file__).resolve().parent / "hzga-16-meta.csv")
    p.add_argument("--out", type=Path, required=True, help="Output Ilúvatar trace CSV")
    p.add_argument("--pool", choices=sorted(POOLS.keys()), default="hzga", help="Function class pool to map onto")
    p.add_argument("--mapping", choices=["duration", "round-robin"], default="duration")
    p.add_argument("--duration-sec", type=float, default=180.0)
    p.add_argument("--scale", type=float, default=None, help="Explicit global IAT scale factor (<1 speeds up arrivals)")
    p.add_argument("--target-cores", type=float, default=None, help="Auto-compute global IAT scale so expected offered CPU cores match this value")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()

    if (args.scale is None) == (args.target_cores is None):
        p.error("Specify exactly one of --scale or --target-cores")

    master_meta = load_master_meta(args.meta)
    cdf_files = sorted(args.cdfs_dir.glob("*_ecdf.csv"))
    if not cdf_files:
        p.error(f"No *_ecdf.csv files found in {args.cdfs_dir}")

    cdfs = []
    for path in cdf_files:
        xs, ys, meta = load_ecdf_csv(path)
        short = path.name.replace("_ecdf.csv", "")
        mean_iat_ms = float(meta.get("mean_iat_ms", np.mean(xs)))
        cdfs.append({
            "path": path,
            "file": path.name,
            "short": short,
            "hash": meta.get("hash", short),
            "xs": xs,
            "ys": ys,
            "mean_iat_ms": mean_iat_ms,
            "meta": meta,
        })

    assignments = map_cdfs_to_functions(cdfs, POOLS[args.pool], master_meta, args.mapping)

    if args.scale is not None:
        scale = args.scale
    else:
        # Expected offered cores at scale=1 is sum(real_warm_ms / mean_iat_ms).
        # Scaling IATs by s divides offered cores by s, so s = base_cores / target_cores.
        base_cores = sum(
            float(master_meta[fn]["warm_dur_ms"]) / c["mean_iat_ms"]
            for c, _, fn in assignments
        )
        scale = base_cores / args.target_cores

    duration_ms = args.duration_sec * 1000.0
    records = []
    mapping_rows = []
    tot_offered = 0.0

    for idx, (c, cls, fn) in enumerate(assignments):
        rng = np.random.default_rng(args.seed + idx)
        times = sample_ecdf_arrivals(c["xs"], c["ys"], c["mean_iat_ms"], duration_ms, scale, rng)
        for t in times:
            records.append((fn, t))
        real_warm = float(master_meta[fn]["warm_dur_ms"])
        rps = len(times) / args.duration_sec
        offered = rps * (real_warm / 1000.0)
        tot_offered += offered
        mapping_rows.append({
            "func_name": fn,
            "func_class": cls,
            "azure_short": c["short"],
            "azure_hash": c["hash"],
            "cdf_file": c["file"],
            "azure_warm_ms": c["meta"].get("warm_dur_ms", ""),
            "real_warm_ms": f"{real_warm:.1f}",
            "mean_iat_ms": f"{c['mean_iat_ms']:.3f}",
            "scale": f"{scale:.8f}",
            "events": len(times),
            "rps": f"{rps:.3f}",
            "offered_cores": f"{offered:.3f}",
        })
        print(
            f"[{fn:18s}] <- {c['short']} (az_warm={c['meta'].get('warm_dur_ms','?'):>3s}ms, "
            f"mean_iat={c['mean_iat_ms']/1000:7.1f}s) | events={len(times):6d} | rps={rps:6.2f} | cores={offered:.3f}"
        )

    records.sort(key=lambda r: r[1])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["func_name", "invoke_time_ms"])
        w.writerows(records)

    map_out = args.out.with_name(args.out.stem + "-mapping.csv")
    with map_out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(mapping_rows[0].keys()))
        w.writeheader()
        w.writerows(mapping_rows)

    print(
        f"Wrote {len(records)} invocations to {args.out} "
        f"(scale={scale:.6g}, total_rps={len(records)/args.duration_sec:.2f}, total_offered_cores={tot_offered:.2f})"
    )
    print(f"Wrote mapping to {map_out}")


if __name__ == "__main__":
    main()
