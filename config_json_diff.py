#!/usr/bin/env python3
"""Write a readable, structural JSON config diff."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


MISSING = object()


def changes(before: Any, after: Any, path: str = "$", out: list[dict[str, Any]] | None = None):
    if out is None:
        out = []
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(before.keys() | after.keys()):
            changes(before.get(key, MISSING), after.get(key, MISSING), f"{path}.{key}", out)
    elif isinstance(before, list) and isinstance(after, list):
        for index in range(max(len(before), len(after))):
            left = before[index] if index < len(before) else MISSING
            right = after[index] if index < len(after) else MISSING
            changes(left, right, f"{path}[{index}]", out)
    elif before != after:
        row: dict[str, Any] = {"path": path}
        row["before_present"] = before is not MISSING
        row["after_present"] = after is not MISSING
        if before is not MISSING:
            row["before"] = before
        if after is not MISSING:
            row["after"] = after
        out.append(row)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--before-label", default="before")
    parser.add_argument("--after-label", default="after")
    args = parser.parse_args()

    before = json.loads(args.before.read_text())
    after = json.loads(args.after.read_text())
    document = {
        "before_file": str(args.before.resolve()),
        "before_label": args.before_label,
        "after_file": str(args.after.resolve()),
        "after_label": args.after_label,
        "changes": changes(before, after),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, indent=2, sort_keys=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
