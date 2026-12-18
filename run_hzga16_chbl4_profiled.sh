#!/usr/bin/env bash

set -Eeuo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
runner="$script_dir/run_hzga_domain_sweep_profiled.sh"

usage() {
    cat <<EOF
Usage: $(basename "$0") [--results-root DIR]

Run only FineSched with the CHBL worker config and four domains on the
hzga-16 trace. System-wide perf and turbostat profiling are enabled.
By default, results go under results/hzga-domain-sweep-TIMESTAMP/.

Requires the normal profiled runner prerequisites (sudo, perf, turbostat,
jq, and the run_experiment.py runtime prerequisites).
EOF
}

results_root=()
while (($#)); do
    case $1 in
        --results-root)
            (($# >= 2)) || { echo "missing value for --results-root" >&2; exit 2; }
            results_root=(--results-root "$2")
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            printf 'unknown option: %s\n' "$1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

exec "$runner" \
    --trace-sizes 16 \
    --domain-counts 1 \
    --finesched-only \
    --variant-label chbl-4 \
    "${results_root[@]}"
