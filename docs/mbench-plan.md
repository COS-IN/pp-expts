# Per-func microbenchmarks 

## h-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/h.csv --metadata traces/four-functions-metadata.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' --set container_resources.cpu_resource.count=4 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name h-policy-hash-cpu4-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```

Hypothesis: all `hello` invocations map to one stable domain under FQDN hashing, while the worker runs with four CPU resources and four FineSched domains.

Results: completed (run ID `785b334bc44d`): 10,608/10,608 succeeded, 4 cold starts. All 10,608 assignments selected domain 1. Invocation-weighted warm mean E2E was 8.719 ms (p95 11.689 ms, p99 14.358 ms); mean execution was 0.002 ms. See `results/20261121-004509-h-policy-hash-cpu4-d4/analysis/analysis.md` and `experiment-log.jsonl`. An earlier hzga-mmpp-2 attempt was stopped when the requested trace changed; it produced no invocation CSV, so latency was unavailable.

## z-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/z.csv --metadata traces/hzga-16-meta.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' --set container_resources.cpu_resource.count=4 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name z-policy-hash-cpu4-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```

## z-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/z.csv --metadata traces/hzga-16-meta.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' --set container_resources.cpu_resource.count=8 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name z-policy-hash-cpu8-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```

## z-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/z.csv --metadata traces/hzga-16-meta.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' --set container_resources.cpu_resource.count=12 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name z-policy-hash-cpu12-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```

## z-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/z.csv --metadata traces/hzga-16-meta.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' --set container_resources.cpu_resource.count=16 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name z-policy-hash-cpu16-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```

## z-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/z.csv --metadata traces/hzga-16-meta.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' --set container_resources.cpu_resource.count=20 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name z-policy-hash-cpu20-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```


## z-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/z.csv --metadata traces/hzga-16-meta.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' \
--set container_resources.cpu_resource.count=4 \
--set fineloadbalancing.preallocated_groups.domain_count=4 \
--set fineloadbalancing.wc_metrics_enabled=true \
--profile \
--prewarms 1 --name z-cpu4-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```
## z-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/z.csv --metadata traces/hzga-16-meta.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' \
--set container_resources.cpu_resource.count=16 \
--set fineloadbalancing.preallocated_groups.domain_count=4 \
--set fineloadbalancing.wc_metrics_enabled=true \
--profile \
--prewarms 1 --name z-cpu16-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```

## z-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/z.csv --metadata traces/hzga-16-meta.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' \
--set container_resources.cpu_resource.count=8 \
--set fineloadbalancing.preallocated_groups.domain_count=4 \
--set fineloadbalancing.wc_metrics_enabled=true \
--profile \
--prewarms 1 --name z-cpu8-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```

## z-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/z.csv --metadata traces/hzga-16-meta.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' \
--set container_resources.cpu_resource.count=12 \
--set fineloadbalancing.preallocated_groups.domain_count=4 \
--set fineloadbalancing.wc_metrics_enabled=true \
--profile \
--prewarms 1 --name z-cpu12-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```
