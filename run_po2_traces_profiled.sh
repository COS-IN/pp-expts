#!/usr/bin/env bash

set -Eeuo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
traces_dir="$script_dir/traces"
runner="$script_dir/run_hzga_domain_sweep_profiled.sh"
po2_config="$script_dir/configurations/po2.json"
workspace_manifest="$script_dir/iluvatar-faas/src/Ilúvatar/Cargo.toml"
timestamp=$(date +%Y%m%d-%H%M%S)
results_root="$script_dir/results/po2-trace-sweep-$timestamp"

usage() {
    cat <<EOF
Usage: $(basename "$0") [--results-root DIR] [--trace-dir DIR]

Run FineSched's power-of-two-choices policy, using configurations/po2.json,
on hzga-16, hzga-32, and every bursty trace CSV in the selected trace directory.
Each trace is run once with system-wide perf stat and turbostat profiling.

Options:
  --results-root DIR  Root directory for result folders
  --trace-dir DIR     Directory containing trace and matching metadata CSVs
  -h, --help          Show this help

Results are written as RESULTS_ROOT/<trace-name>-po2/.
Requires sudo, perf, turbostat, jq, and the normal run_experiment.py
prerequisites.
EOF
}

while (($#)); do
    case $1 in
        --results-root)
            (($# >= 2)) || { echo "missing value for --results-root" >&2; exit 2; }
            results_root=$2
            shift 2
            ;;
        --trace-dir)
            (($# >= 2)) || { echo "missing value for --trace-dir" >&2; exit 2; }
            traces_dir=$2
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

traces_dir=$(realpath -- "$traces_dir")
[[ -f $runner ]] || { printf 'error: runner not found: %s\n' "$runner" >&2; exit 1; }
[[ -f $po2_config ]] || { printf 'error: PO2 config not found: %s\n' "$po2_config" >&2; exit 1; }
[[ -f $workspace_manifest ]] || { printf 'error: Cargo workspace not found: %s\n' "$workspace_manifest" >&2; exit 1; }

selected_traces=()
for size in 16 32; do
    matches=("$traces_dir"/hzga-"$size"-*-4min.csv)
    ((${#matches[@]} == 1)) || {
        printf 'error: expected one hzga-%s trace in %s, found %s\n' "$size" "$traces_dir" "${#matches[@]}" >&2
        exit 1
    }
    selected_traces+=("${matches[0]}")
done

for trace in "$traces_dir"/bursty-*.csv; do
    [[ -e $trace ]] || continue
    [[ $trace == *-metadata.csv ]] && continue
    selected_traces+=("$trace")
done
((${#selected_traces[@]} > 2)) || { echo 'error: no bursty trace CSVs found' >&2; exit 1; }

runner_args=(
    --profile
    --results-root "$results_root"
    --trace-dir "$traces_dir"
    --domain-counts 1
    --finesched-config "$po2_config"
    --finesched-only
    --variant-label po2
)
for trace in "${selected_traces[@]}"; do
    [[ -f ${trace%.csv}-metadata.csv ]] || {
        printf 'error: matching metadata not found: %s\n' "${trace%.csv}-metadata.csv" >&2
        exit 1
    }
    runner_args+=(--trace "$trace")
done

printf 'PO2 sweep will run %s traces:\n' "${#selected_traces[@]}"
printf '  %s\n' "${selected_traces[@]}"
printf 'Building iluvatar_worker with the PO2 policy implementation...\n'
cargo build --manifest-path "$workspace_manifest" -p iluvatar_worker
exec "$runner" "${runner_args[@]}"
