# Agent notes for this workspace

For Iluvatar experiment work, read [ILUVATAR_EXPERIMENT_FLOW.md](ILUVATAR_EXPERIMENT_FLOW.md) before launching or analyzing runs. It documents the canonical runner, plan and rerun workflow, stop command, profiling permissions, result comparison tools, timing-field semantics, and current analysis limits.

Use `experiment-plan.md` for the hand-written command, hypothesis, and result note. Correlate runs with the same `--name` in `experiment-log.jsonl`. Keep `profiling-perm.md` as the source for the sudo/perf/turbostat discussion.

After adding one or more runnable plan entries, use `python3 run_experiment.py -p` for all pending entries, `-e NAME` for a specific entry, or `-l [N]` for the last N entries. Add `-d` to preview or `-f` to force a rerun despite completed status. Long forms are also available. Use `rerun_expt.py` to repeat the latest logged attempt into a fresh results directory.

For comparisons, use `cmp_expt.py` for aggregate metrics and ranked paired tail outliers, then `tracecmp.py` for invocation-level waterfall context. Treat missing worker-log events as unavailable data, never as zero. The comparison guide explains when per-invocation times are approximate and how to interpret worker, queue, startup, execution, and E2E timings.

After **every experiment run attempt**, immediately analyze the latency results and report a concise summary to the user in the same response. This applies to successful, failed, and aborted runs. If automatic analysis did not run, analyze the artifacts that were collected; if only partial data is available or analysis fails, report the available latency data and clearly state the limitation instead of deferring the report.

Reuse the existing analysis pipeline before doing manual calculations or writing new analysis code. Start with the runner's generated `RESULT_DIR/analysis/` outputs and `iluvatar-faas/scripts/analysis/analyze_results.py`; use `cpu_sched.py` for scheduler/perf/turbostat analysis, `cmp_expt.py` for run-to-run latency and ranked outliers, and `tracecmp.py` for paired invocation context. Read `iluvatar-faas/scripts/analysis/README.md` and each script's `--help` when the right entry point is unclear. Create new analysis code only to fill a specific gap in these tools, and preserve their existing outputs and definitions.
