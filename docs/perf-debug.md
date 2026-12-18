Title: Iluvatar cpu scheduling performance comparison.

We are building/fine-tuning a new cpu scheduler using sched_ext. Broader FineSched umbrella with many policies: congestion_pricing, chbl, po2, etc.
Typical flow: run some trace with linux baseline (cfs/eevdf) and some policy with some parameters.
Goal: Want an in-depth comparison of two experimental outcomes, for the same trace.

Existing:
in iluvatar analysis scripts directory, trace-cmp stuff exists which does invok-by-invok diff. Should be able to build on that.

results directory has few recent runs with cfs and various policies.  See agents.md and experiment-plan to see how the naming relates.

What we care about: mean latency, cold-starts, per-function breakdown (mean, p95, p99).

Outlier analysis. In this part, find outlier invocations in our policy run, where equivalent invok in cfs is much different latency. Report and analyze these. grouped by function, time, etc. Ultimately want to find WHY there are these outliers. For that, many sources. Worker-log is the main one: is heavily instrumented. Usually also record perf/turbostat etc.

One intermediate goal: cold-start analysis. Go through the containermanager lifecycle. want to understand why our policy has more cold-starts than cfs.



