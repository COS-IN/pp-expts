#!/usr/bin/env bash
set -euo pipefail

# Apply the first three steps in cpu-partition.org, then verify the resulting
# CPU masks, partition state, IRQ affinity, and Docker daemon configuration.
# Override CONTROL_CPUS / SCX_CPUS when using a different host layout.
CONTROL_CPUS=${CONTROL_CPUS:-0-3}
CPU_COUNT=$(nproc --all)
if (( CPU_COUNT <= 4 )); then
  echo "This setup needs at least 5 CPUs; detected ${CPU_COUNT}." >&2
  exit 1
fi
SCX_CPUS=${SCX_CPUS:-4-$((CPU_COUNT - 1))}
SCX_SLICE=/sys/fs/cgroup/scx.slice
DOCKER_CONFIG=${DOCKER_CONFIG:-/etc/docker/daemon.json}

if [[ $EUID -ne 0 ]]; then
  echo "Run as root (sudo)." >&2
  exit 1
fi

failures=0
pass() { printf '[PASS] %s\n' "$1"; }
fail() { printf '[FAIL] %s\n' "$1"; failures=$((failures + 1)); }
info() { printf '[INFO] %s\n' "$1"; }

echo "=== Apply CPU partition setup ==="
info "Control CPUs: ${CONTROL_CPUS}; sched_ext CPUs: ${SCX_CPUS}"
for unit in init.scope system.slice user.slice; do
  systemctl set-property --runtime "$unit" "AllowedCPUs=${CONTROL_CPUS}"
done

install -d /run/systemd/system/scx.slice.d
cat > /run/systemd/system/scx.slice.d/cpuset.conf <<EOF
[Slice]
AllowedCPUs=${SCX_CPUS}
EOF
systemctl daemon-reload
systemctl start scx.slice

partition_file=${SCX_SLICE}/cpuset.cpus.partition
if [[ ! -w $partition_file ]]; then
  echo "Cannot write ${partition_file}; scx.slice may not support cpuset partitions." >&2
  exit 1
fi
echo root > "$partition_file"

echo "=== Set hardware IRQ affinity ==="
systemctl stop irqbalance 2>/dev/null || true
for affinity in /proc/irq/[0-9]*/smp_affinity_list; do
  [[ -e $affinity ]] || continue
  echo "$CONTROL_CPUS" > "$affinity" 2>/dev/null || true
done

echo "=== Verification ==="
for unit in init.scope system.slice user.slice; do
  actual=$(systemctl show --property=AllowedCPUs --value "$unit" 2>/dev/null || true)
  if [[ $actual == "$CONTROL_CPUS" ]]; then
    pass "$unit AllowedCPUs=${actual}"
  else
    fail "$unit AllowedCPUs='${actual}' (expected ${CONTROL_CPUS})"
  fi
done

part=$(cat "$partition_file" 2>/dev/null || true)
effective=$(cat "${SCX_SLICE}/cpuset.cpus.effective" 2>/dev/null || true)
if [[ $part == root ]]; then
  pass "scx.slice cpuset partition is root"
else
  fail "scx.slice cpuset partition is '${part}' (expected root)"
fi
if [[ $effective == "$SCX_CPUS" ]]; then
  pass "scx.slice effective CPUs=${effective}"
else
  fail "scx.slice effective CPUs='${effective}' (expected ${SCX_CPUS})"
fi

unmatched=$(for affinity in /proc/irq/[0-9]*/smp_affinity_list; do
  [[ -r $affinity ]] || continue
  value=$(cat "$affinity" 2>/dev/null || true)
  [[ $value == "$CONTROL_CPUS" ]] || printf '%s: %s\n' "$affinity" "$value"
done)
if [[ -z $unmatched ]]; then
  pass "all writable IRQ affinity lists match ${CONTROL_CPUS}"
else
  info "IRQ affinities that differ from ${CONTROL_CPUS} (often per-CPU/non-migratable IRQs):"
  printf '%s\n' "$unmatched"
fi

echo "=== Docker configuration check (read only) ==="
if [[ ! -r $DOCKER_CONFIG ]]; then
  fail "Docker config ${DOCKER_CONFIG} is missing or unreadable"
elif python3 - "$DOCKER_CONFIG" <<'PY'
import json, sys

path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
except Exception as exc:
    print(f"[FAIL] Cannot parse {path}: {exc}")
    raise SystemExit(1)

errors = []
if config.get("cgroup-parent") != "scx.slice":
    errors.append(f'cgroup-parent={config.get("cgroup-parent")!r} (expected "scx.slice")')
exec_opts = config.get("exec-opts", [])
if "native.cgroupdriver=systemd" not in exec_opts:
    errors.append('exec-opts does not include "native.cgroupdriver=systemd"')
if errors:
    for error in errors:
        print(f"[FAIL] {error}")
    raise SystemExit(1)
print('[PASS] Docker cgroup-parent="scx.slice" and native systemd cgroup driver configured')
PY
then
  :
else
  failures=$((failures + 1))
fi

echo "=== Result ==="
if (( failures )); then
  printf '%d verification check(s) failed.\n' "$failures" >&2
  exit 1
fi
echo "All required verification checks passed."
