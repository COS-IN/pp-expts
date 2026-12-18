# Experiment plan

Keep one compact entry per planned run. Each entry has a one-line command, hypothesis, and results line. `--name` is optional. Give each entry a distinct heading; unnamed entries are correlated with the log by their trace, metadata, worker config, overrides, prewarm count, profiling/analysis settings, and worker revision.

To launch **all runnable entries** in the default plan, run:

```sh
python3 run_experiment.py -p
```

Run-level options supplied to the plan runner, including `--profile`, are
forwarded to every selected entry. For example, `python3 run_experiment.py -p
--profile` profiles each pending run. An entry can also include `--profile` in
its own command when profiling should apply only to that run.

The runner executes each runnable `python3 run_experiment.py ...` command in a `sh` code block, in file order. It skips an entry only when the latest logged run with the same input/config signature is completed; pending, failed, and aborted attempts remain runnable. Changing the policy or another config value creates a different signature even if `--name` is reused. `-p PATH` selects a different plan file (`--plan` is the long form). Add `-f` (`--force-run`) to run selected entries even when their matching signature completed.

To launch **just one entry**, run `python3 run_experiment.py -e HEADING`; this selects the matching plan heading, or `--name` when supplied. Repeat `-e` to select several entries, or combine `-p PATH -e HEADING` for another plan. Add `-d` (`--dry-run`) to preview selected configs and result directories. Use `rerun_expt.py` to deliberately repeat the latest logged attempt into a fresh results directory.

To launch the last entry or last several entries in plan order, use `python3 run_experiment.py -l` or `python3 run_experiment.py -l 3`. Add `-f` to include entries whose latest attempt completed, `-d` to preview, or `-p PATH` to select a different plan. Long forms (`--latest`, `--force-run`, `--dry-run`, `--plan`) are also supported.

Preview a single exact command by appending `--dry-run`; this prints the resolved worker config, anticipated results directory, and any previous matching run without launching the worker or writing a result.

The runner defaults to `--prewarms 1`. The effective prewarm count is recorded in `experiment-log.jsonl` and included in dry-run output and prior-run matching; use `--prewarms 0` to disable it. Without `--name`, result directories use a timestamp prefix followed by an abbreviated trace label, config name, and override values. The log records the full trace/config identity and a config signature for matching.

The load generator skips the large full-invocation JSON by default. Add `--keep-full-json` to a run command to retain it for debugging or the older package parser.

## chbl-domain=4

```sh
python3 run_experiment.py --trace traces/ff-5mins-2x.csv --metadata traces/four-functions-metadata.csv --config configurations/chbl.json --set fineloadbalancing.preallocated_groups.domain_count=4 --name chbl-domain=4 --purpose "Test whether four domains improve weighted latency"
```

Hypothesis: four CHBL domains reduce weighted warm latency compared with the previous configuration.

Results: pending. See `experiment-log.jsonl` for the run ID, result directory, and analyzed summary.

## bursty-hello-phase-po2-peek-det-d4-20261119

```sh
python3 run_experiment.py --trace traces/bursty-hello-16-64a.csv --metadata traces/bursty-hello-16-64a-metadata.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --name bursty-hello-phase-po2-peek-det-d4-20261119 --purpose "Compare detected CPU workload phases with per-second arrival-rate bursts using deterministic PO2 peek"
```

Hypothesis: queue-derived `Low`/`High`/`Bursty` decisions will change near the burst trace's high-arrival-rate interval; relate sampled phase logs to the trace's per-second invocation rate and sampled FineSched utilization where available.

Results: completed. 7,195/7,195 requests succeeded. All 654 sampled phases were `Low`; the 60-second burst plateau averaged 56.1 requests/s versus 24.2 before/after (2.32x), yet queued work peaked at 2 invocations / 0.377 s, far below the 48-item / 48-second thresholds. Core-metrics sampling was unavailable, so this establishes low queue backlog during the offered-rate burst, not low CPU utilization. See `results/20261119-074725-bursty-hello-phase-po2-peek-det-d4-20261119/analysis/workload-phase-arrival-alignment.md` and `experiment-log.jsonl` (run ID `a1ca7d034f1d`).

## hzga-mmpp-cpu006-po2-peek-det-d4-20261120

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-r20-d08-b25-cpu006-5min.csv --metadata traces/hzga-4-28-19-9-5-1min-metadata.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --name hzga-mmpp-cpu006-po2-peek-det-d4-20261120 --purpose "Measure deterministic PO2 peek under the five-minute low-load MMPP trace"
```

Hypothesis: the prior deterministic PO2-peek setup can be measured under a 5-minute, approximately 25 requests/s MMPP workload while keeping config and prewarming constant.

Results: completed on retry (run ID `501d1c996141`): 7,578/7,578 succeeded, 15 cold starts. Invocation-weighted warm mean latency was 12.979 ms E2E and 4.577 ms execution. FineSched core metrics were unavailable because the reader could not be opened. The first attempt failed before dispatch because the generated metadata set an invalid explicit `chosen_name` for `503.graph-bfs`; the retry used the original runtime metadata file. See `results/20261120-002425-hzga-mmpp-cpu006-po2-peek-det-d4-20261120/analysis/analysis.md` and `experiment-log.jsonl`.

## New entry template

```text
python3 run_experiment.py --trace path/to/trace.csv --metadata path/to/trace-metadata.csv --config configurations/EXPERIMENT.json --purpose "Question or hypothesis"
```

Hypothesis: ...

Results: pending.

## hzga-mmpp-4-4-cold-wave-cpu24-d4-beta0p5-knee1p05

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-4.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=1.05 --prewarms 1 --name hzga-mmpp-4-4-cold-wave-cpu24-d4-beta0p5-knee1p05 --purpose "Validate cold-start wave coalescing with 24 CPUs against the matching 24-CPU CFS run"
```

Hypothesis: three-state cold-wave coalescing will reduce cold invocations toward the matching CFS result while preventing failures; `welfare_beta=0.5` and `rho_knee=1.05` test the requested pricing tunables.

Results: pending.

### Bursty-hello-1-16-64 phase detection — 2026-11-19 08:14–08:20 EST

- Command: `python3 run_experiment.py --trace traces/bursty-hello-1-16-64.csv --metadata traces/bursty-hello-1-16-64-metadata.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --name bursty-hello-1-16-64-phase-po2-peek-det-d4-20261119 --purpose "Compare detected CPU workload phases with per-second arrival-rate bursts using deterministic PO2 peek"`
- Hypothesis: compare queue-derived phase labels against offered rate and CPU utilization, holding the preceding run's policy settings constant while changing from the `bursty-hello-16-64a` trace.
- Result: completed, 5,200/5,200 successful, 48 cold starts. The trace was nearly stationary: overall 24.1 requests/s, highest rolling 60-second mean 24.6/s (1.02x). All 472 sampled phase decisions were Low. The worker CPU monitor averaged 17.4% busy (17.2% in the highest-rate 60-second interval). FineSched per-core metrics remained unavailable because sched_ext reported disabled even after the bounded startup retry. A single prewarm failed to acquire the Docker creation semaphore, but all trace requests succeeded. Descriptive single run.
- Result directory: `results/20261119-081449-bursty-hello-1-16-64-phase-po2-peek-det-d4-20261119/`.
- Analysis: `analysis/workload-phase-arrival-alignment.md`, `analysis/workload-phase-timeline.png`, `analysis/workload-phase-timeline.svg`, and standard `analysis/analysis.md`.


### Bursty-hello-16-64-0.5 phase detection — 2026-11-19 08:32–08:37 EST

- Command: `python3 run_experiment.py --trace traces/bursty-hello-16-64-0.5.csv --metadata traces/bursty-hello-16-64a-metadata.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --name bursty-hello-16-64-0.5-phase-po2-peek-det-d4-20261119 --purpose "Compare detected CPU workload phases with arrival-rate variation on the 0.5 bursty trace using deterministic PO2 peek"`
- Input preparation: replaced 173 `hello-0` labels with `hello` in the trace CSV as requested; verified that all remaining trace function names have entries in the selected metadata CSV.
- Hypothesis: compare queue-derived phase labels against offered rate and CPU utilization, holding policy settings constant with the preceding trace run.
- Result: completed, 7,195/7,195 successful, 59 cold starts. The highest rolling 60-second rate was 57.2 requests/s (seconds 78–138) versus 24.2 before and 24.0 after. All 654 sampled phases were Low; logged queue backlog peaked at 1 invocation / 0.377 s estimated work. Worker CPU busy averaged 20.0% in the elevated-rate window versus 17.7% before and 17.2% after. FineSched per-core metrics remained unavailable because sched_ext reported disabled after the bounded retry. Weighted warm mean E2E latency was 96.397 ms; execution 86.947 ms. Descriptive single run.
- Result directory: `results/20261119-083201-bursty-hello-16-64-0.5-phase-po2-peek-det-d4-20261119/`. Run ID `7de9f63d647d`.
- Analysis: `analysis/workload-phase-arrival-alignment.md`, `analysis/workload-phase-timeline.png`, `analysis/workload-phase-timeline.svg`, and standard `analysis/analysis.md`.


### Bursty-pyaes-16-64a phase detection — 2026-11-19 08:48–08:53 EST

- Command: `python3 run_experiment.py --trace traces/bursty-pyaes-16-64a.csv --metadata traces/bursty-pyaes-16-64a-metadata.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --name bursty-pyaes-16-64a-phase-po2-peek-det-d4-20261119 --purpose "Compare workload-phase predictions with offered load and CPU during the pyaes bursty workload"`
- Hypothesis: compare queue-derived phase decisions with the pyaes trace's offered-rate burst and CPU utilization, holding the prior policy/configuration constant.
- Result: completed; 5,560/5,562 successes, 2 failed invocations, 77 cold starts. 505 sampled phase/rationale records were all Low. The highest 60-second rate (seconds 77–137) averaged 30.3 requests/s, 1.26x the 24.0 requests/s pre/post baseline; worker CPU busy averaged 27.3% in that interval versus 18.0% before and 17.6% after. FineSched BPF metrics unavailable because sched_ext reported disabled. Two container starts failed with Docker creation semaphore errors. Warm mean latency: 141.474 ms E2E, 131.767 ms execution. Descriptive single run.
- Result directory: `results/20261119-084806-bursty-pyaes-16-64a-phase-po2-peek-det-d4-20261119/`; run ID `9743797d731e`.
- Analysis: `analysis/workload-phase-arrival-alignment.md`, `analysis/workload-phase-timeline.png`, `analysis/workload-phase-timeline.svg`, and standard `analysis/analysis.md`.


### HZGA-32 phase detection with PO2 deterministic peek — 2026-11-19 09:05–09:11 EST

- Command: `python3 run_experiment.py --trace traces/hzga-32-28-19-9-5-4min.csv --metadata traces/hzga-32-28-19-9-5-4min-metadata.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --name hzga32-phase-po2-peek-det-d4-20261119 --purpose "Compare FineSched workload-phase detection with offered rate and CPU on hzga-32"`
- Hypothesis: compare queue-derived phase decisions with offered request rate and CPU utilization on the hzga-32 trace, holding the policy settings constant with the recent bursty runs.
- Result: completed; 10,556/10,556 succeeded, 94 cold starts. All 959 sampled phase decisions were Low. The trace was nearly steady at 48.9 requests/s overall; the highest 60-second mean was 50.0/s (1.02x), with rates averaging 48.9 before and 45.0 after. Queue backlog peaked at 2 invocations / 0.372 s estimated work. Worker CPU busy averaged 32.9% overall and 31.9% during the highest-rate window. FineSched per-core metrics unavailable because sched_ext reported disabled after reader retry. Warm mean latency 134.262 ms E2E and 124.203 ms execution. Descriptive single run.
- Result directory: `results/20261119-090551-hzga32-phase-po2-peek-det-d4-20261119/`; run ID `e09ac2f4f7ac`.
- Analysis: `analysis/workload-phase-arrival-alignment.md`, `analysis/workload-phase-timeline.png`, `analysis/workload-phase-timeline.svg`, and standard `analysis/analysis.md`.


### HZGA-64 phase detection with PO2 deterministic peek — 2026-11-19 09:14–09:20 EST

- Command: `python3 run_experiment.py --trace traces/hzga-64-28-19-9-5-4min.csv --metadata traces/hzga-64-28-19-9-5-4min-metadata.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --name hzga64-phase-po2-peek-det-d4-20261119 --purpose "Compare FineSched workload-phase detection with offered rate and CPU on hzga-64"`
- Hypothesis: compare queue-derived phase decisions with offered rate and CPU on the hzga-64 trace, keeping the hzga-32 run's policy settings fixed.
- Result: completed; 20,821/20,823 succeeded, 2 failed, 214 cold starts. Offered rate was nearly steady at 96.4 requests/s overall; highest 60-second mean 98.2/s (1.02x). Worker CPU busy averaged 76.6%. Of 1,893 phase samples, 1,090 were High and 803 Low; none were Bursty. Logged backlog reached 517 invocations / 108.0 s estimated work, above this config's 40-item / 40-second thresholds (20 worker cores × 2). FineSched BPF metrics unavailable because sched_ext reported disabled. Warm mean latency was 1,437.638 ms E2E and 188.973 ms execution. Two container-start attempts failed with Docker creation semaphore errors. Descriptive single run.
- Result directory: `results/20261119-091427-hzga64-phase-po2-peek-det-d4-20261119/`; run ID `7574de457b6f`.
- Analysis: `analysis/workload-phase-arrival-alignment.md`, `analysis/workload-phase-timeline.png`, `analysis/workload-phase-timeline.svg`, and standard `analysis/analysis.md`.

### Testing new bursty 
- Command: `python3 run_experiment.py --trace traces/hzga-mmpp-r20-d08-b25-cpu006-5min.csv --metadata traces/hzga-4-28-19-9-5-1min-metadata.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --name hzga-mmpp-cpu006-po2-peek-det-d4-20261120 --purpose "Measure deterministic PO2 peek under the five-minute low-load MMPP trace"`

## hzga-mmpp-cpu006-chbl-20261120

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-r20-d08-b25-cpu006-5min.csv --metadata traces/hzga-4-28-19-9-5-1min-metadata.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="chbl"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --name hzga-mmpp-cpu006-chbl-20261120 --purpose "Measure CHBL under the five-minute low-load MMPP trace"
```

Hypothesis: compare CHBL with deterministic PO2 peek on the same five-minute low-load MMPP trace, holding the configuration and prewarm count constant.

Results: pending.

## hzga-mmpp-2 

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="chbl"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --name hzga-mmpp-2 --purpose "Measure CHBL under the five-minute low-load MMPP trace"
```

Hypothesis: Testing on another trace with 2x function split 

Results: pending.

## hzga-mmpp-2-policy-cfs

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set fineloadbalancing=null --prewarms 1 --purpose "CFS baseline for the hzga-mmpp-2 scheduler policy sweep"
```

Hypothesis: establish the CFS latency baseline on the latest experiment's trace and metadata with the same worker config and prewarm count; FineSched is disabled for this arm.

Results: pending.

## hzga-mmpp-2-policy-chbl

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="chbl"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --purpose "CHBL arm of the hzga-mmpp-2 scheduler policy sweep"
```

Hypothesis: measure CHBL on the same trace and metadata while preserving the latest experiment's four domains, core-metrics sampling, and prewarm count.

Results: pending; the latest experiment uses this exact input/config signature and may be reused by the plan runner.

## hzga-mmpp-2-policy-power-of-two

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --purpose "Random PO2 arm of the hzga-mmpp-2 scheduler policy sweep"
```

Hypothesis: measure randomized power-of-two dispatch with all other FineSched settings held constant.

Results: pending.

## hzga-mmpp-2-policy-power-of-two-det

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --purpose "Deterministic PO2 arm of the hzga-mmpp-2 scheduler policy sweep"
```

Hypothesis: measure deterministic power-of-two dispatch with all other FineSched settings held constant.

Results: pending.

## hzga-mmpp-2-policy-power-of-two-peek

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --purpose "PO2 peek arm of the hzga-mmpp-2 scheduler policy sweep"
```

Hypothesis: measure power-of-two peek dispatch with all other FineSched settings held constant.

Results: pending.

## hzga-mmpp-2-policy-power-of-two-peek-det

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --prewarms 1 --purpose "Deterministic PO2 peek arm of the hzga-mmpp-2 scheduler policy sweep"
```

Hypothesis: measure deterministic power-of-two peek dispatch with all other FineSched settings held constant.

Results: pending.

## hzga-mmpp-2-policy-chbl-spillover

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="chbl"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --set 'fineloadbalancing.burst_mode="spillover"' --set fineloadbalancing.burst_threshold=0.5 --set fineloadbalancing.burst_probes=2 --prewarms 1 --purpose "CHBL with burst spillover for the hzga-mmpp-2 policy sweep"
```

Hypothesis: measure generic PELT-triggered spillover after CHBL selection, holding the base policy and all other run settings constant.

Results: pending.

## hzga-mmpp-2-policy-power-of-two-spillover

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --set 'fineloadbalancing.burst_mode="spillover"' --set fineloadbalancing.burst_threshold=0.5 --set fineloadbalancing.burst_probes=2 --prewarms 1 --purpose "Random PO2 with burst spillover for the hzga-mmpp-2 policy sweep"
```

Hypothesis: measure generic PELT-triggered spillover after randomized PO2 selection, holding the base policy and all other run settings constant.

Results: pending.

## hzga-mmpp-2-policy-power-of-two-det-spillover

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --set 'fineloadbalancing.burst_mode="spillover"' --set fineloadbalancing.burst_threshold=0.5 --set fineloadbalancing.burst_probes=2 --prewarms 1 --purpose "Deterministic PO2 with burst spillover for the hzga-mmpp-2 policy sweep"
```

Hypothesis: measure generic PELT-triggered spillover after deterministic PO2 selection; alternate-domain probes remain randomized.

Results: pending.

## hzga-mmpp-2-policy-power-of-two-peek-spillover

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --set 'fineloadbalancing.burst_mode="spillover"' --set fineloadbalancing.burst_threshold=0.5 --set fineloadbalancing.burst_probes=2 --prewarms 1 --purpose "PO2 peek with burst spillover for the hzga-mmpp-2 policy sweep"
```

Hypothesis: measure generic PELT-triggered spillover after PO2 peek selection, holding the base policy and all other run settings constant.

Results: pending.

## hzga-mmpp-2-policy-power-of-two-peek-det-spillover

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'fineloadbalancing.dispatchpolicy="power_of_two_peek_det"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set fineloadbalancing.core_metrics_debug_every=11 --set 'fineloadbalancing.burst_mode="spillover"' --set fineloadbalancing.burst_threshold=0.5 --set fineloadbalancing.burst_probes=2 --prewarms 1 --purpose "Deterministic PO2 peek with burst spillover for the hzga-mmpp-2 policy sweep"
```

Hypothesis: measure generic PELT-triggered spillover after deterministic PO2 peek selection; alternate-domain probes remain randomized.

Results: pending.

## h-policy-hash-cpu4-d4

```sh
python3 run_experiment.py --trace traces/h.csv --metadata traces/four-functions-metadata.csv --config configurations/hash.json --set 'fineloadbalancing.dispatchpolicy="hash"' --set container_resources.cpu_resource.count=4 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name h-policy-hash-cpu4-d4 --purpose "Measure stable single-domain hash dispatch on the hello trace with four CPU resources and four FineSched domains"
```

Hypothesis: all `hello` invocations map to one stable domain under FQDN hashing, while the worker runs with four CPU resources and four FineSched domains.

Results: completed (run ID `785b334bc44d`): 10,608/10,608 succeeded, 4 cold starts. All 10,608 assignments selected domain 1. Invocation-weighted warm mean E2E was 8.719 ms (p95 11.689 ms, p99 14.358 ms); mean execution was 0.002 ms. See `results/20261121-004509-h-policy-hash-cpu4-d4/analysis/analysis.md` and `experiment-log.jsonl`. An earlier hzga-mmpp-2 attempt was stopped when the requested trace changed; it produced no invocation CSV, so latency was unavailable.

## hzga-mmpp-4-2-cfs

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-2.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json  --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "CFS cmp with cong pricing"
```


## hzga-mmpp-4-2-congestion-pricing-cpu4-d4

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-2.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "Test congestion pricing on multi-function bursty trace hzga-mmpp-4-2 with 4 CPU cores and 4 FineSched domains"
```

Hypothesis: Congestion pricing evaluates social tolls and anti-starvation aging on multi-function bursty arrivals across 4 FineSched domains, maintaining work conservation under overload and calibrating supply slopes online.

Results: completed: 12,625/12,625 succeeded, 0 failed, 63 cold starts. Invocation-weighted warm mean E2E: 253.050 ms (execution: 71.399 ms). FineSched domain assignments evenly distributed across all 4 domains (~3,100-3,200 requests per domain). See `results/20261124-053320-hzga-mmpp-4-2-congestion-pricing-cpu4-d4/analysis/analysis.md` and `experiment-log.jsonl`.

## hzga-mmpp-4-2-cfs

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-4.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json  --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "CFS cmp with cong pricing"
```


## hzga-mmpp-4-2-congestion-pricing-cpu4-d4

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-4.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "Test congestion pricing on multi-function bursty trace hzga-mmpp-4-2 with 4 CPU cores and 4 FineSched domains"
```

## hzga-mmpp-4-2-cfs

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-6.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json  --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "CFS cmp with cong pricing"
```


## hzga-mmpp-4-2-congestion-pricing-cpu4-d4

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-6.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "Test congestion pricing on multi-function bursty trace hzga-mmpp-4-2 with 4 CPU cores and 4 FineSched domains"
```


## hzga-mmpp-4-2-cfs

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json  --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "CFS cmp with cong pricing"
```


## hzga-mmpp-4-2-congestion-pricing-cpu4-d4

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-5.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=1.05 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "Test congestion pricing on multi-function bursty trace hzga-mmpp-4-2 with 4 CPU cores and 4 FineSched domains"
```


## hzga-mmpp-4-2-cfs

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json  --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "CFS cmp with cong pricing"
```

## hzga-mmpp-4-2-cfs

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json  --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "CFS cmp with cong pricing"
```

## hzga-mmpp-4-2-cfs

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-7.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json  --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "CFS cmp with cong pricing"
```

## 5-6

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=1.05 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "Test congestion pricing on multi-function bursty trace hzga-mmpp-4-2 with 4 CPU cores and 4 FineSched domains"
```

## 5-7

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-7.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=1.05 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "Test congestion pricing on multi-function bursty trace hzga-mmpp-4-2 with 4 CPU cores and 4 FineSched domains"
```

## 4-4

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-4-4.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"'  --set invocation.congestion_pricing.cold_wave_coalescing=false --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=1.05 --set fineloadbalancing.preallocated_groups.domain_count=4 --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "Test congestion pricing on multi-function bursty trace hzga-mmpp-4-2 with 4 CPU cores and 4 FineSched domains"
```

## 5-6

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=0.8 --set fineloadbalancing.preallocated_groups.domain_count=4   --set invocation.congestion_pricing.cold_wave_coalescing=false --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "Test congestion pricing on multi-function bursty trace hzga-mmpp-4-2 with 4 CPU cores and 4 FineSched domains"
```

## 5-6-rho

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=0.6 --set fineloadbalancing.preallocated_groups.domain_count=4   --set invocation.congestion_pricing.cold_wave_coalescing=false --prewarms 1 --name hzga-mmpp-4-2-congestion-pricing-cpu4-d4 --purpose "Test congestion pricing on multi-function bursty trace hzga-mmpp-4-2 with 4 CPU cores and 4 FineSched domains"
```

## 5-6-rho-control-1p05-current-warmidle

Hypothesis: Restoring `rho_knee=1.05` while keeping the current worker implementation and every workload setting fixed isolates the marginal effect of the 0.8 knee from the WarmIdle domain filter.

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=1.05 --set invocation.congestion_pricing.cold_wave_coalescing=false --prewarms 1 --name hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee1p05-warmidle-control --purpose "Control for rho-knee comparison with current WarmIdle routing; same 5-6 trace, CPU24, four domains, beta 0.5, no cold-wave coalescing, one prewarm" --profile
```

## 5-6-rho0p8-warmidle-direct-admit-1

Hypothesis: With WarmIdle admission decoupled from the marginal-price gate, rho_knee=0.80 can retain price-based selection among warm-ready domains without queueing work when a ready warm container is available. Compare against `20261126-022952` to check that WarmIdle pricing-queue delay and work-conservation overrides fall while the workload and other settings stay fixed.

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=0.80 --set invocation.congestion_pricing.cold_wave_coalescing=false --prewarms 1 --name hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee0p8-warmidle-direct-admit1 --purpose "Re-test rho_knee 0.80 after WarmIdle direct admission fix; same 5-6 trace, CPU24, four domains, beta 0.5, no cold-wave coalescing, one prewarm" --profile
```

## 5-6-rho0p8-warmidle-direct-admit-2

Hypothesis: With WarmIdle admission decoupled from the marginal-price gate, rho_knee=0.80 can retain price-based selection among warm-ready domains without queueing work when a ready warm container is available. Compare against `20261126-022952` to check that WarmIdle pricing-queue delay and work-conservation overrides fall while the workload and other settings stay fixed.

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=1.05 --set invocation.congestion_pricing.cold_wave_coalescing=false --prewarms 1 --name hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee0p8-warmidle-direct-admit2 --purpose "Re-test rho_knee 0.80 after WarmIdle direct admission fix; same 5-6 trace, CPU24, four domains, beta 0.5, no cold-wave coalescing, one prewarm" --profile
```

## hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee1p05-softaff

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=1.05 --set invocation.congestion_pricing.cold_wave_coalescing=false --prewarms 1 --profile --name hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee1p05-softaff --purpose "Controlled comparison of unified soft-affinity ranking_cost scoring and preferred_domain execution on hzga-mmpp-5-6 vs 20261126-032345"
```

Hypothesis: continuous `ranking_cost(d) = rho_d * s_i + overload_toll(d) + C_mig * I[d not in warm_domains]` (`C_mig = 0.05 * t_boot`) with direct `preferred_domain` core reservation will balance `d0..d3` selection counts and reduce `503.graph-bfs` p95 and warm mean E2E compared with `20261126-032345` (`206.737 ms`), then analyze with `python3 iluvatar-faas/scripts/analysis/analyze_congestion_prices.py <result_dir>`.

Results: pending (blocked in sandboxed shell by `PermissionError` on `/tmp/iluvatar/logs`).

## hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee9

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=0.9 --set invocation.congestion_pricing.cold_wave_coalescing=false --prewarms 1 --profile --name hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee9 --purpose "Controlled comparison of unified soft-affinity ranking_cost scoring and preferred_domain execution on hzga-mmpp-5-6 vs 20261126-032345"
```

Hypothesis: continuous `ranking_cost(d) = rho_d * s_i + overload_toll(d) + C_mig * I[d not in warm_domains]` (`C_mig = 0.05 * t_boot`) with direct `preferred_domain` core reservation will balance `d0..d3` selection counts and reduce `503.graph-bfs` p95 and warm mean E2E compared with `20261126-032345` (`206.737 ms`), then analyze with `python3 iluvatar-faas/scripts/analysis/analyze_congestion_prices.py <result_dir>`.

Results: pending (blocked in sandboxed shell by `PermissionError` on `/tmp/iluvatar/logs`).

## hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee9

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-7.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=1.05 --set invocation.congestion_pricing.cold_wave_coalescing=false --prewarms 1 --profile --name hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee9 --purpose "Controlled comparison of unified soft-affinity ranking_cost scoring and preferred_domain execution on hzga-mmpp-5-6 vs 20261126-032345"
```

## hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee9

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-7.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=0.9 --set invocation.congestion_pricing.cold_wave_coalescing=false --prewarms 1 --profile --name hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee9 --purpose "Controlled comparison of unified soft-affinity ranking_cost scoring and preferred_domain execution on hzga-mmpp-5-6 vs 20261126-032345"
```


## hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee1p05-softaff

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/po2.json --set 'invocation.queue_policies.CPU="congestion_pricing"' --set fineloadbalancing.preallocated_groups.domain_count=4 --set container_resources.cpu_resource.count=24 --set invocation.congestion_pricing.welfare_beta=0.5 --set invocation.congestion_pricing.rho_knee=1.05 --set invocation.congestion_pricing.cold_wave_coalescing=false --prewarms 1 --profile --name hzga-mmpp-5-6-cp-cpu24-d4-beta0p5-knee1p05-softaff --purpose "Controlled comparison of unified soft-affinity ranking_cost scoring and preferred_domain execution on hzga-mmpp-5-6 vs 20261126-032345"
```

Hypothesis: continuous `ranking_cost(d) = rho_d * s_i + overload_toll(d) + C_mig * I[d not in warm_domains]` (`C_mig = 0.05 * t_boot`) with direct `preferred_domain` core reservation will balance `d0..d3` selection counts and reduce `503.graph-bfs` p95 and warm mean E2E compared with `20261126-032345` (`206.737 ms`), then analyze with `python3 iluvatar-faas/scripts/analysis/analyze_congestion_prices.py <result_dir>`.



## m24-size-fifo-cfs-hzga-mmpp-5-6

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/m24-size-fifo-cfs.json --prewarms 1 --profile --name m24-size-fifo-cfs-hzga-mmpp-5-6 --purpose "Middleware '24 style size-based FIFO (<=100ms, 8 cpus) + CFS (>100ms, 16 cpus) FineSched tiers via size_fifo_cfs dispatch policy" --results /home/prateeks/code/results/m24-size-fifo-cfs-hzga-mmpp-5-6
```

Hypothesis: short functions (hello, graph-bfs) run FIFO run-to-completion, isolated from long gzip/pyaes under CFS, cutting short-function tails vs. EEVDF baseline.

Results: pending.

## m24-size-fifo-cfs-oc36-hzga-mmpp-5-6

```sh
python3 run_experiment.py --trace traces/hzga-mmpp-5-6.csv --metadata traces/hzga-16-meta.csv --config configurations/m24-size-fifo-cfs.json --set limits.cpu_max=36 --set container_resources.cpu_resource.count=36 --prewarms 1 --profile --name m24-size-fifo-cfs-oc36-hzga-mmpp-5-6 --purpose "Middleware '24 size_fifo_cfs (<=100ms FIFO 8c + >100ms CFS 16c) with 36 concurrent permits on hzga-mmpp-5-6" --results /home/prateeks/code/results/m24-size-fifo-cfs-oc36-hzga-mmpp-5-6
```

Hypothesis: Raising the worker concurrency semaphore from 24 to 36 lets more short and long invocations enter FineSched domains concurrently, reducing dispatcher queue wait compared to 24 permits and improving short-function tails over eevdf-oc36.

Results: pending.

## eevdf-baseline-pcall-bfs-5-6-5

```sh
python3 run_experiment.py --trace traces/pcall-bfs-5-6-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json --prewarms 1 --profile --name pcall-bfs-5-6-5-eevdf-baseline --purpose "EEVDF baseline (24 permits, FCFS) on pcall-bfs-5-6-5 trace" --results /home/prateeks/code/results/eevdf-baseline-pcall-bfs-5-6-5
```

Hypothesis: Measure EEVDF (24 permits, FCFS) baseline latency and bulk-parallel `pcall-503.graph-bfs4` performance on `pcall-bfs-5-6-5.csv`.

Results: pending.

## eevdf-baseline-pcall-bfs-5-6-5-addr0

```sh
python3 run_experiment.py --trace traces/pcall-bfs-5-6-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json --set 'address="0.0.0.0"' --prewarms 1 --profile --name pcall-bfs-5-6-5-eevdf-baseline-addr0 --purpose "EEVDF baseline (24 permits, FCFS, address=0.0.0.0 so pcall container gRPC reaches worker) on pcall-bfs-5-6-5" --results /home/prateeks/code/results/eevdf-baseline-pcall-bfs-5-6-5-addr0
```

Hypothesis: Binding the worker to `0.0.0.0:8079` lets `pcall-503.graph-bfs4` containers connect to the worker over the Docker bridge and execute 4 parallel `503.graph-bfs` child invocations instead of failing gRPC immediately.

Results: pending.

## eevdf-baseline-pcall-bfs-5-6-5-fixed

```sh
python3 run_experiment.py --trace traces/pcall-bfs-5-6-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json --prewarms 1 --profile --name pcall-bfs-5-6-5-eevdf-baseline-fixed --purpose "EEVDF baseline (24 permits, FCFS) on pcall-bfs-5-6-5 after binding 0.0.0.0 in ansible/worker.yml and fail_on_error=true" --results /home/prateeks/code/results/eevdf-baseline-pcall-bfs-5-6-5-fixed
```

Hypothesis: With `ILUVATAR_WORKER__address=0.0.0.0` and `fail_on_error=true`, `pcall-503.graph-bfs4` containers will execute 4 parallel `503.graph-bfs` child calls per invocation against the worker.

Results: pending.

## posted-price-eevdf-oc36-pcall-bfs-5-6-5

```sh
python3 run_experiment.py --trace traces/pcall-bfs-5-6-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json --set limits.cpu_max=36 --set container_resources.cpu_resource.count=36 --set 'invocation.queue_policies.CPU="posted_price"' --set 'invocation.posted_price={"welfare_beta":0.5,"cores_per_domain":24,"load_estimator":"util_weighted","pooled_cold_admission":true}' --prewarms 1 --profile --name pcall-bfs-5-6-5-posted-price-eevdf-oc36 --purpose "PostedPrice+EEVDF (36 permits, util_weighted, pooled_cold_admission=true) on pcall-bfs-5-6-5" --results /home/prateeks/code/results/posted-price-eevdf-oc36-pcall-bfs-5-6-5
```

Hypothesis: PostedPrice+EEVDF (oc36) will significantly reduce queue wait and E2E latency on both regular functions and `pcall-503.graph-bfs4` (whose 4 child `503.graph-bfs` calls benefit from priority queueing and pooled cold-start admission).

Results: pending.

## eevdf-baseline-pcall-bfs8-5-6-5

```sh
python3 run_experiment.py --trace traces/pcall-bfs8-5-6-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json --prewarms 1 --profile --name pcall-bfs8-5-6-5-eevdf-baseline --purpose "EEVDF baseline (24 permits, FCFS) on pcall-bfs8-5-6-5 (8-way parallel BFS fanout)" --results /home/prateeks/code/results/eevdf-baseline-pcall-bfs8-5-6-5
```

Hypothesis: Measure EEVDF (24 permits, FCFS) baseline latency and 8-way `pcall-503.graph-bfs8` fanout on `pcall-bfs8-5-6-5.csv`.

Results: pending.

## posted-price-eevdf-oc36-pcall-bfs8-5-6-5

```sh
python3 run_experiment.py --trace traces/pcall-bfs8-5-6-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json --set limits.cpu_max=36 --set container_resources.cpu_resource.count=36 --set 'invocation.queue_policies.CPU="posted_price"' --set 'invocation.posted_price={"welfare_beta":0.5,"cores_per_domain":24,"load_estimator":"util_weighted","pooled_cold_admission":true}' --prewarms 1 --profile --name pcall-bfs8-5-6-5-posted-price-eevdf-oc36 --purpose "PostedPrice+EEVDF (36 permits, util_weighted, pooled_cold_admission=true) on pcall-bfs8-5-6-5" --results /home/prateeks/code/results/posted-price-eevdf-oc36-pcall-bfs8-5-6-5
```

Hypothesis: PostedPrice+EEVDF (oc36) will reduce queue wait, cold starts, and 8-way `pcall-503.graph-bfs8` barrier latency compared to EEVDF baseline.

Results: pending.

## eevdf-baseline-pcall-bfs32-5-6-5

```sh
python3 run_experiment.py --trace traces/pcall-bfs32-5-6-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json --prewarms 1 --profile --name pcall-bfs32-5-6-5-eevdf-baseline --purpose "EEVDF baseline (24 permits, FCFS) on pcall-bfs32-5-6-5 (32-way parallel BFS fanout)" --results /home/prateeks/code/results/eevdf-baseline-pcall-bfs32-5-6-5
```

Hypothesis: 32-way `pcall` bursts (34 × 32 = 1,088 child calls) will saturate the 24-permit FCFS queue and cause noticeable queueing/tail spikes under EEVDF.

Results: pending.

## posted-price-eevdf-oc36-pcall-bfs32-5-6-5

```sh
python3 run_experiment.py --trace traces/pcall-bfs32-5-6-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json --set limits.cpu_max=36 --set container_resources.cpu_resource.count=36 --set 'invocation.queue_policies.CPU="posted_price"' --set 'invocation.posted_price={"welfare_beta":0.5,"cores_per_domain":24,"load_estimator":"util_weighted","pooled_cold_admission":true}' --prewarms 1 --profile --name pcall-bfs32-5-6-5-posted-price-eevdf-oc36 --purpose "PostedPrice+EEVDF (36 permits, util_weighted, pooled_cold_admission=true) on pcall-bfs32-5-6-5" --results /home/prateeks/code/results/posted-price-eevdf-oc36-pcall-bfs32-5-6-5
```

Hypothesis: PostedPrice+EEVDF (oc36) will absorb the 32-way bursts while isolating `hello` and controlling cold-start thrashing.

Results: pending.

## eevdf-baseline-pcall-pyaes8-5-6-5

```sh
python3 run_experiment.py --trace traces/pcall-pyaes8-5-6-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json --prewarms 1 --profile --name pcall-pyaes8-5-6-5-eevdf-baseline --purpose "EEVDF baseline (24 permits, FCFS) on pcall-pyaes8-5-6-5 (8-way parallel pyaes fanout)" --results /home/prateeks/code/results/eevdf-baseline-pcall-pyaes8-5-6-5
```

Hypothesis: 8-way `pcall-pyaes8` bursts (34 × 8 = 272 heavier `pyaes` child calls) will create significant CPU/queue contention under 24-permit FCFS EEVDF.

Results: pending.

## posted-price-eevdf-oc36-pcall-pyaes8-5-6-5

```sh
python3 run_experiment.py --trace traces/pcall-pyaes8-5-6-5.csv --metadata traces/hzga-16-meta.csv --config configurations/local-cfs.json --set limits.cpu_max=36 --set container_resources.cpu_resource.count=36 --set 'invocation.queue_policies.CPU="posted_price"' --set 'invocation.posted_price={"welfare_beta":0.5,"cores_per_domain":24,"load_estimator":"util_weighted","pooled_cold_admission":true}' --prewarms 1 --profile --name pcall-pyaes8-5-6-5-posted-price-eevdf-oc36 --purpose "PostedPrice+EEVDF (36 permits, util_weighted, pooled_cold_admission=true) on pcall-pyaes8-5-6-5" --results /home/prateeks/code/results/posted-price-eevdf-oc36-pcall-pyaes8-5-6-5
```

Hypothesis: PostedPrice+EEVDF (oc36) will isolate short functions (`hello`, `gzip_compression`) from the heavy `pyaes` bursts and control cold-start thrashing.

Results: pending.
