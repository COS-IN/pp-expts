#!/usr/bin/env bash

set -Eeuo pipefail

get_real_path() {
	script_path=$(dirname "$1")
	script_path=$(realpath "$script_path")
}

if [[ $0 != "$BASH_SOURCE" ]]; then
	get_real_path "$BASH_SOURCE"
else
	get_real_path "$0"
fi

ILU_HOME=${ILU_HOME:-/data2/ar/worker_source/latest_source/iluvatar-faas/src/Ilúvatar}
BUILD=${BUILD:-debug}
WORKER_BIN=""
LOAD_GEN_BIN=""
WORKER_CLI_BIN=""
WORKER_CONFIG=${WORKER_CONFIG:-$script_path/configurations/v-021.json}
TRACE_DIR=${TRACE_DIR:-$ILU_HOME/docs/examples/basic-trace}
TRACE_INPUT=""
TRACE_METADATA=""
FUNCTION_DATA=${FUNCTION_DATA:-$ILU_HOME/docs/examples/benchmark/worker_function_benchmarks.json}
RESULTS_DIR=""
HOST=${HOST:-127.0.0.1}
PORT=""
LOAD_TYPE=${LOAD_TYPE:-functions}
PREWARMS=${PREWARMS:-0}
MAX_PREWARMS=${MAX_PREWARMS:-5000}
START_TIMEOUT=${START_TIMEOUT:-60}
POSTPROCESS_SCRIPT=${POSTPROCESS_SCRIPT:-}
CLEAN_AFTER=true
WORKER_PID=""
WORKER_STOPPED=true
CONFIG_OVERRIDES=()
DOMAINS_FILE=""
TIMESLICE_MS=""
DOMAIN_PRIORITY=""
DOMAIN_FIFO=""

usage() {
	cat <<EOF
Usage: $(basename "$0") [options]

Required inputs have usable v-021 defaults. Override them with:
  --worker-config FILE       Worker JSON configuration
  --trace-dir DIR            Directory containing in.csv/meta.csv or funcs-in.csv/funcs-meta.csv
  --input-csv FILE           Invocation trace CSV
  --metadata-csv FILE        Function metadata CSV
  --function-data FILE       Function benchmark JSON (required for --load-type functions)
  --results-dir DIR          Output directory (default: results/local-<timestamp>)

Runtime options:
  --ilu-home DIR             Iluvatar source/build root
  --build debug|release      Build directory under target (default: debug)
  --worker-bin FILE          Override worker binary
  --load-gen-bin FILE        Override load-generator binary
  --worker-cli-bin FILE      Override worker CLI binary
  --host HOST                Load-generator target (default: 127.0.0.1)
  --port PORT                Worker port (default: read from worker JSON)
  --load-type TYPE           functions or lookbusy (default: functions)
  --prewarms COUNT           Requested prewarms (default: 0)
  --max-prewarms COUNT       Maximum prewarms per function (default: 5000)
  --start-timeout SECONDS    Worker readiness timeout (default: 60)
  --postprocess-script FILE  Run existing process_results.sh-compatible parser
  --cpu-policy POLICY        Fine-load-balancing dispatch policy
  --cpu-queue-policy POLICY  Worker CPU invocation queue policy
  --cpu-count COUNT          Worker CPU resource count
  --concurrent-creation N    Concurrent container creation limit
  --concurrency-limit N      Fine scheduler global concurrency limit
  --domains-file FILE        JSON array replacing preallocated scheduling groups
  --timeslice-ms N           Set the timeslice on every scheduling group
  --domain-priority POLICY   Set the priority policy on every scheduling group
  --domain-fifo N            Set the FIFO value on every scheduling group
  --guardrails-tightness N   Guardrails tightness
  --guardrails-log-base-c N  Guardrails logarithm base C
  --iat-bucket-size N        IAT policy bucket size
  --set PATH=VALUE           Override any worker JSON path; may be repeated
  --no-clean-after           Keep worker-created containers after the run
  -h, --help                 Show this help
EOF
}

message() {
	printf '\n#####################################\n# %s\n' "$1"
}

die() {
	printf 'error: %s\n' "$1" >&2
	exit 1
}

require_file() {
	[[ -f $1 ]] || die "file not found: $1"
}

while [[ $# -gt 0 ]]; do
	case $1 in
	--worker-config) WORKER_CONFIG=$2; shift ;;
	--trace-dir) TRACE_DIR=$2; shift ;;
	--input-csv) TRACE_INPUT=$2; shift ;;
	--metadata-csv) TRACE_METADATA=$2; shift ;;
	--function-data) FUNCTION_DATA=$2; shift ;;
	--results-dir) RESULTS_DIR=$2; shift ;;
	--ilu-home) ILU_HOME=$2; shift ;;
	--build) BUILD=$2; shift ;;
	--worker-bin) WORKER_BIN=$2; shift ;;
	--load-gen-bin) LOAD_GEN_BIN=$2; shift ;;
	--worker-cli-bin) WORKER_CLI_BIN=$2; shift ;;
	--host) HOST=$2; shift ;;
	--port) PORT=$2; shift ;;
	--load-type) LOAD_TYPE=$2; shift ;;
	--prewarms) PREWARMS=$2; shift ;;
	--max-prewarms) MAX_PREWARMS=$2; shift ;;
	--start-timeout) START_TIMEOUT=$2; shift ;;
	--postprocess-script) POSTPROCESS_SCRIPT=$2; shift ;;
	--cpu-policy) CONFIG_OVERRIDES+=("fineloadbalancing.dispatchpolicy=$2"); shift ;;
	--cpu-queue-policy) CONFIG_OVERRIDES+=("invocation.queue_policies.cpu=$2"); shift ;;
	--cpu-count) CONFIG_OVERRIDES+=("container_resources.cpu_resource.count=$2"); shift ;;
	--concurrent-creation) CONFIG_OVERRIDES+=("container_resources.concurrent_creation=$2"); shift ;;
	--concurrency-limit) CONFIG_OVERRIDES+=("fineloadbalancing.concur_limit=$2"); shift ;;
	--domains-file) DOMAINS_FILE=$2; shift ;;
	--timeslice-ms) TIMESLICE_MS=$2; shift ;;
	--domain-priority) DOMAIN_PRIORITY=$2; shift ;;
	--domain-fifo) DOMAIN_FIFO=$2; shift ;;
	--guardrails-tightness) CONFIG_OVERRIDES+=("fineloadbalancing.guardrails_tightness=$2"); shift ;;
	--guardrails-log-base-c) CONFIG_OVERRIDES+=("fineloadbalancing.guardrails_log_base_c=$2"); shift ;;
	--iat-bucket-size) CONFIG_OVERRIDES+=("fineloadbalancing.iat_bucket_size=$2"); shift ;;
	--set) CONFIG_OVERRIDES+=("$2"); shift ;;
	--no-clean-after) CLEAN_AFTER=false ;;
	-h | --help) usage; exit 0 ;;
	*) die "unknown option: $1" ;;
	esac
	shift
done

WORKER_BIN=${WORKER_BIN:-$ILU_HOME/target/$BUILD/iluvatar_worker}
LOAD_GEN_BIN=${LOAD_GEN_BIN:-$ILU_HOME/target/$BUILD/iluvatar_load_gen}
WORKER_CLI_BIN=${WORKER_CLI_BIN:-$ILU_HOME/target/$BUILD/iluvatar_worker_cli}
RESULTS_DIR=${RESULTS_DIR:-$script_path/results/local-$(date +%Y%m%d%H%M%S)}

if [[ -z $TRACE_INPUT ]]; then
	if [[ -f $TRACE_DIR/funcs-in.csv ]]; then
		TRACE_INPUT=$TRACE_DIR/funcs-in.csv
	else
		TRACE_INPUT=$TRACE_DIR/in.csv
	fi
fi

if [[ -z $TRACE_METADATA ]]; then
	if [[ -f $TRACE_DIR/funcs-meta.csv ]]; then
		TRACE_METADATA=$TRACE_DIR/funcs-meta.csv
	else
		TRACE_METADATA=$TRACE_DIR/meta.csv
	fi
fi

command -v jq >/dev/null || die "jq is required"
command -v python3 >/dev/null || die "python3 is required"
require_file "$WORKER_BIN"
require_file "$LOAD_GEN_BIN"
require_file "$WORKER_CLI_BIN"
require_file "$WORKER_CONFIG"
require_file "$TRACE_INPUT"
require_file "$TRACE_METADATA"
if [[ -n $DOMAINS_FILE ]]; then
	require_file "$DOMAINS_FILE"
fi

if [[ $LOAD_TYPE == functions ]]; then
	require_file "$FUNCTION_DATA"
elif [[ $LOAD_TYPE != lookbusy ]]; then
	die "--load-type must be functions or lookbusy"
fi

if pgrep -af '[i]luvatar_worker' >/dev/null; then
	die "an iluvatar_worker process is already running"
fi

mkdir -p "$RESULTS_DIR"
RESULTS_DIR=$(realpath "$RESULTS_DIR")
ORCHESTRATION_LOG=$RESULTS_DIR/orchestration.log
WORKER_STDOUT=$RESULTS_DIR/worker_stdout.log
LOAD_GEN_LOG=$RESULTS_DIR/load_gen.log
WORKER_LOG_DIR=$(jq -r '.logging.directory // empty' "$WORKER_CONFIG")

BASE_WORKER_CONFIG=$WORKER_CONFIG
WORKER_CONFIG=$RESULTS_DIR/worker_config.json
cp "$BASE_WORKER_CONFIG" "$WORKER_CONFIG"

apply_config_filter() {
	local filter=$1
	shift
	local temporary_config
	temporary_config=$(mktemp "$RESULTS_DIR/worker_config.XXXXXX")
	jq "$@" "$filter" "$WORKER_CONFIG" >"$temporary_config"
	mv "$temporary_config" "$WORKER_CONFIG"
}

for override in "${CONFIG_OVERRIDES[@]}"; do
	[[ $override == *=* ]] || die "invalid --set value (expected PATH=VALUE): $override"
	config_path=${override%%=*}
	config_value=${override#*=}
	[[ -n $config_path ]] || die "empty JSON path in override: $override"
	apply_config_filter \
		'setpath(($config_path | split(".")); (try ($config_value | fromjson) catch $config_value))' \
		--arg config_path "$config_path" \
		--arg config_value "$config_value"
done

if [[ -n $DOMAINS_FILE ]]; then
	apply_config_filter \
		'.fineloadbalancing.preallocated_groups.groups = $domains[0]' \
		--slurpfile domains "$DOMAINS_FILE"
fi
if [[ -n $TIMESLICE_MS ]]; then
	apply_config_filter \
		'(.fineloadbalancing.preallocated_groups.groups[] | .ts) = $value' \
		--argjson value "$TIMESLICE_MS"
fi
if [[ -n $DOMAIN_PRIORITY ]]; then
	apply_config_filter \
		'(.fineloadbalancing.preallocated_groups.groups[] | .prio) = $value' \
		--arg value "$DOMAIN_PRIORITY"
fi
if [[ -n $DOMAIN_FIFO ]]; then
	apply_config_filter \
		'(.fineloadbalancing.preallocated_groups.groups[] | .fifo) = $value' \
		--argjson value "$DOMAIN_FIFO"
fi

if [[ -z $PORT ]]; then
	PORT=$(jq -er '.port' "$WORKER_CONFIG")
fi

cp "$TRACE_INPUT" "$RESULTS_DIR/trace_input.csv"
cp "$TRACE_METADATA" "$RESULTS_DIR/trace_metadata.csv"
if [[ $LOAD_TYPE == functions ]]; then
	cp "$FUNCTION_DATA" "$RESULTS_DIR/function_data.json"
fi

stop_worker() {
	if [[ $WORKER_STOPPED == false ]] && kill -0 "$WORKER_PID" 2>/dev/null; then
		message "Stopping worker" | tee -a "$ORCHESTRATION_LOG"
		sudo kill -INT "$WORKER_PID" 2>/dev/null || true
		for _ in $(seq 1 10); do
			kill -0 "$WORKER_PID" 2>/dev/null || break
			sleep 1
		done
		if kill -0 "$WORKER_PID" 2>/dev/null; then
			sudo kill -TERM "$WORKER_PID" 2>/dev/null || true
		fi
		wait "$WORKER_PID" 2>/dev/null || true
	fi
	WORKER_STOPPED=true
}

collect_worker_logs() {
	if [[ -n $WORKER_LOG_DIR ]] && sudo test -d "$WORKER_LOG_DIR"; then
		mkdir -p "$RESULTS_DIR/worker_logs"
		sudo cp -a "$WORKER_LOG_DIR/." "$RESULTS_DIR/worker_logs/"
		sudo chown -R "$(id -u):$(id -g)" "$RESULTS_DIR/worker_logs"
	fi
}

clean_worker() {
	message "Cleaning worker state" | tee -a "$ORCHESTRATION_LOG"
	sudo "$WORKER_BIN" -c "$WORKER_CONFIG" clean >>"$ORCHESTRATION_LOG" 2>&1
}

cleanup() {
	status=$?
	stop_worker
	collect_worker_logs
	if [[ $CLEAN_AFTER == true ]]; then
		clean_worker || true
	fi
	exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

sudo -v
clean_worker

message "Starting worker" | tee -a "$ORCHESTRATION_LOG"
sudo "$WORKER_BIN" -c "$WORKER_CONFIG" >"$WORKER_STDOUT" 2>&1 &
WORKER_PID=$!
WORKER_STOPPED=false

ready=false
for _ in $(seq 1 "$START_TIMEOUT"); do
	if ! kill -0 "$WORKER_PID" 2>/dev/null; then
		die "worker exited before becoming ready; see $WORKER_STDOUT"
	fi
	if "$WORKER_CLI_BIN" --host "$HOST" --port "$PORT" ping >/dev/null 2>&1; then
		ready=true
		break
	fi
	sleep 1
done
$ready || die "worker did not become ready within $START_TIMEOUT seconds"

message "Running local trace" | tee -a "$ORCHESTRATION_LOG"
date +%s >"$RESULTS_DIR/trace_start_time_including_prewarm.txt"
load_command=(
	"$LOAD_GEN_BIN" trace
	--input-csv "$TRACE_INPUT"
	--metadata-csv "$TRACE_METADATA"
	--port "$PORT"
	--host "$HOST"
	--out-folder "$RESULTS_DIR"
	--target worker
	--setup live
	--load-type "$LOAD_TYPE"
	--prewarms "$PREWARMS"
	--max-prewarms "$MAX_PREWARMS"
)
if [[ $LOAD_TYPE == functions ]]; then
	load_command+=(--function-data "$FUNCTION_DATA")
fi

set +e
"${load_command[@]}" 2>&1 | tee "$LOAD_GEN_LOG"
load_status=${PIPESTATUS[0]}
set -e
date +%s >"$RESULTS_DIR/trace_end_time.txt"

stop_worker
collect_worker_logs
if [[ $CLEAN_AFTER == true ]]; then
	clean_worker
	CLEAN_AFTER=false
fi

message "Post-processing results" | tee -a "$ORCHESTRATION_LOG"
if [[ -n $POSTPROCESS_SCRIPT ]]; then
	require_file "$POSTPROCESS_SCRIPT"
	"$POSTPROCESS_SCRIPT" -rdir "$RESULTS_DIR"
else
	result_csv=$(find "$RESULTS_DIR" -maxdepth 1 -type f -name 'output-*.csv' ! -name '*failed*' | sort | head -1)
	[[ -n $result_csv ]] || die "load generator produced no output CSV in $RESULTS_DIR"
	python3 - "$result_csv" "$RESULTS_DIR/summary.csv" "$RESULTS_DIR/failed_invocations.csv" <<'PY'
import csv
import math
import statistics
import sys
from collections import defaultdict

source, summary_path, failures_path = sys.argv[1:]
with open(source, newline="") as source_file:
    rows = list(csv.DictReader(source_file))

def succeeded(row):
    return row.get("success", "").lower() == "true"

def percentile(values, fraction):
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]

groups = defaultdict(list)
for row in rows:
    groups[row.get("function_name", "unknown")].append(row)

columns = [
    "function_name", "total", "successes", "failures", "cold_successes",
    "warm_successes", "mean_e2e_us", "p50_e2e_us", "p95_e2e_us",
    "p99_e2e_us", "mean_worker_duration_us",
]
with open(summary_path, "w", newline="") as summary_file:
    writer = csv.DictWriter(summary_file, fieldnames=columns)
    writer.writeheader()
    for function_name, function_rows in sorted(groups.items()):
        successful = [row for row in function_rows if succeeded(row)]
        e2e = [int(row["e2e_duration_us"]) for row in successful]
        worker = [int(row["worker_duration_us"]) for row in successful]
        writer.writerow({
            "function_name": function_name,
            "total": len(function_rows),
            "successes": len(successful),
            "failures": len(function_rows) - len(successful),
            "cold_successes": sum(row.get("was_cold", "").lower() == "true" for row in successful),
            "warm_successes": sum(row.get("was_cold", "").lower() != "true" for row in successful),
            "mean_e2e_us": round(statistics.fmean(e2e), 2) if e2e else 0,
            "p50_e2e_us": percentile(e2e, 0.50),
            "p95_e2e_us": percentile(e2e, 0.95),
            "p99_e2e_us": percentile(e2e, 0.99),
            "mean_worker_duration_us": round(statistics.fmean(worker), 2) if worker else 0,
        })

with open(failures_path, "w", newline="") as failures_file:
    writer = csv.DictWriter(failures_file, fieldnames=rows[0].keys() if rows else [])
    if rows:
        writer.writeheader()
        writer.writerows(row for row in rows if not succeeded(row))

print(f"requests={len(rows)} successes={sum(map(succeeded, rows))} failures={sum(not succeeded(row) for row in rows)}")
print(f"summary={summary_path}")
PY
fi

message "Experiment complete: $RESULTS_DIR" | tee -a "$ORCHESTRATION_LOG"
exit "$load_status"
