# Profiling permissions for experiment runs

## Context

The workspace `run_experiment.py --profile` collects system-wide `perf stat` and `turbostat` data for one run. Sweep launchers invoke the workspace runner once per case; the runner owns profiler startup and shutdown. It currently starts each profiler with `sudo -n`, so it needs passwordless sudo authorization available while that run is active.

## Approaches discussed

### Cached sudo ticket

- Authenticate once at the start of a sweep with `sudo -v`.
- Keep the ticket fresh from the sweep shell with periodic `sudo -n -v` calls.
- This needs no system provisioning and avoids a password prompt for every case.
- The startup prompt must be usable, the refresh loop must remain alive, and the host's sudo policy must allow ticket refresh. If the terminal/session ends or the ticket is revoked, profiling can fail.

### Direct `NOPASSWD` rules for `perf` and `turbostat`

- A sudoers entry for the binaries can remove ticket prompts.
- Sudoers rules without argument restrictions allow arbitrary arguments. This is especially risky for `perf`: `perf stat` can execute a command, so unrestricted passwordless access is effectively broad root access.
- A narrow argument rule is difficult here because the runner writes to per-run result paths. Wildcards can make the rule much broader than intended.
- Binary paths vary across systems. Use `command -v perf` and `command -v turbostat` to identify local paths before writing any rule.

### Ansible-managed permission

- The Iluvatar Ansible playbooks already use privilege escalation and could manage an optional sudoers drop-in.
- Directly granting unrestricted passwordless access to `perf` remains too broad, even when Ansible installs the rule.
- A safer managed design would install a root-owned helper with fixed profiler commands and controlled output paths, then authorize only that helper. This adds a helper and machine provisioning work.
- The task must target the host where the workspace runner executes. The worker provisioning target may differ from the local experiment host.

## Current direction

Prefer the cached-ticket approach for now: authenticate once before a campaign and refresh the ticket from its outer sweep script. Do not add a broad `NOPASSWD` rule for `perf` or `turbostat`. Revisit Ansible provisioning only if the ticket approach proves unreliable and the helper's deployment target is clear.

## Follow-up checks

- Confirm every profiled sweep launcher refreshes the ticket for the full campaign and stops the keepalive process on exit.
- Confirm `run_experiment.py --profile` reports a clear error when `sudo -n` cannot start a profiler.
- Test profiler startup and cleanup on a live run before relying on this for a long campaign.
