#!/usr/bin/env bash

set -Eeuo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
runner="$script_dir/run_experiment.py"
config_diff="$script_dir/config_json_diff.py"
traces_dir="$script_dir/traces"
cfs_config="$script_dir/configurations/local-cfs.json"
finesched_config="$script_dir/configurations/chbl.json"
finesched_label=""
finesched_only=0
trace_sizes=(8 16)
domain_counts=(1 2 4 6)
trace_inputs=()
metadata_inputs=()
trace_sizes_set=0
perf_events=task-clock,cycles,instructions,cache-references,cache-misses,branches,branch-misses,context-switches,cpu-migrations
timestamp=$(date +%Y%m%d-%H%M%S)
results_root="$script_dir/results/hzga-domain-sweep-$timestamp"

active_perf_pid=""
active_turbostat_pid=""
perf_launcher_pid=""
turbostat_launcher_pid=""
profiler_launcher_pid=""

usage() {
    cat <<EOF
Usage: $(basename "$0") [options]

Run CFS and FineSched for selected traces and domain counts. The default
FineSched config is CHBL. By default, run the hzga-8 and hzga-16 traces. Use
--trace to run arbitrary trace CSVs;
their metadata CSV is inferred by appending -metadata before .csv.
Each run is profiled with system-wide perf stat and turbostat.

Options:
  --results-root DIR    Root directory for all result folders
  --trace-dir DIR       Directory containing trace and metadata CSVs
  --trace-sizes LIST    Comma-separated hzga sizes (default: 8,16)
  --trace FILE          Trace CSV to run (repeatable; overrides hzga sizes)
  --metadata FILE       Metadata CSV for the preceding --trace (repeatable)
  --finesched-config FILE  FineSched worker config (default: configurations/chbl.json)
  --finesched-only      Skip the CFS run
  --variant-label NAME  Label FineSched result folders with NAME (one domain count only)
  --domain-counts LIST  Comma-separated FineSched domain counts (default: 1,2,4,6)
  -h, --help            Show this help

Requires sudo, perf, turbostat, jq, and the normal run_experiment.py
prerequisites. Results are written under RESULTS_ROOT/<trace>-<variant>/.

Example:
  $(basename "$0") --trace traces/bursty-hello-16-64a.csv --domain-counts 4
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
        --trace-sizes)
            (($# >= 2)) || { echo "missing value for --trace-sizes" >&2; exit 2; }
            IFS=',' read -r -a trace_sizes <<<"$2"
            trace_sizes_set=1
            shift 2
            ;;
        --trace)
            (($# >= 2)) || { echo "missing value for --trace" >&2; exit 2; }
            trace_inputs+=("$2")
            shift 2
            ;;
        --metadata)
            (($# >= 2)) || { echo "missing value for --metadata" >&2; exit 2; }
            metadata_inputs+=("$2")
            shift 2
            ;;
        --finesched-config)
            (($# >= 2)) || { echo "missing value for --finesched-config" >&2; exit 2; }
            finesched_config=$2
            shift 2
            ;;
        --finesched-only)
            finesched_only=1
            shift
            ;;
        --variant-label)
            (($# >= 2)) || { echo "missing value for --variant-label" >&2; exit 2; }
            finesched_label=$2
            shift 2
            ;;
        --domain-counts)
            (($# >= 2)) || { echo "missing value for --domain-counts" >&2; exit 2; }
            IFS=',' read -r -a domain_counts <<<"$2"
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

if ((${#trace_inputs[@]} > 0 && trace_sizes_set)); then
    echo 'error: --trace and --trace-sizes cannot be combined' >&2
    exit 2
fi
if ((${#metadata_inputs[@]} > 0 && ${#metadata_inputs[@]} != ${#trace_inputs[@]})); then
    echo 'error: provide exactly one --metadata for each --trace, in the same order' >&2
    exit 2
fi

results_root=$(realpath -m -- "$results_root")
traces_dir=$(realpath -- "$traces_dir")
finesched_config=$(realpath -- "$finesched_config")

required_files=("$runner" "$config_diff" "$finesched_config")
((finesched_only)) || required_files+=("$cfs_config")
for required_file in "${required_files[@]}"; do
    [[ -f $required_file ]] || { printf 'error: required file not found: %s\n' "$required_file" >&2; exit 1; }
done
for required_command in python3 sudo perf turbostat jq; do
    command -v "$required_command" >/dev/null 2>&1 || { printf 'error: required command not found: %s\n' "$required_command" >&2; exit 1; }
done
sudo -v
(while sleep 60; do sudo -n -v || exit; done) &
sudo_keepalive_pid=$!
trap 'kill "$sudo_keepalive_pid" 2>/dev/null || true' EXIT

resolve_input_file() {
    local input=$1
    if [[ -f $input ]]; then realpath -- "$input"
    elif [[ -f $traces_dir/$input ]]; then realpath -- "$traces_dir/$input"
    else printf 'error: file not found: %s\n' "$input" >&2; return 1
    fi
}

trace_labels=()
trace_files=()
metadata_files=()
if ((${#trace_inputs[@]})); then
    for i in "${!trace_inputs[@]}"; do
        trace_file=$(resolve_input_file "${trace_inputs[$i]}") || exit 1
        label=$(basename -- "${trace_file%.csv}")
        [[ $trace_file == *.csv ]] || { printf 'error: trace must be a CSV: %s\n' "$trace_file" >&2; exit 2; }
        if ((${#metadata_inputs[@]})); then
            metadata_file=$(resolve_input_file "${metadata_inputs[$i]}") || exit 1
        else
            metadata_file="${trace_file%.csv}-metadata.csv"
        fi
        [[ -f $metadata_file ]] || { printf 'error: matching metadata file not found: %s\n' "$metadata_file" >&2; exit 1; }
        trace_labels+=("$label"); trace_files+=("$trace_file"); metadata_files+=("$metadata_file")
    done
    if [[ $results_root == *"/hzga-domain-sweep-"* ]]; then
        results_root="$script_dir/results/trace-domain-sweep-$timestamp"
    fi
else
    for size in "${trace_sizes[@]}"; do
        [[ $size =~ ^[1-9][0-9]*$ ]] || { printf 'error: invalid trace size: %s\n' "$size" >&2; exit 2; }
        matches=("$traces_dir"/hzga-"$size"-*-4min.csv)
        ((${#matches[@]} == 1)) || { printf 'error: expected one hzga-%s trace, found %s\n' "$size" "${#matches[@]}" >&2; exit 1; }
        trace_labels+=("hzga-$size"); trace_files+=("${matches[0]}")
        metadata_files+=("${matches[0]%.csv}-metadata.csv")
        [[ -f ${metadata_files[-1]} ]] || { printf 'error: matching metadata file not found: %s\n' "${metadata_files[-1]}" >&2; exit 1; }
    done
fi

declare -A seen_labels
for label in "${trace_labels[@]}"; do
    [[ -z ${seen_labels[$label]+x} ]] || { printf 'error: duplicate trace label: %s\n' "$label" >&2; exit 2; }
    seen_labels[$label]=1
done
for count in "${domain_counts[@]}"; do
    [[ $count =~ ^[1-9][0-9]*$ ]] || { printf 'error: invalid domain count: %s\n' "$count" >&2; exit 2; }
done
if [[ -n $finesched_label && ${#domain_counts[@]} -ne 1 ]]; then
    echo 'error: --variant-label requires exactly one --domain-counts value' >&2
    exit 2
fi

for label in "${trace_labels[@]}"; do
    if ((!finesched_only)); then
        result_dir="$results_root/$label-cfs"
        [[ ! -e $result_dir ]] || { printf 'error: result path already exists: %s\n' "$result_dir" >&2; exit 1; }
    fi
    for count in "${domain_counts[@]}"; do
        variant=${finesched_label:-domains-$count}
        result_dir="$results_root/$label-$variant"
        [[ ! -e $result_dir ]] || { printf 'error: result path already exists: %s\n' "$result_dir" >&2; exit 1; }
    done
done
mkdir -p "$results_root"
manifest="$results_root/sweep_runs.csv"
printf 'trace,trace_file,metadata_file,variant,domain_count,result_dir\n' >"$manifest"

run_one() {
    local index=$1 variant=$2 count=$3 base_config=$4
    local label=${trace_labels[$index]} trace_file=${trace_files[$index]} metadata_file=${metadata_files[$index]}
    local result_dir="$results_root/$label-$variant"
    local config="$result_dir/worker-config.json" run_status
    mkdir -p "$result_dir"
    if [[ $variant == cfs ]]; then
        config="$result_dir/worker-config.json"
        cp -- "$cfs_config" "$config"
    else
        jq --argjson domains "$count" \
            '.fineloadbalancing.preallocated_groups.domain_count = $domains' \
            "$base_config" >"$config"
        python3 "$config_diff" "$cfs_config" "$config" \
            "$result_dir/config-diff-cfs-vs-run.json" \
            --before-label CFS --after-label "$variant"
    fi

    printf 'Running %s %s\n  trace: %s\n  results: %s\n' "$label" "$variant" "$trace_file" "$result_dir"
    printf '%s,%s,%s,%s,%s,%s\n' "$label" "$trace_file" "$metadata_file" "$variant" "$count" "$result_dir" >>"$manifest"
    if python3 "$runner" --profile --trace "$trace_file" --metadata "$metadata_file" \
            --config "$config" --results "$result_dir"; then
        run_status=0
    else
        run_status=$?
    fi
    if ((run_status != 0)); then
        printf 'error: %s %s failed with status %d\n' "$label" "$variant" "$run_status" >&2
        return "$run_status"
    fi
}

for index in "${!trace_labels[@]}"; do
    for count in "${domain_counts[@]}"; do
        variant=${finesched_label:-domains-$count}
        run_one "$index" "$variant" "$count" "$finesched_config"
    done
    if ((!finesched_only)); then
        run_one "$index" cfs 0 "$cfs_config"
    fi
done

printf 'Completed trace sweep. Results: %s\n' "$results_root"
