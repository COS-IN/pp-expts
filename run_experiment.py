#!/usr/bin/env python3
"""Run a workspace experiment with the Ansible-backed local runner.

This is the canonical workspace entry point for single runs and sweep scripts.
The general direct/Ansible CLI remains available in iluvatar-faas/src/load/run/cli.py.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
REPO = Path(os.environ.get("ILU_REPO", ROOT / "iluvatar-faas")).resolve()
ILU_HOME = REPO / "src" / "Ilúvatar"
TRACE = ROOT / "traces" / "four-functions.csv"
METADATA = ROOT / "traces" / "four-functions-metadata.csv"
WORKER_CONFIG = ROOT / "configurations" / "local-linpack-syscall.json"
BENCHMARKS = ILU_HOME / "docs" / "examples" / "benchmark" / "worker_function_benchmarks.json"
PERF_EVENTS = (
    "task-clock,cycles,instructions,cache-references,cache-misses,branches,"
    "branch-misses,context-switches,cpu-migrations"
)
EXPERIMENT_LOG = ROOT / "experiment-log.jsonl"


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results", type=Path,
        help="result directory (default: generated from date, config, and overrides)",
    )
    parser.add_argument("--config", type=Path, default=WORKER_CONFIG)
    parser.add_argument("--base-config", type=Path, help="optional base worker JSON config")
    parser.add_argument(
        "--set", dest="overrides", action="append", default=[], metavar="PATH=JSON",
        help="set a worker JSON value; repeatable, values must be valid JSON",
    )
    parser.add_argument("--name", help="optional experiment label; used for log correlation and results naming")
    parser.add_argument("--purpose", help="short question or hypothesis for the experiment log")
    parser.add_argument(
        "-p", "--plan", type=Path, nargs="?", const=ROOT / "experiment-plan.md",
        help="execute pending run commands from a plan (default: experiment-plan.md)",
    )
    parser.add_argument(
        "-e", "--entry", action="append", default=[], metavar="HEADING",
        help="run only this named entry or heading from the plan; repeatable",
    )
    parser.add_argument(
        "-l", "--latest", nargs="?", const=1, type=int, metavar="N",
        help="run the last N plan entries (default: last 1); defaults to experiment-plan.md",
    )
    parser.add_argument(
        "-f", "--force-run", action="store_true",
        help="with a plan selector, run entries even if their latest attempt completed",
    )
    parser.add_argument("-d", "--dry-run", action="store_true", help="show resolved config and matching prior run without launching")
    parser.add_argument("--trace", type=Path, default=TRACE)
    parser.add_argument("--metadata", type=Path, default=METADATA)
    parser.add_argument("--prewarms", type=int, default=1, help="prewarm count (default: 1)")
    parser.add_argument(
        "--profile",
        action="store_true",
        help="collect system-wide perf stat and turbostat data for this run (requires sudo access)",
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--no-analysis",
        action="store_true",
        help="skip the default post-run result analysis",
    )
    parser.add_argument(
        "--keep-full-json",
        action="store_true",
        help="write and retain output-full-<trace>.json (skipped by default to save space)",
    )
    args = parser.parse_args(argv)
    if args.latest is not None and args.latest < 1:
        parser.error("--latest must be at least 1")
    if args.entry and args.latest is not None:
        parser.error("use either --entry or --latest, not both")
    if args.force_run and not (args.plan or args.entry or args.latest is not None):
        parser.error("--force-run requires --plan, --entry, or --latest")
    return args


def merge_config(base: dict, overlay: dict) -> dict:
    merged = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_config(merged[key], value)
        else:
            merged[key] = value
    return merged


def set_config_path(config: dict, path: str, value) -> None:
    parts = path.split(".")
    if not path or any(not part for part in parts):
        raise ValueError(f"invalid --set path: {path!r}")
    current = config
    for part in parts[:-1]:
        child = current.get(part)
        if child is None:
            child = {}
            current[part] = child
        if not isinstance(child, dict):
            raise ValueError(f"cannot set {path!r}: {part!r} is not an object")
        current = child
    current[parts[-1]] = value


def requested_config(args: argparse.Namespace) -> tuple[dict, list[tuple[str, object]]]:
    with args.config.open() as stream:
        config = json.load(stream)
    if not isinstance(config, dict):
        raise ValueError(f"worker config must contain a JSON object: {args.config}")
    if args.base_config:
        with args.base_config.open() as stream:
            base = json.load(stream)
        if not isinstance(base, dict):
            raise ValueError(f"base config must contain a JSON object: {args.base_config}")
        config = merge_config(base, config)

    parsed_overrides = []
    for override in args.overrides:
        if "=" not in override:
            raise ValueError(f"invalid --set value (expected PATH=JSON): {override}")
        path, raw_value = override.split("=", 1)
        try:
            value = json.loads(raw_value)
        except json.JSONDecodeError as error:
            raise ValueError(f"--set value for {path!r} must be valid JSON") from error
        set_config_path(config, path, value)
        parsed_overrides.append((path, value))
    return config, parsed_overrides


def generated_results_path(args: argparse.Namespace, overrides: list[tuple[str, object]]) -> Path:
    trace = args.trace.stem.lower()
    trace = re.sub(r"(\d+)min\b", r"\1m", trace)
    trace_parts = trace.split("-")
    if len(trace_parts) > 5:
        selected = trace_parts[:2]
        selected.extend(
            part for part in trace_parts[2:]
            if part.startswith("cpu") or re.fullmatch(r"\d+x", part)
        )
        selected.extend(trace_parts[-2:])
        trace = "-".join(dict.fromkeys(selected))
    trace = trace[:42].strip("-.") or "trace"
    label = args.name or f"{trace}-{args.config.stem}"
    aliases = {"domain_count": "d", "dispatchpolicy": "pol", "core_metrics_debug_every": "cm"}
    if not args.name:
        for path, value in overrides:
            key = aliases.get(path.rsplit(".", 1)[-1], path.rsplit(".", 1)[-1])
            rendered = json.dumps(value, ensure_ascii=True, separators=(",", ":"))
            if isinstance(value, str):
                rendered = value
                rendered = {"power_of_two_peek_det": "po2peekdet", "power_of_two_det": "po2det"}.get(rendered, rendered)
            label += f"-{key}={rendered}"
    label = re.sub(r"[^A-Za-z0-9._=+-]+", "-", label).strip("-.") or "experiment"
    return ROOT / "results" / f"{datetime.now():%Y%m%d-%H%M%S}-{label}"


def append_experiment_log(record: dict) -> None:
    with EXPERIMENT_LOG.open("a") as stream:
        stream.write(json.dumps(record, sort_keys=True) + "\n")


def worker_revision() -> str | None:
    revision = subprocess.run(
        ["git", "-C", str(ILU_HOME), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=False,
    ).stdout.strip()
    return revision or None


def run_signature(config: dict, *, base_config: str | None, experiment_config: str,
                  trace: str, metadata: str, prewarms: int, profile: bool,
                  analysis: bool, revision: str | None) -> str:
    identity = {
        "config": config,
        "base_config": base_config,
        "experiment_config": experiment_config,
        "trace": trace,
        "metadata": metadata,
        "prewarms": prewarms,
        "profile": profile,
        "analysis": analysis,
        "worker_revision": revision,
    }
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def previous_matching_run(signature: str) -> dict | None:
    if not EXPERIMENT_LOG.is_file():
        return None
    for line in reversed(EXPERIMENT_LOG.read_text().splitlines()):
        if not line.strip():
            continue
        record = json.loads(line)
        prior_signature = record.get("config_signature")
        if not prior_signature:
            effective_config = record.get("effective_config")
            if effective_config and Path(effective_config).is_file():
                prior_signature = run_signature(
                    json.loads(Path(effective_config).read_text()),
                    base_config=record.get("base_config"),
                    experiment_config=record.get("experiment_config", ""),
                    trace=record.get("trace", ""),
                    metadata=record.get("metadata", ""),
                    prewarms=record.get("prewarms", 0),
                    profile=record.get("profile", False),
                    analysis=record.get("analysis", True),
                    revision=record.get("worker_revision"),
                )
        if prior_signature == signature:
            return record
    return None


def resolved_worker_config(requested: dict) -> dict:
    default_config = ILU_HOME / "target" / "x86_64-unknown-linux-gnu" / "debug" / "worker.json"
    if not default_config.is_file():
        raise FileNotFoundError(f"worker defaults not found: {default_config}")
    with default_config.open() as stream:
        defaults = json.load(stream)

    def merge(default: object, override: object) -> object:
        if override is None:
            return default
        if isinstance(default, dict) and isinstance(override, dict):
            return {key: merge(default.get(key), value) for key, value in override.items()} | {
                key: value for key, value in default.items() if key not in override
            }
        return override

    return merge(defaults, requested)


def summarize_result(results: Path) -> dict | None:
    report = results / "analysis" / "analysis.json"
    if not report.is_file():
        return None
    data = json.loads(report.read_text())
    invocations = data["run"]["invocations"]
    return {
        "successes": invocations["successes"],
        "failures": invocations["failures"],
        "cold_starts": invocations["cold"],
        "weighted_warm_mean_e2e_ms": invocations["weighted_warm_mean_e2e_ms"],
        "weighted_warm_mean_execution_ms": invocations["weighted_warm_mean_code_ms"],
        "functions": {
            name: {
                key: metrics[key]
                for key in ("warm_count", "mean_e2e_ms", "p95_e2e_ms", "p99_e2e_ms")
            }
            for name, metrics in invocations["functions"].items()
        },
    }


def plan_run_commands(plan: Path) -> list[tuple[str, str | None, list[str]]]:
    commands: list[tuple[str, str | None, list[str]]] = []
    in_shell_block = False
    block_lines: list[str] = []
    entry_heading: str | None = None
    for line in plan.read_text().splitlines() + ["```END"]:
        if not in_shell_block and line.startswith("## "):
            entry_heading = line[3:].strip()
        if line.strip().startswith("```sh"):
            in_shell_block = True
            block_lines = []
            continue
        if in_shell_block and line.strip().startswith("```"):
            command_text = " ".join(part.rstrip().removesuffix("\\").strip() for part in block_lines)
            in_shell_block = False
            if not command_text or "TRACE.csv" in command_text or "SHORT-LABEL" in command_text:
                continue
            tokens = shlex.split(command_text)
            executable = Path(tokens[1]).name if len(tokens) > 1 else ""
            if executable != "run_experiment.py":
                continue
            # Plan documentation may show how to invoke the plan runner itself.
            # Those commands select entries; they are not experiment entries.
            if any(option in tokens[2:] for option in ("-p", "--plan", "-e", "--entry", "-l", "--latest")):
                continue
            name = None
            if "--name" in tokens:
                name_index = tokens.index("--name")
                if name_index + 1 >= len(tokens):
                    raise ValueError("--name requires a label")
                name = tokens[name_index + 1]
            commands.append((entry_heading or name or f"entry-{len(commands) + 1}", name, tokens[2:]))
        elif in_shell_block:
            block_lines.append(line)
    return commands


def execute_plan(
    plan: Path,
    selected_entries: list[str] | None = None,
    latest_count: int | None = None,
    force_run: bool = False,
    dry_run: bool = False,
    profile: bool = False,
) -> int:
    commands = plan_run_commands(plan)
    if not commands:
        raise ValueError(f"no runnable run_experiment.py commands found in {plan}")
    if selected_entries:
        available_names = {selector for selector, _, _ in commands} | {name for _, name, _ in commands if name}
        missing_names = [name for name in selected_entries if name not in available_names]
        if missing_names:
            raise ValueError(
                f"plan entry/entries not found in {plan}: {', '.join(missing_names)}"
            )
        selected = set(selected_entries)
        commands = [item for item in commands if item[0] in selected or item[1] in selected]
    elif latest_count is not None:
        commands = commands[-latest_count:]
    status = 0
    for selector, name, command_args in commands:
        # Plan entries are separate runner invocations. Carry top-level
        # profiling through to each one, since it is a run option and users
        # reasonably expect `run_experiment.py -p --profile` to profile them.
        if profile and "--profile" not in command_args:
            command_args = [*command_args, "--profile"]
        run_args = arguments(command_args)
        config, _ = requested_config(run_args)
        signature = run_signature(
            config,
            base_config=str(run_args.base_config.resolve()) if run_args.base_config else None,
            experiment_config=str(run_args.config.resolve()),
            trace=str(run_args.trace.resolve()),
            metadata=str(run_args.metadata.resolve()),
            prewarms=run_args.prewarms,
            profile=run_args.profile,
            analysis=not run_args.no_analysis,
            revision=worker_revision(),
        )
        previous = previous_matching_run(signature)
        if previous and previous.get("status") == "completed" and not force_run and not dry_run:
            print(f"Skipping {selector}: identical inputs already completed (run {previous.get('run_id')})")
            continue
        print(f"Running plan entry: {selector}" + (f" (name={name})" if name else ""), flush=True)
        if dry_run:
            command_args = [*command_args, "--dry-run"]
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), *command_args], cwd=ROOT
        )
        if result.returncode != 0:
            status = result.returncode
    return status


class SystemProfilers:
    def __init__(self, results: Path):
        self.results = results.resolve()
        self.processes: list[subprocess.Popen] = []
        self.logs = []

    def start(self) -> None:
        self.results.mkdir(parents=True, exist_ok=True)
        commands = [
            (
                self.results / "perf-profiler.log",
                [
                    "perf", "stat", "-a", "-A", "-I", "1000", "-x,",
                    "-o", str(self.results / "perf-stat.csv"), "-e", PERF_EVENTS,
                ],
            ),
            (
                self.results / "turbostat-profiler.log",
                [
                    "turbostat", "--quiet", "--interval", "1",
                    "--out", str(self.results / "turbostat.txt"),
                ],
            ),
        ]
        try:
            for log_path, command in commands:
                log = log_path.open("w")
                self.logs.append(log)
                self.processes.append(
                    subprocess.Popen(
                        ["sudo", "-n", *command],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
                )
            time.sleep(0.5)
            for process, (log_path, _) in zip(self.processes, commands):
                if process.poll() is not None:
                    raise RuntimeError(f"profiler exited during startup; see {log_path}")
            (self.results / "profiling-start.txt").write_text(
                datetime.now().astimezone().isoformat(timespec="microseconds") + "\n"
            )
        except Exception:
            self.stop()
            raise

    def stop(self) -> None:
        if self.results.exists():
            (self.results / "profiling-stop.txt").write_text(
                datetime.now().astimezone().isoformat(timespec="microseconds") + "\n"
            )
        for process in self.processes:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGINT)
                except ProcessLookupError:
                    pass
        for process in self.processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        for log in self.logs:
            log.close()
        self.processes.clear()
        self.logs.clear()


def main() -> int:
    args = arguments()
    if args.plan or args.entry or args.latest is not None:
        plan = args.plan or (ROOT / "experiment-plan.md")
        return execute_plan(
            plan.resolve(),
            args.entry or None,
            args.latest,
            args.force_run,
            args.dry_run,
            args.profile,
        )
    config, overrides = requested_config(args)
    args.results = (args.results or generated_results_path(args, overrides)).resolve()
    revision = worker_revision()
    signature = run_signature(
        config,
        base_config=str(args.base_config.resolve()) if args.base_config else None,
        experiment_config=str(args.config.resolve()),
        trace=str(args.trace.resolve()),
        metadata=str(args.metadata.resolve()),
        prewarms=args.prewarms,
        profile=args.profile,
        analysis=not args.no_analysis,
        revision=revision,
    )
    if args.dry_run:
        print("Resolved worker config:")
        print(json.dumps(resolved_worker_config(config), indent=2, sort_keys=True))
        print("Run options:")
        print(json.dumps({
            "trace": str(args.trace.resolve()),
            "metadata": str(args.metadata.resolve()),
            "base_config": str(args.base_config.resolve()) if args.base_config else None,
            "experiment_config": str(args.config.resolve()),
            "overrides": [{"path": path, "value": value} for path, value in overrides],
            "prewarms": args.prewarms,
            "profile": args.profile,
            "analysis": not args.no_analysis,
            "name": args.name,
            "purpose": args.purpose,
            "force": args.force,
            "worker_revision": revision,
            "config_signature": signature,
        }, indent=2))
        print(f"Anticipated results directory: {args.results}")
        previous = previous_matching_run(signature)
        if previous:
            print("Previous matching run:")
            print(json.dumps({
                "run_id": previous.get("run_id"),
                "status": previous.get("status"),
                "results": previous.get("results"),
                "completed_at": previous.get("completed_at"),
                "summary": previous.get("summary"),
            }, indent=2))
        else:
            print("Previous matching run: none")
        return 0

    args.results.mkdir(parents=True, exist_ok=True)
    config_path = args.results / "experiment-config.json"
    config_path.write_text(json.dumps(config, indent=2) + "\n")
    metadata_text = args.metadata.read_text(encoding="utf-8")
    if "${ROOT}" in metadata_text or "/home/prateeks/code" in metadata_text:
        resolved_metadata = args.results / "resolved-metadata.csv"
        resolved_text = (
            metadata_text
            .replace("${ROOT}/iluvatar-faas", str(REPO))
            .replace("/home/prateeks/code/iluvatar-faas", str(REPO))
            .replace("${ROOT}", str(ROOT))
            .replace("/home/prateeks/code", str(ROOT))
        )
        resolved_metadata.write_text(resolved_text, encoding="utf-8")
    else:
        resolved_metadata = args.metadata
    (args.results / "config-sources.json").write_text(json.dumps({
        "base_config": str(args.base_config.resolve()) if args.base_config else None,
        "experiment_config": str(args.config.resolve()),
        "overrides": [{"path": path, "value": value} for path, value in overrides],
    }, indent=2) + "\n")
    record = {
        "run_id": uuid.uuid4().hex[:12],
        "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "completed",
        "name": args.name,
        "purpose": args.purpose,
        "runner": str(Path(__file__).resolve()),
        "command": sys.argv,
        "trace": str(args.trace.resolve()),
        "metadata": str(args.metadata.resolve()),
        "base_config": str(args.base_config.resolve()) if args.base_config else None,
        "experiment_config": str(args.config.resolve()),
        "effective_config": str(config_path.resolve()),
        "overrides": [{"path": path, "value": value} for path, value in overrides],
        "prewarms": args.prewarms,
        "profile": args.profile,
        "analysis": not args.no_analysis,
        "results": str(args.results),
        "worker_revision": revision,
        "config_signature": signature,
    }
    record["status"] = "running"
    append_experiment_log(record)
    sys.path.insert(0, str(REPO / "src"))
    from load.run.local import AnsibleRunConfig, run_ansible_local  # noqa: E402

    profilers = SystemProfilers(args.results) if args.profile else None
    run_started = False
    try:
        if profilers is not None:
            profilers.start()
        run_started = True
        run_ansible_local(AnsibleRunConfig(
            ilu_home=ILU_HOME,
            worker_config=config_path,
            trace_input=args.trace,
            trace_metadata=resolved_metadata,
            benchmark_file=BENCHMARKS,
            results_dir=args.results,
            prewarms=args.prewarms,
            force=args.force,
            save_full_json=args.keep_full_json,
        ))
    finally:
        try:
            if profilers is not None:
                profilers.stop()
        finally:
            if run_started and not args.keep_full_json:
                full_results = args.results / f"output-full-{args.trace.stem}.json"
                try:
                    size_bytes = full_results.stat().st_size
                    full_results.unlink()
                except FileNotFoundError:
                    pass
                except OSError as error:
                    print(f"warning: could not remove {full_results}: {error}", file=sys.stderr)
                else:
                    print(
                        "Removed raw invocation JSON after run attempt: "
                        f"{full_results.name} ({size_bytes / (1024 * 1024):.1f} MiB)"
                    )
    print(f"Results: {args.results.resolve()}")
    summary = None
    if not args.no_analysis:
        analysis = REPO / "scripts" / "analysis"
        subprocess.run(
            [sys.executable, str(analysis / "analyze_results.py"), str(args.results)],
            check=True,
        )
        subprocess.run(
            [
                sys.executable,
                str(analysis / "cpu_sched.py"),
                str(args.results),
                "--output-dir",
                str(args.results / "analysis"),
            ],
            check=True,
        )
        analysis_data = json.loads((args.results / "analysis" / "analysis.json").read_text())
        run = analysis_data["run"]
        invocations = run["invocations"]
        summary = summarize_result(args.results)
        print("\nRun analysis summary")
        print(
            f"Invocations: {invocations['successes']} succeeded, "
            f"{invocations['failures']} failed, {invocations['cold']} cold starts"
        )
        print(
            "Invocation-weighted warm mean latency: "
            f"{invocations['weighted_warm_mean_e2e_ms']:.3f} ms E2E; "
            f"{invocations['weighted_warm_mean_code_ms']:.3f} ms execution"
        )
        for function, metrics in sorted(invocations["functions"].items()):
            print(
                f"  {function}: n={metrics['warm_count']}, "
                f"mean={metrics['mean_e2e_ms']:.3f} ms, "
                f"p95={metrics['p95_e2e_ms']:.3f} ms, "
                f"p99={metrics['p99_e2e_ms']:.3f} ms"
            )
        print(f"Analysis files: {args.results.resolve() / 'analysis'}")
    record["summary"] = summary
    record["completed_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    record["status"] = "completed"
    append_experiment_log(record)
    print(f"Experiment log: {EXPERIMENT_LOG}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(2)
