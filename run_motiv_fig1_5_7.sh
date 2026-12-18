#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

TRACE="traces/hzga-mmpp-5-7.csv"
META="traces/hzga-16-meta.csv"
CFS_CFG="configurations/local-cfs.json"
M24_CFG="configurations/m24-size-fifo-cfs.json"

DRY_RUN=0
PROFILE_FLAG="--profile"

for arg in "$@"; do
  case "$arg" in
    -d|--dry-run) DRY_RUN=1 ;;
    --no-profile) PROFILE_FLAG="" ;;
    -h|--help)
      echo "Usage: $0 [--dry-run] [--no-profile]"
      echo "Runs missing hzga-mmpp-5-7 experiments for motiv fig1, skipping existing completed runs, then plots."
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

if [[ "$DRY_RUN" -eq 0 && -n "$PROFILE_FLAG" ]]; then
  sudo -n true 2>/dev/null || sudo -v
fi

is_completed() {
  local dir="$1"
  [[ -f "${dir}/analysis/summary.json" && -f "${dir}/analysis/function_summary.csv" ]]
}

run_case() {
  local res_dir="$1"
  local name="$2"
  local purpose="$3"
  local cfg="$4"
  shift 4

  if is_completed "$res_dir"; then
    echo "[SKIP] $name (already exists: $res_dir)"
    return 0
  fi

  local cmd=(
    python3 run_experiment.py
    --trace "$TRACE"
    --metadata "$META"
    --config "$cfg"
    --prewarms 1
    --name "$name"
    --purpose "$purpose"
    --results "$res_dir"
  )
  if [[ -n "$PROFILE_FLAG" ]]; then
    cmd+=("$PROFILE_FLAG")
  fi
  cmd+=("$@")
  if [[ "$DRY_RUN" -eq 1 ]]; then
    cmd+=(--dry-run)
  fi

  echo "[RUN]  $name -> $res_dir"
  if [[ "$DRY_RUN" -eq 0 && -n "$PROFILE_FLAG" ]]; then
    sudo -n true 2>/dev/null || sudo -v
  fi
  "${cmd[@]}"
}

PP_JSON_BASE='{"welfare_beta":0.5,"cores_per_domain":24,"load_estimator":"util_weighted","pooled_cold_admission":true}'
PP_JSON_NICE='{"welfare_beta":0.5,"cores_per_domain":24,"load_estimator":"util_weighted","pooled_cold_admission":true,"eevdf_nice_hints":true}'

for OC in 24 36; do
  # 1. EEVDF (stock Linux CFS/EEVDF, fineloadbalancing=null)
  if [[ "$OC" -eq 24 ]]; then
    EEVDF_FCFS_DIR="$ROOT/results/eevdf-baseline-hzga-mmpp-5-7"
    EEVDF_FCFS_NAME="hzga-mmpp-5-7-eevdf-baseline"
  else
    EEVDF_FCFS_DIR="$ROOT/results/eevdf-oc36-hzga-mmpp-5-7"
    EEVDF_FCFS_NAME="hzga-mmpp-5-7-eevdf-oc36"
  fi
  run_case "$EEVDF_FCFS_DIR" "$EEVDF_FCFS_NAME" \
    "EEVDF + FCFS (oc=${OC}) on hzga-mmpp-5-7" "$CFS_CFG" \
    --set "limits.cpu_max=${OC}" \
    --set "container_resources.cpu_resource.count=${OC}"

  run_case "$ROOT/results/minheap-eevdf-oc${OC}-hzga-mmpp-5-7" \
    "hzga-mmpp-5-7-minheap-eevdf-oc${OC}" \
    "EEVDF + SJF/minheap (oc=${OC}) on hzga-mmpp-5-7" "$CFS_CFG" \
    --set "limits.cpu_max=${OC}" \
    --set "container_resources.cpu_resource.count=${OC}" \
    --set 'invocation.queue_policies.CPU="minheap"'

  run_case "$ROOT/results/minheap-ed-eevdf-oc${OC}-hzga-mmpp-5-7" \
    "hzga-mmpp-5-7-minheap-ed-eevdf-oc${OC}" \
    "EEVDF + minheap_ed (oc=${OC}) on hzga-mmpp-5-7" "$CFS_CFG" \
    --set "limits.cpu_max=${OC}" \
    --set "container_resources.cpu_resource.count=${OC}" \
    --set 'invocation.queue_policies.CPU="minheap_ed"'

  run_case "$ROOT/results/posted-price-eevdf-oc${OC}-hzga-mmpp-5-7" \
    "hzga-mmpp-5-7-posted-price-eevdf-oc${OC}" \
    "EEVDF + posted_price (oc=${OC}) on hzga-mmpp-5-7" "$CFS_CFG" \
    --set "limits.cpu_max=${OC}" \
    --set "container_resources.cpu_resource.count=${OC}" \
    --set 'invocation.queue_policies.CPU="posted_price"' \
    --set "invocation.posted_price=${PP_JSON_BASE}"

  # 2. EEVDF + nice hints
  run_case "$ROOT/results/fcfs-eevdf-nice-oc${OC}-hzga-mmpp-5-7" \
    "hzga-mmpp-5-7-fcfs-eevdf-nice-oc${OC}" \
    "EEVDF+nice + FCFS (oc=${OC}) on hzga-mmpp-5-7" "$CFS_CFG" \
    --set "limits.cpu_max=${OC}" \
    --set "container_resources.cpu_resource.count=${OC}" \
    --set 'invocation.posted_price={"eevdf_nice_hints":true}'

  run_case "$ROOT/results/minheap-eevdf-nice-oc${OC}-hzga-mmpp-5-7" \
    "hzga-mmpp-5-7-minheap-eevdf-nice-oc${OC}" \
    "EEVDF+nice + SJF/minheap (oc=${OC}) on hzga-mmpp-5-7" "$CFS_CFG" \
    --set "limits.cpu_max=${OC}" \
    --set "container_resources.cpu_resource.count=${OC}" \
    --set 'invocation.queue_policies.CPU="minheap"' \
    --set 'invocation.posted_price={"eevdf_nice_hints":true}'

  run_case "$ROOT/results/minheap-ed-eevdf-nice-oc${OC}-hzga-mmpp-5-7" \
    "hzga-mmpp-5-7-minheap-ed-eevdf-nice-oc${OC}" \
    "EEVDF+nice + minheap_ed (oc=${OC}) on hzga-mmpp-5-7" "$CFS_CFG" \
    --set "limits.cpu_max=${OC}" \
    --set "container_resources.cpu_resource.count=${OC}" \
    --set 'invocation.queue_policies.CPU="minheap_ed"' \
    --set 'invocation.posted_price={"eevdf_nice_hints":true}'

  run_case "$ROOT/results/posted-price-eevdf-nice-oc${OC}-hzga-mmpp-5-7" \
    "hzga-mmpp-5-7-posted-price-eevdf-nice-oc${OC}" \
    "EEVDF+nice + posted_price (oc=${OC}) on hzga-mmpp-5-7" "$CFS_CFG" \
    --set "limits.cpu_max=${OC}" \
    --set "container_resources.cpu_resource.count=${OC}" \
    --set 'invocation.queue_policies.CPU="posted_price"' \
    --set "invocation.posted_price=${PP_JSON_NICE}"

  # 3. M24 (Middleware '24 size_fifo_cfs: <=100ms FIFO 8c + >100ms CFS 16c)
  run_case "$ROOT/results/m24-size-fifo-cfs-oc${OC}-hzga-mmpp-5-7" \
    "hzga-mmpp-5-7-m24-size-fifo-cfs-oc${OC}" \
    "M24 size_fifo_cfs (oc=${OC}) on hzga-mmpp-5-7" "$M24_CFG" \
    --set "limits.cpu_max=${OC}" \
    --set "container_resources.cpu_resource.count=${OC}"
done

if [[ "$DRY_RUN" -eq 0 ]]; then
  python3 plot_motiv_fig1.py
else
  echo "[DRY-RUN] Skipping plot_motiv_fig1.py"
fi
