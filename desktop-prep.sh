#!/bin/bash
set -euo pipefail

if [[ "$EUID" -ne 0 ]]; then
  exec sudo "$0" "$@"
fi

# Ryzen miniPC USB-PD current surge causes power shutoff at high loads.
MODE="flat"
POWER_MW=45000
P_MAX_KHZ=3200000
E_MAX_KHZ=1600000

while [[ $# -gt 0 ]]; do
  case "$1" in
    --pe)
      MODE="pe"
      shift
      ;;
    --flat)
      MODE="flat"
      shift
      ;;
    --power-mw)
      POWER_MW="$2"
      shift 2
      ;;
    --p-max)
      P_MAX_KHZ="$2"
      shift 2
      ;;
    --e-max)
      E_MAX_KHZ="$2"
      shift 2
      ;;
    -h|--help)
      echo "Usage: $0 [--flat | --pe] [--power-mw 45000] [--p-max 3200000] [--e-max 1600000]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

/home/prateeks/Downloads/RyzenAdj-master/ryzenadj \
  --stapm-limit="$POWER_MW" --fast-limit="$POWER_MW" --slow-limit="$POWER_MW"

if [[ "$MODE" == "flat" ]]; then
  echo 0 > /sys/devices/system/cpu/cpufreq/boost
  for cpu_dir in /sys/devices/system/cpu/cpu[0-9]*; do
    if [[ -w "$cpu_dir/cpufreq/scaling_max_freq" && -r "$cpu_dir/cpufreq/cpuinfo_max_freq" ]]; then
      cat "$cpu_dir/cpufreq/cpuinfo_max_freq" > "$cpu_dir/cpufreq/scaling_max_freq"
    fi
  done
  echo "Configured flat mode: boost=0, power=${POWER_MW} mW"
else
  # Enable boost so P-cores can exceed base 2.0 GHz, then immediately cap P-CCX and E-CCX.
  echo 1 > /sys/devices/system/cpu/cpufreq/boost
  for cpu_dir in /sys/devices/system/cpu/cpu[0-9]*; do
    [[ -r "$cpu_dir/cpufreq/amd_pstate_highest_perf" ]] || continue
    perf=$(cat "$cpu_dir/cpufreq/amd_pstate_highest_perf")
    min_f=$(cat "$cpu_dir/cpufreq/cpuinfo_min_freq")
    if (( perf >= 160 )); then
      target="$P_MAX_KHZ"
    else
      target="$E_MAX_KHZ"
    fi
    # Ensure scaling_min_freq <= target before lowering scaling_max_freq.
    cur_min=$(cat "$cpu_dir/cpufreq/scaling_min_freq")
    if (( cur_min > target )); then
      echo "$min_f" > "$cpu_dir/cpufreq/scaling_min_freq"
    fi
    echo "$target" > "$cpu_dir/cpufreq/scaling_max_freq"
  done
  echo "Configured P/E mode: P-cores=${P_MAX_KHZ} kHz, E-cores=${E_MAX_KHZ} kHz, power=${POWER_MW} mW"
fi
