# Test plan

## hzga16-po2-det-domain=4

```sh
python3 run_experiment.py --trace traces/hzga-16-28-19-9-5-4min.csv --metadata traces/hzga-16-28-19-9-5-4min-metadata.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name hzga16-po2-det-domain=4 --purpose "Measure deterministic power-of-two scheduling on hzga-16 with four domains"
```

Hypothesis: deterministic power-of-two assignment across four domains improves weighted warm latency and/or per-function tail latency on hzga-16 relative to the previous policy run.

Results: 5,201/5,201 invocations succeeded; 46 cold starts; 5,155 warm. Warm invocation-weighted E2E mean 120.524 ms, p95 316.319 ms, p99 324.364 ms; mean execution 111.317 ms. No profiler data. `cpu_sched.py` used the approximate `load_gen.log` run window; drain time is unavailable because a second cleanup pass overwrote the original worker log with cleanup-only entries. Local Ansible cleanup now uses sudo, and cleanup exceptions no longer trigger a destructive second log copy. Result: `results/20261119-011924-hzga16-po2-det-domain=4/`; details in `experiment-log.jsonl` (run `f3ceab1b4ebc`).
