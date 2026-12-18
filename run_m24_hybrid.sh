#!/usr/bin/env bash
set -euo pipefail

# Run Middleware '24 hybrid FIFO+CFS baseline (m24-static or m24-dynamic)
# alongside Ilúvatar in standard FCFS / zero-hints mode under scx.slice.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ILU_HOME="${ROOT}/iluvatar-faas/src/Ilúvatar"
SCX_BIN="${SCX_BIN:-${ILU_HOME}/target/x86_64-unknown-linux-gnu/release/scx_hybrid_fifo_cfs}"

PRESET="m24-dynamic"
TRACE="${ROOT}/traces/hzga-mmpp-5-6.csv"
METADATA="${ROOT}/traces/hzga-16-meta.csv"
FIFO_LIMIT_MS=100
FIFO_PCT=95
CFS_SLICE_MS=4
IDLE_RESET_MS=2
STATS_INTERVAL_MS=1000
WORK_CONSERVING=0
PROFILE=0
PREWARMS=1
NAME=""
RESULTS=""
PURPOSE=""
EXTRA_RUN_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --preset) PRESET="$2"; shift 2 ;;
    --trace) TRACE="$2"; shift 2 ;;
    --metadata) METADATA="$2"; shift 2 ;;
    --fifo-limit-ms) FIFO_LIMIT_MS="$2"; shift 2 ;;
    --fifo-pct) FIFO_PCT="$2"; shift 2 ;;
    --cfs-slice-ms) CFS_SLICE_MS="$2"; shift 2 ;;
    --idle-reset-ms) IDLE_RESET_MS="$2"; shift 2 ;;
    --stats-interval-ms) STATS_INTERVAL_MS="$2"; shift 2 ;;
    --work-conserving) WORK_CONSERVING=1; shift ;;
    --profile) PROFILE=1; shift ;;
    --prewarms) PREWARMS="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --results) RESULTS="$2"; shift 2 ;;
    --purpose) PURPOSE="$2"; shift 2 ;;
    --) shift; EXTRA_RUN_ARGS+=("$@"); break ;;
    *) EXTRA_RUN_ARGS+=("$1"); shift ;;
  esac
done

case "${PRESET}" in
  m24-static)
    MODE="static"
    CONFIG="${ROOT}/configurations/m24-static.json"
    ;;
  m24-dynamic)
    MODE="dynamic"
    CONFIG="${ROOT}/configurations/m24-dynamic.json"
    ;;
  *)
    echo "Unknown --preset '${PRESET}' (expected m24-static or m24-dynamic)" >&2
    exit 1
    ;;
esac

if [[ ! -x "${SCX_BIN}" ]]; then
  ALT_BIN="${ILU_HOME}/target/release/scx_hybrid_fifo_cfs"
  if [[ -x "${ALT_BIN}" ]]; then
    SCX_BIN="${ALT_BIN}"
  else
    echo "scx_hybrid_fifo_cfs binary not found at ${SCX_BIN}; build with: make -C \"${ILU_HOME}\" scx-hybrid-release" >&2
    exit 1
  fi
fi

STAMP="$(date +%Y%m%d-%H%M%S)"
TRACE_BASE="$(basename "${TRACE}" .csv)"
NAME="${NAME:-${TRACE_BASE}-${PRESET}}"
RESULTS="${RESULTS:-${ROOT}/results/${STAMP}-${NAME}}"
if [[ -z "${PURPOSE}" ]]; then
  PURPOSE="Middleware 24 ${PRESET} (mode=${MODE}, p${FIFO_PCT}, T_lim=${FIFO_LIMIT_MS}ms) + FCFS on ${TRACE_BASE}"
fi

mkdir -p "${RESULTS}"
SCX_LOG="${RESULTS}/scx_hybrid_fifo_cfs.log"

SCX_ARGS=(
  --mode "${MODE}"
  --fifo-limit-ms "${FIFO_LIMIT_MS}"
  --fifo-pct "${FIFO_PCT}"
  --cfs-slice-ms "${CFS_SLICE_MS}"
  --idle-reset-ms "${IDLE_RESET_MS}"
  --stats-interval-ms "${STATS_INTERVAL_MS}"
)
if [[ "${WORK_CONSERVING}" -eq 1 ]]; then
  SCX_ARGS+=(--work-conserving)
fi

SCX_PID=""
cleanup() {
  if [[ -n "${SCX_PID}" ]]; then
    sudo kill -INT "${SCX_PID}" 2>/dev/null || true
    wait "${SCX_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT

echo "[run_m24_hybrid] Starting ${SCX_BIN} ${SCX_ARGS[*]}"
sudo "${SCX_BIN}" "${SCX_ARGS[@]}" > "${SCX_LOG}" 2>&1 &
SCX_PID=$!

# Wait up to 5s for sched_ext attachment.
ATTACHED=0
for _ in $(seq 1 50); do
  if [[ "$(cat /sys/kernel/sched_ext/root/ops 2>/dev/null || true)" == "hybrid_fifo_cfs" ]]; then
    ATTACHED=1
    break
  fi
  if ! kill -0 "${SCX_PID}" 2>/dev/null; then
    echo "[run_m24_hybrid] scx_hybrid_fifo_cfs exited early; log:" >&2
    cat "${SCX_LOG}" >&2
    exit 1
  fi
  sleep 0.1
done

if [[ "${ATTACHED}" -ne 1 ]]; then
  echo "[run_m24_hybrid] Timed out waiting for hybrid_fifo_cfs to attach; log:" >&2
  cat "${SCX_LOG}" >&2
  exit 1
fi
echo "[run_m24_hybrid] Verified /sys/kernel/sched_ext/root/ops = $(cat /sys/kernel/sched_ext/root/ops)"

RUN_ARGS=(
  --trace "${TRACE}"
  --metadata "${METADATA}"
  --config "${CONFIG}"
  --prewarms "${PREWARMS}"
  --name "${NAME}"
  --purpose "${PURPOSE}"
  --results "${RESULTS}"
)
if [[ "${PROFILE}" -eq 1 ]]; then
  RUN_ARGS+=(--profile)
fi

python3 "${ROOT}/run_experiment.py" "${RUN_ARGS[@]}" "${EXTRA_RUN_ARGS[@]}"
