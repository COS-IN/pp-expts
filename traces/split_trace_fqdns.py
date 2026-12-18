#!/usr/bin/env python3
"""Split each FQDN in an Ilúvatar trace into k× distinct FQDNs (uniform or Zipf),
preserving exact arrival timestamps and per-archetype invocation counts."""

import argparse
import csv
import random
from collections import defaultdict


def base_archetype(fn: str) -> str:
    if "-" in fn and fn.rsplit("-", 1)[1].isdigit():
        return fn.rsplit("-", 1)[0]
    return fn


def fqdn_name(base: str, idx: int) -> str:
    return base if idx == 0 else f"{base}-{idx}"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--in-trace", required=True)
    p.add_argument("--out-trace", required=True)
    p.add_argument("--factor", type=int, required=True, help="Split multiplier per existing FQDN (e.g. 2, 4, 6)")
    p.add_argument("--mode", choices=["uniform", "zipf"], default="uniform")
    p.add_argument("--zipf-s", type=float, default=0.8, help="Zipf exponent when --mode=zipf")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--in-meta", default="", help="Optional input metadata CSV to expand if target FQDNs exceed it")
    p.add_argument("--out-meta", default="", help="Optional output metadata CSV containing exactly the target FQDNs")
    args = p.parse_args()

    with open(args.in_trace, newline="") as f:
        rows = list(csv.DictReader(f))

    # Discover existing FQDNs per archetype in deterministic order
    by_arch = defaultdict(list)
    seen = set()
    for r in rows:
        fn = r["func_name"]
        if fn not in seen:
            seen.add(fn)
            by_arch[base_archetype(fn)].append(fn)
    for arch in by_arch:
        by_arch[arch].sort(key=lambda s: int(s.rsplit("-", 1)[1]) if ("-" in s and s.rsplit("-", 1)[1].isdigit()) else 0)

    # Map each source FQDN -> list of `factor` target FQDNs within its archetype
    src_to_targets = {}
    all_targets = []
    for arch, fns in sorted(by_arch.items()):
        total_for_arch = len(fns) * args.factor
        arch_targets = [fqdn_name(arch, i) for i in range(total_for_arch)]
        all_targets.extend((arch, t) for t in arch_targets)
        for i, src in enumerate(fns):
            src_to_targets[src] = arch_targets[i * args.factor : (i + 1) * args.factor]

    # Precompute weights
    weights = [1.0 / ((rank + 1) ** args.zipf_s) for rank in range(args.factor)] if args.mode == "zipf" else [1.0] * args.factor
    rng = random.Random(args.seed)

    out_rows = []
    counts = defaultdict(int)
    for r in rows:
        targets = src_to_targets[r["func_name"]]
        chosen = rng.choices(targets, weights=weights, k=1)[0]
        out_rows.append((chosen, r["invoke_time_ms"]))
        counts[chosen] += 1

    with open(args.out_trace, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["func_name", "invoke_time_ms"])
        w.writerows(out_rows)

    print(
        f"Wrote {len(out_rows)} events across {len(counts)} unique FQDNs "
        f"(factor={args.factor}x, mode={args.mode}) -> {args.out_trace}"
    )

    if args.in_meta and args.out_meta:
        with open(args.in_meta, newline="") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames
            meta_by_arch = {}
            for r in reader:
                arch = base_archetype(r["func_name"])
                if arch not in meta_by_arch:
                    meta_by_arch[arch] = r
        with open(args.out_meta, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            for arch, target_fn in all_targets:
                row = dict(meta_by_arch[arch])
                row["func_name"] = target_fn
                w.writerow(row)
        print(f"Wrote {len(all_targets)} metadata rows -> {args.out_meta}")


if __name__ == "__main__":
    main()
