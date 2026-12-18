#!/usr/bin/env bash
# Per-boot initialization for a CloudLab bare-metal node booted from the custom image.
# Safe to run repeatedly or as a CloudLab profile Execute startup service.
#
# Optional env overrides:
#   CONTROL_CPUS=0-3
#   SCX_CPUS=4-<N-1>
#   DISABLE_BOOST=1
#   RESULTS_MOUNT=/mydata
#   DATA_IFACE=<auto>

set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run as root (sudo)." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXPT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
RESULTS_MOUNT="${RESULTS_MOUNT:-/mydata}"
DISABLE_BOOST="${DISABLE_BOOST:-1}"

echo "=== [boot-setup] Setting up results directory ==="
if mountpoint -q "${RESULTS_MOUNT}"; then
  mkdir -p "${RESULTS_MOUNT}/results"
  chmod a+rwx "${RESULTS_MOUNT}/results"
  ln -sfn "${RESULTS_MOUNT}/results" "${EXPT_ROOT}/results"
  echo "Linked ${EXPT_ROOT}/results -> ${RESULTS_MOUNT}/results"
else
  mkdir -p "${EXPT_ROOT}/results"
  echo "${RESULTS_MOUNT} not mounted; using local ${EXPT_ROOT}/results"
fi

echo "=== [boot-setup] CPU governor & turbo boost ==="
if [[ "${DISABLE_BOOST}" == "1" ]]; then
  [[ -w /sys/devices/system/cpu/cpufreq/boost ]] && echo 0 > /sys/devices/system/cpu/cpufreq/boost || true
  [[ -w /sys/devices/system/cpu/intel_pstate/no_turbo ]] && echo 1 > /sys/devices/system/cpu/intel_pstate/no_turbo || true
fi
for gov in /sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_governor; do
  [[ -w "${gov}" ]] && echo performance > "${gov}" 2>/dev/null || true
done

echo "=== [boot-setup] Applying scx.slice CPU partition & IRQ affinity ==="
CONTROL_CPUS="${CONTROL_CPUS:-0-3}" \
  SCX_CPUS="${SCX_CPUS:-4-$(($(nproc --all) - 1))}" \
  bash "${EXPT_ROOT}/setup-cpu-partition.sh"

echo "=== [boot-setup] Ensuring containerd & docker are running ==="
systemctl is-active --quiet containerd || systemctl start containerd
systemctl is-active --quiet docker || systemctl start docker

echo "=== [boot-setup] Detecting node network & hardware metadata ==="
DATA_IFACE="${DATA_IFACE:-$(ip -o -4 addr show | awk '$4 ~ /^10\.10\./ {print $2; exit}')}"
if [[ -z "${DATA_IFACE}" ]]; then
  DATA_IFACE="$(ip route show default | awk '{print $5; exit}')"
fi
DATA_IP="$(ip -o -4 addr show dev "${DATA_IFACE}" 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -n1)"
NCPU="$(nproc --all)"
MEM_MB="$(awk '/MemTotal:/ {printf "%d", $2/1024}' /proc/meminfo)"

cat > "${SCRIPT_DIR}/node-info.env" <<EOF
NODE_HOSTNAME=$(hostname -s)
KERNEL=$(uname -r)
DATA_IFACE=${DATA_IFACE}
DATA_IP=${DATA_IP:-127.0.0.1}
NCPU=${NCPU}
MEM_MB=${MEM_MB}
CONTROL_CPUS=${CONTROL_CPUS:-0-3}
SCX_CPUS=${SCX_CPUS:-4-$(($(nproc --all) - 1))}
EOF
chmod a+r "${SCRIPT_DIR}/node-info.env"
cat "${SCRIPT_DIR}/node-info.env"
