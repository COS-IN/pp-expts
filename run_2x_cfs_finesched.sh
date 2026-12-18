#!/usr/bin/env bash

set -Eeuo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
metadata="$script_dir/traces/four-functions-metadata.csv"
runner="$script_dir/run_experiment.py"
config_diff="$script_dir/config_json_diff.py"
cfs_config="$script_dir/configurations/local-cfs.json"
finesched_config="$script_dir/configurations/local-linpack-syscall.json"
perf_events=task-clock,cycles,instructions,cache-references,cache-misses,branches,branch-misses,context-switches,cpu-migrations

usage() {
    cat <<EOF
Usage: $(basename "$0") TRACE_FILE [RESULT_PREFIX]

Run TRACE_FILE first with CFS and then with FineSched. Each experiment gets
its own perf-stat and turbostat profile. Results are written to
RESULT_PREFIX-cfs and RESULT_PREFIX-finesched.
EOF
}

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
    usage
    exit 0
fi
if [[ $# -lt 1 || $# -gt 2 ]]; then
    usage >&2
    exit 2
fi

trace_input=$1
if [[ ! -f $trace_input ]]; then
    printf 'error: trace file not found: %s\n' "$trace_input" >&2
    exit 1
fi
trace=$(realpath -- "$trace_input")
trace_name=$(basename -- "$trace" .csv)
timestamp=$(date +%Y%m%d-%H%M%S)
results_root=${2:-"$script_dir/results/four-functions-$trace_name-$timestamp"}

for required_file in \
    "$runner" \
    "$config_diff" \
    "$trace" \
    "$metadata" \
    "$cfs_config" \
    "$finesched_config"; do
    if [[ ! -f $required_file ]]; then
        printf 'error: required file not found: %s\n' "$required_file" >&2
        exit 1
    fi
done

for required_command in python3 sudo perf turbostat; do
    if ! command -v "$required_command" >/dev/null 2>&1; then
        printf 'error: required command not found: %s\n' "$required_command" >&2
        exit 1
    fi
done

sudo -v
(while sleep 60; do sudo -n -v || exit; done) &
sudo_keepalive_pid=$!
trap 'kill "$sudo_keepalive_pid" 2>/dev/null || true' EXIT

run_experiment() {
    local scheduler=$1
    local config=$2
    local results="$results_root-$scheduler"
    local run_status

    if [[ -e $results ]]; then
        printf 'error: result path already exists: %s\n' "$results" >&2
        return 1
    fi

    printf 'Running %s experiment\n' "$scheduler"
    printf '  trace:   %s\n' "$trace"
    printf '  config:  %s\n' "$config"
    printf '  results: %s\n' "$results"

    mkdir -p "$results"
    python3 "$config_diff" "$cfs_config" "$finesched_config" \
        "$results/config-diff-cfs-vs-finesched.json" \
        --before-label CFS --after-label FineSched
    cp -- "$config" "$results/worker-config.json"

    if python3 "$runner" --profile \
            --trace "$trace" \
            --metadata "$metadata" \
            --config "$config" \
            --results "$results"; then
        run_status=0
    else
        run_status=$?
    fi

    if ((run_status != 0)); then
        printf 'error: %s experiment failed with status %d\n' "$scheduler" "$run_status" >&2
        return "$run_status"
    fi
}

run_experiment finesched "$finesched_config"
run_experiment cfs "$cfs_config"

printf 'Completed both experiments (FineSched ran first).\n'
printf 'FineSched results: %s-finesched\n' "$results_root"
printf 'CFS results:       %s-cfs\n' "$results_root"

# ./python3 run_experiment.py --trace traces/ff-5mins-2x.csv --metadata traces/four-funcs-metadata.csv --config configurations/chbl.json --results chbl0.8-1 
