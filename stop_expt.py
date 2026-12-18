#!/usr/bin/env python3
"""Stop the current local experiment using Iluvatar's Ansible clean mode."""

from __future__ import annotations

import subprocess
import argparse
from pathlib import Path


ILU_HOME = Path(__file__).resolve().parent / "iluvatar-faas" / "src" / "Ilúvatar"
ANSIBLE = ILU_HOME / "ansible"
BUILD = ILU_HOME / "target" / "debug"
CONFIG = ILU_HOME / "target" / "x86_64-unknown-linux-gnu" / "debug" / "worker.json"


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    command = [
        "ansible-playbook",
        "-i", str(ANSIBLE / "environments" / "local" / "hosts.ini"),
        str(ANSIBLE / "worker.yml"),
        "-e", f"@{ANSIBLE / 'group_vars' / 'host_addresses.yml'}",
        "-e", "mode=clean",
        "-e", "target=debug",
        "-e", f"worker_bin_src={BUILD}",
        "-e", f"worker_config_src={CONFIG}",
    ]
    print("Stopping the current Iluvatar experiment and cleaning the worker")
    return subprocess.run(command, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
