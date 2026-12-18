#!/usr/bin/env bash

set -Eeuo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
runner="$script_dir/run_experiment.py"
config_diff="$script_dir/config_json_diff.py"
default_trace="$script_dir/traces/ff-5mins-2x.csv"
metadata="$script_dir/traces/four-functions-metadata.csv"
base_config="$script_dir/configurations/chbl.json"
perf_events=task-clock,cycles,instructions,cache-references,cache-misses,branches,branch-misses,context-switches,cpu-migrations
timestamp=$(date +%Y%m%d-%H%M%S)
domain_counts=1,2,4,6
results_root="$script_dir/results/chbl-domain-sensitivity-$timestamp"
trace_input=$default_trace

active_perf_pid=""
active_turbostat_pid=""
perf_launcher_pid=""
turbostat_launcher_pid=""
profiler_launcher_pid=""

usage() {
    cat <<EOF
Usage: $(basename "$0") [TRACE_FILE] [options]

Run the CHBL trace once for each FineSched domain count and profile each run
with system-wide perf stat and turbostat.

Options:
  --domain-counts LIST  Comma-separated domain counts (default: 1,2,4,6)
  --results-root DIR    Root directory for all runs
  --config FILE         Base CHBL worker config (default: configurations/chbl.json)
  -h, --help            Show this help

Each result is written to RESULTS_ROOT/domains-N and contains its generated
worker config, perf-stat.csv, turbostat.txt, and profiling start/stop times.
Requires sudo, perf, turbostat, jq, and the normal run_experiment.py
runtime prerequisites.
EOF
}

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
    usage
    exit 0
fi

if (($#)) && [[ $1 != --* ]]; then
    trace_input=$1
    shift
fi

while (($#)); do
    case $1 in
        --domain-counts)
            (($# >= 2)) || { echo "missing value for --domain-counts" >&2; exit 2; }
            domain_counts=$2
            shift 2
            ;;
        --results-root)
            (($# >= 2)) || { echo "missing value for --results-root" >&2; exit 2; }
            results_root=$2
            shift 2
            ;;
        --config)
            (($# >= 2)) || { echo "missing value for --config" >&2; exit 2; }
            base_config=$2
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if [[ ! -f $trace_input ]]; then
    printf 'error: trace file not found: %s\n' "$trace_input" >&2
    exit 1
fi
trace_input=$(realpath -- "$trace_input")
base_config=$(realpath -- "$base_config")
results_root=$(realpath -m -- "$results_root")

for required_file in "$runner" "$config_diff" "$trace_input" "$metadata" "$base_config"; do
    if [[ ! -f $required_file ]]; then
        printf 'error: required file not found: %s\n' "$required_file" >&2
        exit 1
    fi
done
for required_command in python3 sudo perf turbostat jq; do
    if ! command -v "$required_command" >/dev/null 2>&1; then
        printf 'error: required command not found: %s\n' "$required_command" >&2
        exit 1
    fi
done
sudo -v
(while sleep 60; do sudo -n -v || exit; done) &
sudo_keepalive_pid=$!
trap 'kill "$sudo_keepalive_pid" 2>/dev/null || true' EXIT

IFS=',' read -r -a domain_count_list <<<"$domain_counts"
if ((${#domain_count_list[@]} == 0)); then
    echo "error: at least one domain count is required" >&2
    exit 2
fi
declare -A seen_domain_counts=()
for count in "${domain_count_list[@]}"; do
    if [[ ! $count =~ ^[1-9][0-9]*$ ]]; then
        printf 'error: invalid domain count: %s\n' "$count" >&2
        exit 2
    fi
    if [[ ${seen_domain_counts[$count]:-} ]]; then
        printf 'error: duplicate domain count: %s\n' "$count" >&2
        exit 2
    fi
    seen_domain_counts[$count]=1
    if [[ -e $results_root/domains-$count ]]; then
        printf 'error: result path already exists: %s\n' "$results_root/domains-$count" >&2
        exit 1
    fi
done

mkdir -p "$results_root"
manifest="$results_root/sweep_runs.csv"
if [[ -e $manifest ]]; then
    printf 'error: manifest already exists: %s\n' "$manifest" >&2
    exit 1
fi
printf 'domain_count,result_dir\n' >"$manifest"

run_domain_count() {
    local count=$1
    local results="$results_root/domains-$count"
    local config="$results/worker-config.json"
    local run_status

    mkdir -p "$results"
    jq --argjson domains "$count" \
        '.fineloadbalancing.preallocated_groups.domain_count = $domains' \
        "$base_config" >"$config"
    python3 "$config_diff" "$base_config" "$config" \
        "$results/config-diff-base-vs-run.json" \
        --before-label "base CHBL config" --after-label "CHBL domains-$count config"

    printf '%s,%s\n' "$count" "$results" >>"$manifest"
    printf 'Running CHBL with %s domains\n' "$count"
    printf '  trace:   %s\n' "$trace_input"
    printf '  config:  %s\n' "$config"
    printf '  results: %s\n' "$results"

    if python3 "$runner" --profile \
            --trace "$trace_input" \
            --metadata "$metadata" \
            --config "$config" \
            --results "$results"; then
        run_status=0
    else
        run_status=$?
    fi

    if ((run_status != 0)); then
        printf 'error: %s-domain run failed with status %d\n' "$count" "$run_status" >&2
        return "$run_status"
    fi
}

for count in "${domain_count_list[@]}"; do
    run_domain_count "$count"
done

printf 'Completed CHBL domain-sensitivity sweep.\nResults: %s\n' "$results_root"
