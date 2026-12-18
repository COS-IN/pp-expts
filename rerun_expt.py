#!/usr/bin/env python3
"""Rerun the most recent workspace experiment attempt with a fresh result dir."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DEFAULT_LOG = ROOT / "experiment-log.jsonl"
RUNNER = ROOT / "run_experiment.py"


def read_records(path: Path) -> list[dict]:
    if not path.is_file():
        raise ValueError(f"experiment log not found: {path}")
    records = []
    for line_number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSON on line {line_number} of {path}") from error
        records.append(record)
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    parser.add_argument("--run-id", help="rerun this attempt (default: latest logged attempt)")
    parser.add_argument("--without-profile", action="store_true", help="skip profiling this rerun")
    args = parser.parse_args()

    records = read_records(args.log)
    record = next(
        (item for item in reversed(records) if item["run_id"] == args.run_id), None
    ) if args.run_id else (records[-1] if records else None)
    if record is None:
        parser.error("no matching completed experiment found in the log")

    inputs = [record.get("trace"), record.get("metadata"), record.get("experiment_config")]
    missing = [path for path in inputs if not path or not Path(path).is_file()]
    if missing:
        parser.error("cannot rerun; missing input file(s): " + ", ".join(missing))
    if record.get("base_config") and not Path(record["base_config"]).is_file():
        parser.error(f"cannot rerun; base config not found: {record['base_config']}")

    command = [
        sys.executable, str(RUNNER),
        "--trace", record["trace"],
        "--metadata", record["metadata"],
        "--config", record["experiment_config"],
        "--prewarms", str(record.get("prewarms", 0)),
    ]
    if record.get("purpose"):
        command.extend(("--purpose", f"Rerun of {record['run_id']}: {record['purpose']}"))
    if record.get("name"):
        command.extend(("--name", record["name"]))
    if record.get("base_config"):
        command.extend(("--base-config", record["base_config"]))
    for override in record.get("overrides", []):
        command.extend(("--set", f"{override['path']}={json.dumps(override['value'])}"))
    if record.get("profile") and not args.without_profile:
        command.append("--profile")
    if not record.get("analysis", True):
        command.append("--no-analysis")

    print(f"Rerunning attempt {record['run_id']} using its recorded trace and config")
    return subprocess.run(command, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
