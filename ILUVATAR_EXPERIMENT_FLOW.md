# Iluvatar CPU experiment flow

This map covers the workspace-level experiment launchers in `/home/prateeks/code`, the local runner they call, and the analysis tools used on the resulting directories. The shell launchers are sweep orchestration; they do not implement the worker or load generator.

## Run path

```text
run_*.sh
  ├─ select trace CSV + matching *-metadata.csv
  ├─ select worker JSON config and sweep dimensions
  ├─ (some launchers) build Iluvatar worker with Cargo
  ├─ capture system-wide perf stat and turbostat around each run
  └─ run_experiment.py
       └─ load.run.local.run_ansible_local(AnsibleRunConfig)
            ├─ Iluvatar worker (iluvatar-faas/src/Ilúvatar)
            ├─ benchmark definitions (worker_function_benchmarks.json)
            └─ trace load generation and result collection
```

`run_experiment.py` is the generic workspace experiment adapter. Its `--profile` option manages system-wide perf/turbostat collection for one run. It runs the standard result analyzers after a successful run; `--no-analysis` skips them. It tells the load generator to skip writing `output-full-<trace>.json` by default, saving disk space while retaining the invocation CSV and logs used by workspace analysis. Pass `--keep-full-json` to write the raw file for debugging or the older package parser. Sweep launchers call this runner once per case and keep a sudo ticket alive for the duration of a long campaign.

The package CLI remains available directly through `iluvatar-faas/src/load/run/cli.py` for direct or general Ansible runs. The internal SEBS commands `iluvatar-faas/scripts/sebs/run_trace.sh`, `run_benchmark.sh`, and `src/load/run/run_trace.py` are adjacent entry points; the root CPU sweep launchers use the workspace `run_experiment.py` adapter.

## Agent runbook

Use this section for a normal single experiment or a comparison of two runs. Read `experiment-plan.md` for the compact command/hypothesis/results format and `profiling-perm.md` before enabling `--profile`.

**Reuse the existing analysis pipeline; do not start by recreating its calculations.** First inspect the runner-generated `RESULT_DIR/analysis/` files and use the existing entry point for the question: `analyze_results.py` for a single run, `cpu_sched.py` for scheduler/perf/turbostat context, `cmp_expt.py` for paired latency and outlier comparisons, and `tracecmp.py` for invocation-level context. Consult `iluvatar-faas/scripts/analysis/README.md` and the tool's `--help` before adding code. Add new analysis only when you can name a specific missing capability, and keep existing metrics and artifact formats intact.

### Launch, rerun, stop

1. Select a trace and its matching metadata CSV, plus the worker config. Keep the trace, metadata, config, worker build/revision, host setup, prewarm count, and profiling condition in the run record. For paired comparisons, hold these constant except for the variable under study.
2. Use `run_experiment.py` as the workspace entry point. A typical run is:

   ```sh
   python3 run_experiment.py \
     --trace traces/hzga-16-28-19-9-5-4min.csv \
     --metadata traces/hzga-16-28-19-9-5-4min-metadata.csv \
     --config configurations/po2.json \
     --set 'fineloadbalancing.dispatchpolicy="power_of_two_det"' \
     --set fineloadbalancing.preallocated_groups.domain_count=4 \
     --prewarms 1 --name hzga16-po2-det-domain=4 \
     --purpose "Measure deterministic PO2 on four domains"
   ```

   `--set` values are JSON, so string values need JSON quotes. Repeated `--set` options are applied to the config. Config overlays recursively merge objects; an overlay value replaces a same-named base value. Prewarms default to 1 and affect performance, so keep them explicit in comparisons.
3. Append `--dry-run` before a new run to inspect the fully resolved worker config, proposed results path, and any matching prior run. It does not launch the worker.
4. **MUST: immediately after every run attempt, use the existing analysis outputs/scripts to analyze latency and report a concise summary to the user.** This includes successful, failed, and aborted runs. Successful runs are analyzed by default and the runner prints the summary at completion. If the run fails, is stopped, or uses `--no-analysis`, analyze the artifacts that were collected with `analyze_results.py` and the existing `cpu_sched.py` where relevant; if only partial data is available or analysis fails, report what is available and state the limitation rather than deferring the report. Do not recreate existing metrics manually or write replacement analysis scripts for metrics the current tools already produce. Record each experiment in `experiment-plan.md` and `experiment-log.jsonl`; run identity is matched from the trace, metadata, config, overrides, run options, and worker revision. `--name` is optional and is a human-readable label when supplied.
5. `python3 rerun_expt.py` reruns the latest logged attempt into a fresh results directory regardless of whether the attempt completed, failed, or was aborted. Use `--run-id ID` for another record and `--without-profile` to omit its profiler. Rerunning requires the recorded trace, metadata, and config files to remain available.
6. There is one current experiment at a time. `python3 stop_expt.py` invokes the Ansible clean mode to stop it. Use it only when you intend to stop the active run.

For multi-run plans, add each exact `python3 run_experiment.py ...` command in its own `sh` code block under a distinct heading. `--name` is optional. Use `-p` to launch all runnable entries in the default `experiment-plan.md`; specify `-p PATH` for a different plan. To launch one entry, use `-e HEADING` (or its `--name` if supplied); repeat `-e` to select several entries. To select by position, `-l` selects the last entry, while `-l 3` selects the last three. Add `-d` to preview selected configs and result paths. Completed runs are skipped only when their full run signature matches; `-f` makes selected entries run regardless. The corresponding long forms (`--plan`, `--entry`, `--latest`, `--dry-run`, `--force-run`) remain supported. Keep the template block in `experiment-plan.md` marked as `text`, so it cannot be mistaken for a runnable plan entry.

### Profiling permissions

`--profile` collects system-wide `perf stat` and `turbostat` data and starts them with `sudo -n`; it will not pause to prompt in the middle of a run. The current direction is a cached sudo ticket, refreshed for the length of a campaign, not broad `NOPASSWD` rules for `perf` or `turbostat`. See [profiling-perm.md](profiling-perm.md) for the discussion and tradeoffs. If profiling is not required, omit `--profile` rather than risking a long campaign stopping when sudo authorization expires.

### Compare and investigate

Run both tools on the two result directories after analysis:

```sh
python3 cmp_expt.py results/REFERENCE results/CANDIDATE \
  --output results/CANDIDATE/comparison.md
python3 tracecmp.py results/REFERENCE results/CANDIDATE \
  --output results/CANDIDATE/tracecmp.html
```

`cmp_expt.py` requires `analysis/summary.json`, `analysis/function_summary.csv`, invocation results, and byte-identical input trace CSVs so it can pair the same requests. It reports invocation-weighted aggregate means, per-function mean/p50/p95/p99, cold counts, and sample coverage for each metric. Its paired-tail section defaults to the 50 largest positive E2E changes among calls where B is slower than A and B is at/above that function's A p95. Use `--outliers 0` to include every flagged pair. Rows show the trace row/function occurrence, A/B cold status, E2E, function execution, worker call, full worker time, queue, startup, domain, CPU utilization, and elapsed seconds since worker start.

The elapsed field uses the worker's first logger timestamp and per-invocation request time from worker logs when available. `~` means the invocation's worker request event was unavailable, so the report used the client-side invocation timestamp; check coverage before treating that time as exact. `tracecmp.py` provides per-function waterfall filters and hover context, including the same elapsed time.

### Timing definitions and interpretation

- `client_latency_us` / E2E is the load generator's end-to-end latency.
- `worker_duration_us` is the worker-to-container invocation-call duration. It is **not** full worker request E2E.
- Function execution is `function_output.body.latency` (seconds); container-call overhead is worker-to-container duration minus this function execution time.
- Worker-log `Invocation complete` `e2etime` is full worker-service E2E. `Item starting to execute` contains insertion/removal timestamps for dispatcher queue wait. `Trying to cold start a new container` through `Container cold start completed` gives a cold-start interval when both events were retained.
- Therefore, `client E2E - worker-to-container call` is a mixed remainder: it may include queue wait, cold startup, other worker work, and client/network time. Do not label it “client overhead.” Missing log samples are `n/a`, not zero; always inspect the sample count.
- Invocation CSV rows are produced by the load generator and enriched from worker logs by thread ID (`tid`). The worker log is a separate source of scheduler lifecycle context, not the source of the primary invocation rows. See `iluvatar-faas/scripts/analysis/README.md` for provenance details.

When a tail is large, first compare the ranked A/B invocation values and cold status. Then check queue and startup timings: high startup with sub-millisecond queue points toward container creation; high queue with low startup points toward scheduling delay. Warm calls may still differ due to time-varying host/runtime state, so inspect the run timeline and available perf/turbostat data before naming a root cause. A single pair can identify a strong correlation but does not establish the underlying host mechanism.

`cmp_expt.py` has a TODO to join all per-invocation scheduling log entries by thread ID and to align perf, bpftrace, and other system logs by elapsed worker time. Until that work is done, use the invocation-relative time and IDs to make those correlations manually.

For a concrete paired case, see [test-plan.md](test-plan.md), the [hzga-16 comparison report](results/hzga16-po2-det-comparison.md), and its [interactive TraceCmp](results/hzga16-po2-det-tracecmp.html). That report shows cold starts explain much of the largest candidate tail increases, while many flagged warm pairs remain; it also demonstrates how missing reference worker logs limit attribution.

## Workspace launchers

| Launcher | Experiment matrix and main inputs | Extra dependencies / output |
|---|---|---|
| `run_2x_cfs_finesched.sh` | One supplied trace, FineSched then CFS; configs `configurations/local-cfs.json` and `configurations/local-linpack-syscall.json`; metadata currently fixed to `traces/four-functions-metadata.csv`. | `python3`, `sudo`, `perf`, `turbostat`; creates `RESULT_PREFIX-cfs` and `RESULT_PREFIX-finesched`, each with profile data and runner outputs. |
| `run_chbl_domain_sensitivity_profiled.sh` | Defaults to `traces/ff-5mins-2x.csv`, `traces/four-functions-metadata.csv`, `configurations/chbl.json`, domain counts 1,2,4,6. | Adds `jq`; one `domains-N` directory per run, generated config, sweep manifest, perf/turbostat logs and data. |
| `run_hzga_domain_sweep_profiled.sh` | Defaults to hzga-8 and hzga-16 traces in `traces/`; runs FineSched domain counts 1,2,4,6 before CFS. Supports explicit traces/metadata, custom FineSched config, CFS skip, and one-count variant labels. | Adds `jq`; result root contains per-trace/per-variant directories and `sweep_runs.csv`. |
| `run_hzga16_chbl4_profiled.sh` | Fixed single run: hzga-16, CHBL config, four domains, FineSched only. Accepts optional `--results-root DIR`. | Delegates to the HZGA profiled runner; uses its timestamped results root by default. |
| `run_po2_traces_profiled.sh` | Selects hzga-16, hzga-32, and all `bursty-*.csv` traces (excluding metadata); uses `configurations/po2.json`, one FineSched domain-count setting and FineSched-only mode. | Builds `iluvatar_worker` via Cargo, then delegates to the HZGA sweep launcher; needs Cargo workspace at `iluvatar-faas/src/Ilúvatar/Cargo.toml`, `jq`, `sudo`, `perf`, `turbostat`. |

All profiled shell runs use system-wide interval perf counters (`task-clock`, cycles, instructions, cache references/misses, branches/misses, context switches, CPU migrations) and one-second turbostat sampling. The exact config and trace paths are the most important run identity; retain the generated `worker-config.json` when the launcher creates one.

The launchers also write a structural JSON config diff beside the run outputs. `config_json_diff.py` records changed paths with before/after values and explicit presence flags, so additions, removals, and null values are distinguishable. The CFS/FineSched and HZGA sweeps compare the run config against CFS; the CHBL sensitivity sweep compares the generated domain-count config against its base CHBL config.

## Major runner dependencies

- Python 3 and the `iluvatar-faas/src` Python package, especially `load.run.local` and its Ansible-backed local workflow.
- `iluvatar-faas/src/Ilúvatar` Rust worker workspace and its built worker binary. The PO2 wrapper explicitly rebuilds the worker before its sweep.
- Trace CSV plus same-basename `-metadata.csv`, worker JSON config, and worker benchmark definitions under `iluvatar-faas/src/Ilúvatar/docs/examples/benchmark/worker_function_benchmarks.json`.
- `sudo`, Linux `perf`, and `turbostat` for the profiled shell launchers; `jq` for config mutation in the domain sweep launchers.
- `traces/trace_gen.py` and `traces/bursty_gen.py` are trace-generation utilities, not invoked by the launchers above; generated trace and metadata files are consumed as inputs.

## Analysis path

Start with the tool matching the question. These scripts are under `iluvatar-faas/scripts/analysis/`:

| Script | Use |
|---|---|
| `cpu_sched.py` | Analyze one CPU scheduler run or compare run directories. Parses invocation timing, worker events, perf intervals, and turbostat power/energy/frequency/CPU activity. Writes Markdown and JSON when `--output-dir` is supplied. |
| `compare_chbl_domain_runs.py` | Compare warm per-function latency percentiles across CHBL domain-count runs; joins profile summaries when present. |
| `plot_hzga_trace_comparison.py` | Compare CFS and FineSched across hzga trace sizes, including latency, queue wait, execution, CPU busy time, package energy and EDP. |
| `analyze_bursty_results.py` | Compare a baseline trace with a bursty trace and centered burst window, including FineSched assignment/load context. |
| `analyze_results.py` / `process_results.sh` | General/local single-result postprocessing for worker logs and invocation CSVs; `process_results.sh` is documented in the adjacent README. |
| `analyze_domain_metrics.py` | Join FineSched sampled per-domain utilization/power metrics to invocation records and calculate correlations; plots require Matplotlib and NumPy. |
| `compare_finesched_policy_matrix.py` | Compare policy-matrix runs. |

The analysis README also describes a separate scheduler profiling path in `iluvatar-faas/scripts/profiling/` (bpftrace profiles). Those profiles require root and bpftrace; this is separate from the `perf`/`turbostat` data collected by the workspace launchers. Check each script's `--help` for its full CLI and expected result layout.

## Experiment bookkeeping

For every newly launched experiment, add an entry to `cpu-expts1.log` with date/time, purpose, trace and metadata, worker config or code revision, exact launcher/arguments, result directory, setup state (kernel/worker build and relevant host setup), and what changed relative to the immediately preceding experiment. After analysis, append a brief result summary with run coverage, key latency/energy observations, failures or caveats, and links/paths to analysis artifacts. Do not infer a result from a started run; mark it pending until outputs are analyzed.

Use `experiment-plan.md` for compact, hand-written run commands and hypotheses. Use `-p` for all pending entries, `-e HEADING` for an entry, or `-l [N]` for the last N entries in plan order (default 1). Add `-f` to override completed-signature skipping and `-d` to preview. Long option forms are available too. `--name` is optional; the runner records the exact command and full run identity in `experiment-log.jsonl`. Without a name, result directories use a timestamp, abbreviated trace prefix, config name, and override values. The JSONL log records each attempt at start and appends its completed status and analysis summary after analysis. `rerun_expt.py` reruns the latest logged attempt into a fresh timestamped result directory, including failed or aborted attempts; use `--run-id ID` to select another attempt.

Append `--dry-run` to preview the resolved worker config, expected result path, and prior run with the same config/inputs/options. Dry-run does not launch the worker or create result files.

### Host CPU frequency condition

`desktop-prep.sh` applies the host power settings used to prevent power overruns on the Ryzen miniPC. It re-execs itself through `sudo` when needed, runs `/home/prateeks/Downloads/RyzenAdj-master/ryzenadj` with `--stapm-limit=45000`, `--fast-limit=45000`, and `--slow-limit=45000`, then writes `0` to `/sys/devices/system/cpu/cpufreq/boost` to disable CPU boost. The script comment says the USB-PD current surge can cause power shutoff at high loads.

The Nov 16 hzga-16 profiles measured busy frequency near 2,006 MHz, compared with roughly 3,300 MHz in the Nov 14 hzga-16 pair. Record whether `desktop-prep.sh` was run and the active frequency condition in each experiment entry; treat latency results from different frequency conditions as separate comparison groups.

