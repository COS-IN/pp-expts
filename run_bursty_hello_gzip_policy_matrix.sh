#!/usr/bin/env bash
set -Eeuo pipefail

script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
trace_specs=(
    "hello|$script_dir/traces/bursty-hello-16-64a.csv|$script_dir/traces/bursty-hello-16-64a-metadata.csv"
    "gzip|$script_dir/traces/bursty-gzip_compression-16-64a.csv|$script_dir/traces/bursty-gzip_compression-16-64a-metadata.csv"
)
results_root="$script_dir/results/bursty-hello-gzip-policy-matrix-$(date +%Y%m%d-%H%M%S)"
policy_only=""
trace_only=""
burst_threshold="0.8"
noninteractive_sudo=0
allow_image_pulls=0
perf_events=task-clock,cycles,instructions,cache-references,cache-misses,branches,branch-misses,context-switches,cpu-migrations

usage() {
    cat <<EOF
Usage: $(basename "$0") [options]

Run CFS, CHBL, and five PO2 variants with 4 domains against the hello and
gzip_compression class-wide bursty traces (14 runs total). Collect system-wide
perf and turbostat data, then print and save aggregate and per-function tables.

Options:
  --results-root DIR       Results directory (default: timestamped under results/)
  --policy-only NAME       Run one dispatch policy on both burst traces
  --trace-only NAME        Run only hello or gzip_compression trace
  --burst-threshold VALUE  PELT threshold for power_of_two_det_burst (0 to 1; default: 0.8)
  --allow-image-pulls      Check Docker Hub even when an image tag is cached
  --noninteractive-sudo    Use sudo -n for profilers
  -h, --help               Show this help
EOF
}
while (($#)); do
    case "$1" in
        --results-root) results_root=$2; shift 2 ;;
        --policy-only) policy_only=$2; shift 2 ;;
        --trace-only) trace_only=$2; shift 2 ;;
        --burst-threshold) burst_threshold=$2; shift 2 ;;
        --allow-image-pulls) allow_image_pulls=1; shift ;;
        --noninteractive-sudo) noninteractive_sudo=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) printf 'unknown option: %s\n' "$1" >&2; usage >&2; exit 2 ;;
    esac
done

for trace_spec in "${trace_specs[@]}"; do
    IFS='|' read -r trace_label trace_file metadata_file <<<"$trace_spec"
    [[ -f $trace_file ]] || { printf 'trace not found: %s\n' "$trace_file" >&2; exit 1; }
    [[ -f $metadata_file ]] || { printf 'metadata not found: %s\n' "$metadata_file" >&2; exit 1; }
done
results_root=$(realpath -m -- "$results_root")
[[ ! -e $results_root ]] || { printf 'results path already exists: %s\n' "$results_root" >&2; exit 1; }

runner="$script_dir/run_experiment.py"
config_diff="$script_dir/config_json_diff.py"
cfs_config="$script_dir/configurations/local-cfs.json"
po2_config="$script_dir/configurations/po2.json"
chbl_config="$script_dir/configurations/chbl.json"
worker_bin="$script_dir/iluvatar-faas/src/Ilúvatar/target/debug/iluvatar_worker"
loadgen_bin="$script_dir/iluvatar-faas/src/Ilúvatar/target/debug/iluvatar_load_gen"
analysis_dir="$script_dir/iluvatar-faas/scripts/analysis"
for file in "$runner" "$config_diff" "$cfs_config" "$po2_config" "$chbl_config"; do
    [[ -f $file ]] || { printf 'required file not found: %s\n' "$file" >&2; exit 1; }
done
for binary in "$worker_bin" "$loadgen_bin"; do
    [[ -x $binary ]] || { printf 'built binary missing or not executable: %s (build it separately before running experiments)\n' "$binary" >&2; exit 1; }
done
for command in python3 jq sudo perf turbostat; do
    command -v "$command" >/dev/null 2>&1 || { printf 'required command not found: %s\n' "$command" >&2; exit 1; }
done
python3 - "$burst_threshold" <<'PY'
import math, sys
try:
    value = float(sys.argv[1])
except ValueError:
    raise SystemExit('burst threshold must be a number between 0 and 1')
if not math.isfinite(value) or not 0 <= value <= 1:
    raise SystemExit('burst threshold must be a number between 0 and 1')
PY

policies=(
    "po2-deterministic-burst-d4|power_of_two_det_burst|$po2_config|4"
    "cfs|cfs|$cfs_config|0"
    "chbl-d4|chbl|$chbl_config|4"
    "po2-random-nopeek-d4|power_of_two_rand|$po2_config|4"
    "po2-deterministic-nopeek-d4|power_of_two_det|$po2_config|4"
    "po2-random-peek-d4|power_of_two_peek|$po2_config|4"
    "po2-deterministic-peek-d4|power_of_two_peek_det|$po2_config|4"
)
experiments=()
for policy_spec in "${policies[@]}"; do
    IFS='|' read -r label policy base_config domains <<<"$policy_spec"
    if [[ -n $policy_only && $policy != "$policy_only" ]]; then
        continue
    fi
    for trace_spec in "${trace_specs[@]}"; do
        IFS='|' read -r trace_label trace_file metadata_file <<<"$trace_spec"
        if [[ -n $trace_only && $trace_label != "$trace_only" ]]; then
            continue
        fi
        experiments+=("$trace_label|$trace_file|$metadata_file|$label|$policy|$base_config|$domains")
    done
done
if ((${#experiments[@]} == 0)); then
    printf 'unknown dispatch policy for --policy-only: %s\n' "$policy_only" >&2
    exit 2
fi
printf 'Run plan (%s experiments):\n' "${#experiments[@]}"
index=0
for experiment in "${experiments[@]}"; do
    IFS='|' read -r trace_label trace_file metadata_file label policy base_config domains <<<"$experiment"
    index=$((index + 1))
    if [[ $policy == cfs ]]; then
        printf '  %2d. %s-%s: basic CFS without FineSched\n' "$index" "$trace_label" "$label"
    else
        printf '  %2d. %s-%s: %s, %s domains\n' "$index" "$trace_label" "$label" "$policy" "$domains"
    fi
done
if [[ -n $trace_only ]]; then
    printf '  Trace:   %s class-wide burst\n' "$trace_only"
else
    printf '  Traces:  hello and gzip_compression class-wide bursts\n'
fi
printf '  Results: %s\n' "$results_root"
printf '  Burst policy PELT threshold: %s\n' "$burst_threshold"
((allow_image_pulls)) || printf '  Images: reuse cached images; pull only if an image is missing\n'
printf '  Binaries: use existing worker and load generator; no build or host setup\n'
sudo_run() {
    if ((noninteractive_sudo)); then sudo -n "$@"; else sudo "$@"; fi
}
if ((noninteractive_sudo)); then sudo -n true; else sudo -v; fi
((noninteractive_sudo)) || true
(while sleep 60; do sudo -n -v || exit; done) &
sudo_keepalive_pid=$!
trap 'kill "$sudo_keepalive_pid" 2>/dev/null || true' EXIT

mkdir -p "$results_root"
results_root=$(realpath -- "$results_root")
cp -- "$0" "$results_root/reproduce.sh"
manifest="$results_root/sweep_runs.csv"
printf 'case,policy,domain_count,trace,metadata,config,result_dir\n' >"$manifest"

run_case() {
    local trace_label=$1 trace_file=$2 metadata_file=$3 label=$4 policy=$5 domains=$6 base_config=$7
    local case_label="$trace_label-$label"
    local result_dir="$results_root/$case_label" config="$results_root/$case_label/worker-config.json" status
    mkdir -p "$result_dir"
    if [[ $policy == cfs ]]; then
        cp -- "$base_config" "$config"
    else
        jq --arg policy "$policy" --argjson domains "$domains" \
            '.fineloadbalancing.dispatchpolicy = $policy | .fineloadbalancing.preallocated_groups.domain_count = $domains' \
            "$base_config" >"$config"
        if [[ $policy == power_of_two_det_burst ]]; then
            jq --argjson threshold "$burst_threshold" \
                '.fineloadbalancing.power_of_two_det_burst_threshold = $threshold' \
                "$config" >"$config.tmp"
            mv -- "$config.tmp" "$config"
        fi
    fi
    if ((!allow_image_pulls)); then
        jq '.container_resources.docker_config.avoid_pull = true' "$config" >"$config.tmp"
        mv -- "$config.tmp" "$config"
    fi
    if [[ $policy != cfs ]]; then
        python3 "$config_diff" "$cfs_config" "$config" "$result_dir/config-diff-cfs-vs-run.json" \
            --before-label CFS --after-label "$label"
    fi
    printf '%s,%s,%s,%s,%s,%s,%s\n' "$case_label" "$policy" "$domains" "$trace_file" "$metadata_file" "$config" "$result_dir" >>"$manifest"
    printf '\nRunning %s\n  trace: %s\n  result: %s\n' "$case_label" "$trace_file" "$result_dir"
    if python3 "$runner" --profile --trace "$trace_file" --metadata "$metadata_file" --config "$config" --results "$result_dir"; then
        status=0
    else
        status=$?
    fi
    ((status == 0)) || { printf 'run failed: %s (status %s)\n' "$label" "$status" >&2; return "$status"; }
    python3 "$analysis_dir/cpu_sched.py" "$result_dir" --output-dir "$result_dir/profile-analysis" >/dev/null
    python3 - "$result_dir" <<'PY'
import csv, statistics, sys
from collections import defaultdict
from pathlib import Path

result_dir = Path(sys.argv[1])
files = sorted(result_dir.glob('output-*.csv'))
if len(files) != 1:
    raise SystemExit(f'expected one invocation output CSV in {result_dir}, found {len(files)}')
per_function = defaultdict(list)
with files[0].open(newline='') as stream:
    for row in csv.DictReader(stream):
        if row.get('success', '').lower() != 'true' or row.get('was_cold', '').lower() != 'false':
            continue
        per_function[row['function_name']].append(float(row['e2e_duration_us']) / 1000.0)

print('Performance summary (successful warm invocations, E2E latency):')
if not per_function:
    print('  No successful warm invocations')
else:
    values = [value for samples in per_function.values() for value in samples]
    print(f'  Weighted mean function latency: {statistics.fmean(values):.2f} ms (n={len(values)})')
    print('  Per-function average latency:')
    for function, samples in sorted(per_function.items()):
        print(f'    {function}: {statistics.fmean(samples):.2f} ms (n={len(samples)})')
PY
}

for experiment in "${experiments[@]}"; do
    IFS='|' read -r trace_label trace_file metadata_file label policy base_config domains <<<"$experiment"
    run_case "$trace_label" "$trace_file" "$metadata_file" "$label" "$policy" "$domains" "$base_config"
done

python3 - "$results_root" "$analysis_dir" <<'PY'
import csv, json, math, statistics, sys
from collections import defaultdict
from pathlib import Path
root=Path(sys.argv[1])
sys.path.insert(0,sys.argv[2])
from plot_hzga_trace_comparison import warm_invocations

def p95(values):
    ordered=sorted(values)
    return ordered[max(0,math.ceil(.95*len(ordered))-1)]

aggregate=[]
per_function=[]
with (root/'sweep_runs.csv').open(newline='') as source:
    runs=list(csv.DictReader(source))
for run in runs:
    directory=Path(run['result_dir'])
    files=list(directory.glob('output-*.csv'))
    if len(files)!=1:
        raise RuntimeError(f'expected one output CSV in {directory}, found {len(files)}')
    with files[0].open(newline='') as source:
        rows=list(csv.DictReader(source))
    successful=[r for r in rows if r.get('success','').lower()=='true']
    warm=[r for r in successful if r.get('was_cold','').lower()=='false']
    warm_rows,queue=warm_invocations(directory)
    groups=defaultdict(lambda:defaultdict(list))
    all_metrics=defaultdict(list)
    for row in warm:
        e=float(row['e2e_duration_us'])/1000
        worker=float(row['worker_duration_us'])/1000
        execution=float(row['code_duration_sec'])*1000
        q=queue[row['tid']]
        metrics={'e2e_ms':e,'queue_ms':q,'execution_ms':execution,
                 'worker_overhead_ms':worker-execution,'other_e2e_ms':e-q-worker}
        for metric,value in metrics.items():
            groups[row['function_name']][metric].append(value)
            all_metrics[metric].append(value)
    config=json.loads((directory/'worker_config.json').read_text()).get('fineloadbalancing')
    policy=(config or {}).get('dispatchpolicy','cfs')
    domains=(config or {}).get('preallocated_groups',{}).get('domain_count',0)
    item={'case':run['case'],'policy':policy,'domains':domains,
          'requests':len(rows),'successes':len(successful),'warm_n':len(warm)}
    for metric,values in all_metrics.items():
        item['mean_'+metric]=statistics.fmean(values)
        item['p95_'+metric]=p95(values)
    aggregate.append(item)
    for function,metrics in sorted(groups.items()):
        detail={'case':run['case'],'policy':policy,'domains':domains,
                'function':function,'warm_n':len(metrics['e2e_ms'])}
        for metric,values in metrics.items():
            detail['mean_'+metric]=statistics.fmean(values)
            detail['p95_'+metric]=p95(values)
        per_function.append(detail)

out=root/'comparison'
out.mkdir(exist_ok=True)
agg_fields=['case','policy','domains','requests','successes','warm_n']
agg_fields += [stat+'_'+metric for metric in ('e2e_ms','queue_ms','execution_ms','worker_overhead_ms','other_e2e_ms') for stat in ('mean','p95')]
with (out/'aggregate.csv').open('w',newline='') as stream:
    writer=csv.DictWriter(stream,fieldnames=agg_fields); writer.writeheader(); writer.writerows(aggregate)
func_fields=['case','policy','domains','function','warm_n']
func_fields += [stat+'_'+metric for metric in ('e2e_ms','queue_ms','execution_ms','worker_overhead_ms','other_e2e_ms') for stat in ('mean','p95')]
with (out/'per_function.csv').open('w',newline='') as stream:
    writer=csv.DictWriter(stream,fieldnames=func_fields); writer.writeheader(); writer.writerows(per_function)

lines=['# Bursty hello and gzip_compression policy matrix','',
'Queue wait is worker queue insertion-to-dequeue time. Function execution is code_duration_sec; worker overhead is worker duration minus code duration; other E2E is the residual after queue wait and worker duration. Latencies use successful warm invocations.','',
'## Aggregate table','',
'| Case | Policy | Domains | Requests | Successes | E2E mean / p95 ms | Queue mean / p95 ms | Exec mean / p95 ms |',
'|---|---|---:|---:|---:|---:|---:|---:|']
for item in aggregate:
    lines.append(f"| {item['case']} | {item['policy']} | {item['domains']} | {item['requests']} | {item['successes']} | {item['mean_e2e_ms']:.2f} / {item['p95_e2e_ms']:.2f} | {item['mean_queue_ms']:.2f} / {item['p95_queue_ms']:.2f} | {item['mean_execution_ms']:.2f} / {item['p95_execution_ms']:.2f} |")
for domains in sorted({item['domains'] for item in aggregate if item['domains']}):
    lines += ['',f'## Per-function E2E, queue, and execution means: {domains} domains','',
              '| Function | Case | E2E mean / p95 ms | Queue mean ms | Exec mean ms |',
              '|---|---|---:|---:|---:|']
    for item in per_function:
        if item['domains']==domains:
            lines.append(f"| {item['function']} | {item['case']} | {item['mean_e2e_ms']:.2f} / {item['p95_e2e_ms']:.2f} | {item['mean_queue_ms']:.2f} | {item['mean_execution_ms']:.2f} |")
if any(item['case']=='cfs' for item in per_function):
    lines += ['', '## Per-function CFS baseline', '',
              '| Function | E2E mean / p95 ms | Queue mean ms | Exec mean ms |',
              '|---|---:|---:|---:|']
    for item in per_function:
        if item['case']=='cfs':
            lines.append(f"| {item['function']} | {item['mean_e2e_ms']:.2f} / {item['p95_e2e_ms']:.2f} | {item['mean_queue_ms']:.2f} | {item['mean_execution_ms']:.2f} |")
lines += ['', 'Detailed full timing percentiles are in aggregate.csv and per_function.csv. Each run directory keeps its exact config, invocation output, worker log, perf/turbostat data, and profile-analysis report.','']
(out/'comparison.md').write_text('\n'.join(lines))
(out/'aggregate.json').write_text(json.dumps(aggregate,indent=2)+'\n')
(out/'per_function.json').write_text(json.dumps(per_function,indent=2)+'\n')
print('\n'.join(lines))
PY

printf '\nResults: %s\n' "$results_root"

