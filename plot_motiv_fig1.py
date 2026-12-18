#!/usr/bin/env python3
"""Generate Motivation Figure 1 for hzga-mmpp-5-7 across EEVDF, EEVDF+nice, and M24."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"

QUEUE_POLICIES = [
    ("fcfs", "FCFS"),
    ("minheap", "SJF\n(minheap)"),
    ("minheap_ed", "Minheap-ED"),
    ("posted_price", "PostedPrice"),
]
OVERCOMMIT_LEVELS = [24, 36]
FUNCTION_CLASSES = ("hello", "503.graph-bfs", "gzip_compression", "pyaes")


def result_dir_for(os_pol: str, q_pol: str, oc: int) -> Path:
    if os_pol == "eevdf":
        if q_pol == "fcfs":
            return RESULTS_DIR / ("eevdf-baseline-hzga-mmpp-5-7" if oc == 24 else "eevdf-oc36-hzga-mmpp-5-7")
        if q_pol == "minheap":
            return RESULTS_DIR / f"minheap-eevdf-oc{oc}-hzga-mmpp-5-7"
        if q_pol == "minheap_ed":
            return RESULTS_DIR / f"minheap-ed-eevdf-oc{oc}-hzga-mmpp-5-7"
        if q_pol == "posted_price":
            return RESULTS_DIR / f"posted-price-eevdf-oc{oc}-hzga-mmpp-5-7"
    elif os_pol == "eevdf_nice":
        if q_pol == "fcfs":
            return RESULTS_DIR / f"fcfs-eevdf-nice-oc{oc}-hzga-mmpp-5-7"
        if q_pol == "minheap":
            return RESULTS_DIR / f"minheap-eevdf-nice-oc{oc}-hzga-mmpp-5-7"
        if q_pol == "minheap_ed":
            return RESULTS_DIR / f"minheap-ed-eevdf-nice-oc{oc}-hzga-mmpp-5-7"
        if q_pol == "posted_price":
            return RESULTS_DIR / f"posted-price-eevdf-nice-oc{oc}-hzga-mmpp-5-7"
    elif os_pol == "m24":
        return RESULTS_DIR / f"m24-size-fifo-cfs-oc{oc}-hzga-mmpp-5-7"
    raise ValueError(f"Unknown combination: {os_pol}, {q_pol}, {oc}")


def fclass_of(fn: str) -> str:
    for fc in FUNCTION_CLASSES:
        if fn.startswith(fc):
            return fc
    return fn


def load_run_metrics(res_dir: Path) -> dict[str, Any] | None:
    fn_csv = res_dir / "analysis" / "function_summary.csv"
    sum_json = res_dir / "analysis" / "summary.json"
    if not fn_csv.is_file() or not sum_json.is_file():
        return None

    summary = json.loads(sum_json.read_text())
    inv_sum = summary.get("invocations_summary", {})
    warm_rows: list[dict[str, str]] = []
    all_rows: list[dict[str, str]] = []
    cold_count = 0
    with fn_csv.open(newline="") as f:
        for row in csv.DictReader(f):
            cls = row.get("invocation_class")
            if cls == "warm":
                warm_rows.append(row)
            elif cls == "all":
                all_rows.append(row)
            elif cls == "cold":
                cold_count += int(float(row.get("count") or 0))

    def weighted(rows: list[dict[str, str]], col: str, scale: float) -> float | None:
        num = 0.0
        den = 0
        for r in rows:
            n = int(float(r.get("count") or 0))
            v = r.get(col)
            if n > 0 and v not in (None, ""):
                num += n * float(v) * scale
                den += n
        return num / den if den else None

    per_class: dict[str, dict[str, float]] = {}
    for fc in FUNCTION_CLASSES:
        fc_warm = [r for r in warm_rows if fclass_of(r["function_name"]) == fc]
        fc_all = [r for r in all_rows if fclass_of(r["function_name"]) == fc]
        if fc_warm:
            per_class[fc] = {
                "warm_mean_ms": weighted(fc_warm, "e2e_duration_us_mean", 1e-3) or 0.0,
                "warm_p95_ms": weighted(fc_warm, "e2e_duration_us_p95", 1e-3) or 0.0,
                "warm_p99_ms": weighted(fc_warm, "e2e_duration_us_p99", 1e-3) or 0.0,
                "all_mean_ms": weighted(fc_all, "e2e_duration_us_mean", 1e-3) or 0.0,
            }

    return {
        "dir": str(res_dir),
        "warm_mean_ms": weighted(warm_rows, "e2e_duration_us_mean", 1e-3),
        "warm_p95_ms": weighted(warm_rows, "e2e_duration_us_p95", 1e-3),
        "warm_p99_ms": weighted(warm_rows, "e2e_duration_us_p99", 1e-3),
        "all_mean_ms": weighted(all_rows, "e2e_duration_us_mean", 1e-3),
        "exec_mean_ms": weighted(warm_rows, "code_duration_sec_mean", 1e3),
        "queue_wait_ms": weighted(warm_rows, "dispatcher_queue_wait_us_mean", 1e-3),
        "cold_starts": cold_count,
        "successes": inv_sum.get("successful", 0),
        "failures": inv_sum.get("failed", 0),
        "per_class": per_class,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--metric",
        choices=("warm_mean_ms", "all_mean_ms", "warm_p95_ms", "warm_p99_ms", "queue_wait_ms"),
        default="warm_mean_ms",
        help="Latency metric to plot (default: warm_mean_ms)",
    )
    parser.add_argument(
        "--out-prefix",
        type=Path,
        default=RESULTS_DIR / "motiv_fig1_5_7",
        help="Output path prefix for .pdf/.png/.csv",
    )
    args = parser.parse_args()

    metric_labels = {
        "warm_mean_ms": "Warm Mean E2E Latency (ms)",
        "all_mean_ms": "All-Call Mean E2E Latency (ms)",
        "warm_p95_ms": "Warm p95 E2E Latency (ms)",
        "warm_p99_ms": "Warm p99 E2E Latency (ms)",
        "queue_wait_ms": "Warm Mean Queue Wait (ms)",
    }

    records: list[dict[str, Any]] = []
    data: dict[tuple[str, str, int], dict[str, Any] | None] = {}
    for oc in OVERCOMMIT_LEVELS:
        for q_key, _ in QUEUE_POLICIES:
            for os_key in ("eevdf", "eevdf_nice"):
                rdir = result_dir_for(os_key, q_key, oc)
                m = load_run_metrics(rdir)
                data[(os_key, q_key, oc)] = m
                records.append({"oc": oc, "queue": q_key, "os": os_key, "dir": rdir.name, "metrics": m})
        m24_dir = result_dir_for("m24", "fcfs", oc)
        m24 = load_run_metrics(m24_dir)
        data[("m24", "fcfs", oc)] = m24
        records.append({"oc": oc, "queue": "fcfs", "os": "m24", "dir": m24_dir.name, "metrics": m24})

    # Print status table & write summary CSV
    args.out_prefix.parent.mkdir(parents=True, exist_ok=True)
    csv_path = args.out_prefix.with_suffix(".csv")
    with csv_path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["overcommit", "os_policy", "queue_policy", "status", "warm_mean_ms", "all_mean_ms", "warm_p95_ms", "warm_p99_ms", "exec_mean_ms", "cold_starts", "failures", "result_dir"])
        print(f"{'OC':>3} | {'OS Policy':10} | {'Queue':12} | {'Status':7} | {'WarmMean':>9} | {'WarmP95':>9} | {'WarmP99':>9} | {'Colds':>5} | {'Fails':>5}")
        print("-" * 86)
        for rec in records:
            m = rec["metrics"]
            if m is None:
                print(f"{rec['oc']:>3} | {rec['os']:10} | {rec['queue']:12} | MISSING | {'-':>9} | {'-':>9} | {'-':>9} | {'-':>5} | {'-':>5}")
                w.writerow([rec["oc"], rec["os"], rec["queue"], "missing", "", "", "", "", "", "", "", rec["dir"]])
            else:
                print(f"{rec['oc']:>3} | {rec['os']:10} | {rec['queue']:12} | OK      | {m['warm_mean_ms']:9.2f} | {m['warm_p95_ms']:9.2f} | {m['warm_p99_ms']:9.2f} | {m['cold_starts']:>5} | {m['failures']:>5}")
                w.writerow([
                    rec["oc"], rec["os"], rec["queue"], "ok",
                    f"{m['warm_mean_ms']:.3f}", f"{m['all_mean_ms']:.3f}",
                    f"{m['warm_p95_ms']:.3f}", f"{m['warm_p99_ms']:.3f}",
                    f"{m['exec_mean_ms']:.3f}", m["cold_starts"], m["failures"], rec["dir"],
                ])

    # Build 2-panel figure: OC=24 vs OC=36
    plt.rcParams.update({
        "font.size": 10,
        "axes.titlesize": 11,
        "axes.labelsize": 10,
        "legend.fontsize": 9,
        "xtick.labelsize": 9,
        "ytick.labelsize": 9,
    })
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.0), sharey=True, constrained_layout=True)

    colors = {
        "eevdf": "#4c72b0",
        "eevdf_nice": "#dd8452",
        "m24": "#55a868",
    }
    labels = {
        "eevdf": "EEVDF",
        "eevdf_nice": "EEVDF + nice",
        "m24": "M24 (FIFO+CFS)",
    }

    x = np.arange(len(QUEUE_POLICIES))
    width = 0.25

    max_val = 0.0
    for oc in OVERCOMMIT_LEVELS:
        for key in list(data.keys()):
            if key[2] == oc and data[key] is not None:
                v = data[key].get(args.metric)
                if v is not None:
                    max_val = max(max_val, v)

    for ax, oc in zip(axes, OVERCOMMIT_LEVELS):
        for idx, (q_key, _) in enumerate(QUEUE_POLICIES):
            # EEVDF
            m_e = data.get(("eevdf", q_key, oc))
            v_e = m_e.get(args.metric) if m_e else None
            # EEVDF+nice
            m_n = data.get(("eevdf_nice", q_key, oc))
            v_n = m_n.get(args.metric) if m_n else None

            if q_key == "fcfs":
                offsets = [-width, 0.0, width]
                m_m = data.get(("m24", "fcfs", oc))
                v_m = m_m.get(args.metric) if m_m else None
                series = [("eevdf", v_e, offsets[0]), ("eevdf_nice", v_n, offsets[1]), ("m24", v_m, offsets[2])]
            else:
                offsets = [-width / 2, width / 2]
                series = [("eevdf", v_e, offsets[0]), ("eevdf_nice", v_n, offsets[1])]

            for os_key, val, off in series:
                xpos = x[idx] + off
                lbl = labels[os_key] if idx == 0 else None
                if val is not None:
                    bar = ax.bar(xpos, val, width=width * 0.92, color=colors[os_key], edgecolor="black", linewidth=0.6, label=lbl)
                    ax.text(xpos, val + max(max_val * 0.015, 5.0), f"{val:.0f}", ha="center", va="bottom", fontsize=7.5, rotation=0)
                else:
                    ax.bar(xpos, 0.0, width=width * 0.92, color="none", edgecolor=colors[os_key], hatch="///", linewidth=0.6, label=lbl)

        ax.set_xticks(x)
        ax.set_xticklabels([lbl for _, lbl in QUEUE_POLICIES])
        ax.set_title(f"Concurrency Limit = {oc} ({'1.0x' if oc == 24 else '1.5x'} cores)")
        ax.grid(axis="y", linestyle="--", alpha=0.4)
        ax.set_axisbelow(True)

    axes[0].set_ylabel(metric_labels[args.metric])
    if max_val > 0:
        axes[0].set_ylim(0, max_val * 1.16)
    axes[0].legend(loc="upper right", frameon=True)
    fig.suptitle("Motivation Fig 1: EEVDF vs. EEVDF+nice vs. M24 across Queue Policies (hzga-mmpp-5-7)", fontsize=11.5)

    pdf_path = args.out_prefix.with_suffix(".pdf")
    png_path = args.out_prefix.with_suffix(".png")
    fig.savefig(pdf_path, dpi=300)
    fig.savefig(png_path, dpi=300)
    print(f"\nWrote: {pdf_path}, {png_path}, {csv_path}")


if __name__ == "__main__":
    main()
