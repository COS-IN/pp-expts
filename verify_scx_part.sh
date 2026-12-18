#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Run as root (sudo)." >&2
  exit 1
fi

SCX_SLICE="/sys/fs/cgroup/scx.slice"
PASS=0
FAIL=0

ok()   { echo "[PASS] $1"; PASS=$((PASS + 1)); }
fail() { echo "[FAIL] $1"; FAIL=$((FAIL + 1)); }
info() { echo "[INFO] $1"; }

echo "=== 1. Cgroup v2 Partition & Slice Check ==="
if [[ -d "${SCX_SLICE}" ]]; then
  PART_STATE=$(cat "${SCX_SLICE}/cpuset.cpus.partition" 2>/dev/null || echo "missing")
  SCX_CPUS=$(cat "${SCX_SLICE}/cpuset.cpus.effective" 2>/dev/null || echo "empty")
  SYS_CPUS=$(cat "/sys/fs/cgroup/system.slice/cpuset.cpus.effective" 2>/dev/null || echo "empty")

  info "scx.slice partition = '${PART_STATE}' | scx_cpus = '${SCX_CPUS}' | system.slice = '${SYS_CPUS}'"
  [[ "${PART_STATE}" == "root" ]] && ok "scx.slice is an exclusive 'root' cpuset partition" || fail "scx.slice partition is '${PART_STATE}' (expected 'root')"
  [[ -n "${SCX_CPUS}" && "${SCX_CPUS}" != "${SYS_CPUS}" ]] && ok "scx.slice and system.slice have disjoint CPU masks" || fail "Overlapping or empty cpusets"
else
  fail "${SCX_SLICE} does not exist (run scx_cpu_partition.yml first)"
fi

echo ""
echo "=== 2. Ilúvatar Worker & Control-Plane Pinning ==="
WORKER_PID=$(pgrep -x iluvatar_worker | head -n1 || true)
if [[ -n "${WORKER_PID}" ]]; then
  WORKER_CG=$(cat "/proc/${WORKER_PID}/cgroup")
  WORKER_ALLOWED=$(awk '/^Cpus_allowed_list:/ {print $2}' "/proc/${WORKER_PID}/status")
  WORKER_THREADS=$(ps -Lo tid,psr,cls,comm -p "${WORKER_PID}" --no-headers)
  info "iluvatar_worker PID=${WORKER_PID} | cgroup='${WORKER_CG}' | allowed='${WORKER_ALLOWED}'"
  echo "${WORKER_THREADS}" | awk '{printf "       TID=%s CPU=%s CLS=%s COMM=%s\n", $1, $2, $3, $4}'

  [[ "${WORKER_CG}" == *"/system.slice"* ]] && ok "iluvatar_worker is inside system.slice" || fail "iluvatar_worker is NOT inside system.slice (${WORKER_CG})"
  [[ "${WORKER_ALLOWED}" == "${SYS_CPUS:-}" ]] && ok "iluvatar_worker Cpus_allowed_list matches system.slice (${WORKER_ALLOWED})" || fail "iluvatar_worker allowed CPUs (${WORKER_ALLOWED}) != system.slice (${SYS_CPUS:-})"
else
  info "iluvatar_worker is not currently running"
fi

echo ""
echo "=== 3. Kernel sched_ext State & BPF Map Check ==="
SCX_STATE=$(cat /sys/kernel/sched_ext/state 2>/dev/null || echo "unavailable")
SCX_OPS=$(cat /sys/kernel/sched_ext/root/ops 2>/dev/null || echo "none")
info "sched_ext state = '${SCX_STATE}' | active ops = '${SCX_OPS}'"
[[ "${SCX_STATE}" == "enabled" ]] && ok "sched_ext BPF scheduler is active" || fail "sched_ext is NOT enabled (${SCX_STATE})"

if command -v bpftool >/dev/null 2>&1; then
  DOMAIN_MAP_ID=$(bpftool map show | awk '/domain|cpu_to_dom/ {sub(":", "", $1); print $1; exit}')
  if [[ -n "${DOMAIN_MAP_ID}" ]]; then
    info "Dumping BPF domain map (ID=${DOMAIN_MAP_ID}) entries:"
    bpftool map dump id "${DOMAIN_MAP_ID}" | head -n 40
    ok "BPF cpu_to_domain map inspected (verify control-plane CPUs show sentinel and SCX CPUs show 0..D-1)"
  else
    info "No map matching 'domain|cpu_to_dom' found via bpftool map show"
  fi
fi

echo ""
echo "=== 4. Container Cgroup Placement & SCHED_EXT Thread Policy (Policy = 7) ==="
SCOPES=$(find "${SCX_SLICE}" -maxdepth 1 -name "docker-*.scope" 2>/dev/null || true)
if [[ -n "${SCOPES}" ]]; then
  TOTAL_TIDS=0
  EXT_TIDS=0
  NON_EXT_TIDS=0
  for scope in ${SCOPES}; do
    SCOPE_CPUS=$(cat "${scope}/cpuset.cpus.effective" 2>/dev/null || echo "?")
    info "Found container scope $(basename "${scope}") | cpuset=${SCOPE_CPUS}"
    for tid in $(cat "${scope}/cgroup.threads" 2>/dev/null || true); do
      TOTAL_TIDS=$((TOTAL_TIDS + 1))
      POL=$(awk '/^policy/ {print $NF}' "/proc/${tid}/sched" 2>/dev/null || echo "-1")
      PSR=$(awk '{print $39}' "/proc/${tid}/stat" 2>/dev/null || echo "?")
      if [[ "${POL}" == "7" ]]; then
        EXT_TIDS=$((EXT_TIDS + 1))
      else
        NON_EXT_TIDS=$((NON_EXT_TIDS + 1))
        info "  [WARN] Non-SCHED_EXT thread TID=${tid} policy=${POL} on CPU=${PSR}"
      fi
    done
  done
  info "Container threads scanned: total=${TOTAL_TIDS}, SCHED_EXT(7)=${EXT_TIDS}, other=${NON_EXT_TIDS}"
  [[ "${TOTAL_TIDS}" -gt 0 && "${NON_EXT_TIDS}" -eq 0 ]] && ok "All ${TOTAL_TIDS} container threads are running under SCHED_EXT (policy 7)" || fail "Found ${NON_EXT_TIDS} container threads not in SCHED_EXT"
else
  info "No active docker-*.scope containers in ${SCX_SLICE} (invoke a warm function first to test thread policies)"
fi

echo ""
echo "=== 5. Stray SCHED_NORMAL / Control-Plane Threads on SCX CPUs ==="
FIRST_SCX_CPU=$(echo "${SCX_CPUS:-4}" | cut -d'-' -f1 | cut -d',' -f1)
STRAY=$(ps -eLo pid,psr,cls,comm --no-headers | awk -v min_cpu="${FIRST_SCX_CPU}" '$2 >= min_cpu && $3 != "EXT" && $4 !~ /^(kworker|migration|ksoftirqd|cpuhp|idle_inject|rcu)/ {print}' | head -n 10)
if [[ -z "${STRAY}" ]]; then
  ok "Zero non-EXT user processes running on SCX CPUs (>= ${FIRST_SCX_CPU})"
else
  fail "Found non-EXT processes on SCX CPUs (>= ${FIRST_SCX_CPU}):"
  echo "${STRAY}"
fi

echo ""
echo "=========================================="
echo "Summary: ${PASS} PASSED, ${FAIL} FAILED"
[[ "${FAIL}" -eq 0 ]]
