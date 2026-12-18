#!/usr/bin/env bash
# Provision a CloudLab UBUNTU24-64-STD staging node for single-image capture.
#
# Usage (from /opt/iluvatar/pp-expts):
#   sudo bash cloudlab/provision-image.sh stage1   # Install Ubuntu 7.0 HWE kernel, then reboot
#   sudo bash cloudlab/provision-image.sh stage2   # Install deps, build Iluvatar, pull Docker images
#   sudo bash cloudlab/provision-image.sh clean    # Strip caches & Rust target/ before Create Disk Image
#
# Environment overrides:
#   INSTALL_ROOT=/opt/iluvatar
#   ILU_GIT_URL=https://github.com/COS-IN/iluvatar-faas.git
#   ILU_BRANCH=late-binding-smc
#   BUILD_PROFILE=release          # release or debug
#   CNI_PLUGINS_VER=v1.6.2
#   KEEP_RUST_TOOLCHAIN=1          # 1 to keep rustup/cargo in image, 0 to remove on clean
#   KEEP_TARGET_DIR=0              # 0 (default) cleans target/ (~40 GB) during clean stage
#   PULL_CORUNNER=0                # 1 to also pull bleh123/iluvatar-parsec:latest

set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run as root (sudo)." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXPT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
INSTALL_ROOT="${INSTALL_ROOT:-/opt/iluvatar}"
ILU_DIR="${EXPT_ROOT}/iluvatar-faas"
ILU_GIT_URL="${ILU_GIT_URL:-https://github.com/COS-IN/iluvatar-faas.git}"
ILU_BRANCH="${ILU_BRANCH:-late-binding-smc}"
BUILD_PROFILE="${BUILD_PROFILE:-release}"
CNI_PLUGINS_VER="${CNI_PLUGINS_VER:-v1.6.2}"
KEEP_RUST_TOOLCHAIN="${KEEP_RUST_TOOLCHAIN:-1}"
KEEP_TARGET_DIR="${KEEP_TARGET_DIR:-0}"
PULL_CORUNNER="${PULL_CORUNNER:-0}"
RUSTUP_HOME="${RUSTUP_HOME:-/opt/rust/rustup}"
CARGO_HOME="${CARGO_HOME:-/opt/rust/cargo}"

export DEBIAN_FRONTEND=noninteractive

stage1() {
  echo "=== [stage1] Updating apt & installing Ubuntu 24.04 HWE 7.0 kernel ==="
  apt-get update
  apt-get install -y --no-install-recommends \
    linux-generic-hwe-24.04 \
    linux-tools-generic-hwe-24.04 \
    linux-tools-common \
    ca-certificates curl git locales

  echo "=== [stage1] Ensuring UTF-8 locale (required for Ilúvatar path) ==="
  locale-gen en_US.UTF-8 C.UTF-8
  update-locale LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8

  echo "=== [stage1] Setting newest installed kernel as GRUB default ==="
  update-grub
  echo ""
  echo "[stage1] Done. Reboot the node now (sudo reboot), then run:"
  echo "  sudo bash ${SCRIPT_DIR}/provision-image.sh stage2"
}

stage2() {
  local kver
  kver="$(uname -r)"
  echo "=== [stage2] Running on kernel ${kver} ==="
  if [[ ! -f "/boot/config-${kver}" ]] || ! grep -q '^CONFIG_SCHED_CLASS_EXT=y' "/boot/config-${kver}"; then
    echo "WARNING: CONFIG_SCHED_CLASS_EXT=y not found in /boot/config-${kver}." >&2
    echo "Make sure you rebooted into the HWE 7.0 kernel after stage1." >&2
    exit 1
  fi

  echo "=== [stage2] Installing runtime, BPF, and Python dependencies ==="
  apt-get update
  apt-get install -y --no-install-recommends \
    build-essential pkg-config clang llvm libelf-dev zlib1g-dev \
    libssl-dev protobuf-compiler libclang-dev \
    docker.io containerd \
    golang-go \
    jq rsync tmux screen vim htop iproute2 iptables \
    python3 python3-pip python3-venv python3-numpy python3-scipy python3-matplotlib \
    ansible \
    linux-tools-"${kver}" || true

  echo "=== [stage2] Configuring containerd and Docker ==="
  mkdir -p /etc/containerd /etc/docker
  cat > /etc/containerd/config.toml <<'EOF'
disabled_plugins = ["cri"]
EOF
  cat > /etc/docker/daemon.json <<'EOF'
{
  "cgroup-parent": "scx.slice",
  "exec-opts": ["native.cgroupdriver=systemd"]
}
EOF
  systemctl enable containerd docker
  systemctl restart containerd docker

  echo "=== [stage2] Installing CNI plugins (${CNI_PLUGINS_VER}) and cnitool ==="
  mkdir -p /opt/cni/bin
  curl -fsSL "https://github.com/containernetworking/plugins/releases/download/${CNI_PLUGINS_VER}/cni-plugins-linux-amd64-${CNI_PLUGINS_VER}.tgz" \
    | tar -C /opt/cni/bin -xz
  if [[ ! -x /opt/cni/bin/cnitool ]]; then
    GOBIN=/opt/cni/bin go install github.com/containernetworking/cni/cnitool@latest
    rm -rf /root/go
  fi

  echo "=== [stage2] Installing Rust toolchain into /opt/rust (captured in image) ==="
  export RUSTUP_HOME CARGO_HOME
  export PATH="${CARGO_HOME}/bin:${PATH}"
  if [[ ! -x "${CARGO_HOME}/bin/rustup" ]]; then
    mkdir -p "${RUSTUP_HOME}" "${CARGO_HOME}"
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --no-modify-path --profile minimal
  fi
  cat > /etc/profile.d/rust-opt.sh <<EOF
export RUSTUP_HOME=${RUSTUP_HOME}
export CARGO_HOME=${CARGO_HOME}
export PATH="${CARGO_HOME}/bin:\$PATH"
EOF

  echo "=== [stage2] Cloning/updating iluvatar-faas (${ILU_BRANCH}) ==="
  if [[ ! -d "${ILU_DIR}/.git" ]]; then
    rm -f "${ILU_DIR}"
    git clone --branch "${ILU_BRANCH}" --single-branch "${ILU_GIT_URL}" "${ILU_DIR}"
  else
    git -C "${ILU_DIR}" fetch origin "${ILU_BRANCH}"
    git -C "${ILU_DIR}" checkout "${ILU_BRANCH}"
  fi

  echo "=== [stage2] Building Iluvatar (${BUILD_PROFILE}) ==="
  local ilu_src="${ILU_DIR}/src/Ilúvatar"
  pushd "${ilu_src}" >/dev/null
  # rust-toolchain.toml selects 1.88.0 automatically
  if [[ "${BUILD_PROFILE}" == "release" ]]; then
    cargo build --release --bins
    local bin_src="${ilu_src}/target/release"
  else
    cargo build --bins
    local bin_src="${ilu_src}/target/debug"
  fi
  mkdir -p "${INSTALL_ROOT}/bin"
  for b in iluvatar_worker iluvatar_load_gen iluvatar_worker_cli iluvatar_controller iluvatar_energy_mon; do
    if [[ -f "${bin_src}/${b}" ]]; then
      cp -f "${bin_src}/${b}" "${INSTALL_ROOT}/bin/${b}"
      chmod +x "${INSTALL_ROOT}/bin/${b}"
    fi
  done
  popd >/dev/null

  echo "=== [stage2] Pulling Docker images from ${SCRIPT_DIR}/images.txt ==="
  while IFS= read -r img; do
    img="${img%%#*}"
    img="$(echo "${img}" | xargs)"
    [[ -z "${img}" ]] && continue
    echo "--- Pulling ${img} ---"
    docker pull "${img}"
  done < "${SCRIPT_DIR}/images.txt"

  if [[ "${PULL_CORUNNER}" == "1" ]]; then
    docker pull docker.io/bleh123/iluvatar-parsec:latest
  fi

  echo "=== [stage2] Setting world-readable/executable permissions on ${INSTALL_ROOT} ==="
  chmod -R a+rX "${INSTALL_ROOT}" "${RUSTUP_HOME}" "${CARGO_HOME}"

  echo ""
  echo "[stage2] Done. Next:"
  echo "  1. Run a smoke test: sudo bash ${SCRIPT_DIR}/boot-setup.sh && python3 ${EXPT_ROOT}/run_experiment.py --dry-run"
  echo "  2. Run cleanup:      sudo bash ${SCRIPT_DIR}/provision-image.sh clean"
  echo "  3. In CloudLab UI, click 'Create Disk Image'."
  df -h /
}

clean() {
  echo "=== [clean] Cleaning caches & temporary files before snapshot ==="
  rm -rf /tmp/iluvatar /tmp/iluvatar-* /tmp/*.tar.gz

  if [[ "${KEEP_TARGET_DIR}" == "0" && -d "${ILU_DIR}/src/Ilúvatar/target" ]]; then
    echo "Removing ${ILU_DIR}/src/Ilúvatar/target (pre-built binaries remain in ${INSTALL_ROOT}/bin)..."
    rm -rf "${ILU_DIR}/src/Ilúvatar/target"
    # Symlink target/release (and debug) bin locations so existing scripts find pre-built binaries
    mkdir -p "${ILU_DIR}/src/Ilúvatar/target/release" "${ILU_DIR}/src/Ilúvatar/target/debug"
    for b in "${INSTALL_ROOT}/bin"/iluvatar_*; do
      [[ -f "$b" ]] || continue
      ln -sf "$b" "${ILU_DIR}/src/Ilúvatar/target/release/$(basename "$b")"
      ln -sf "$b" "${ILU_DIR}/src/Ilúvatar/target/debug/$(basename "$b")"
    done
  fi

  if [[ "${KEEP_RUST_TOOLCHAIN}" == "0" ]]; then
    rm -rf /opt/rust /etc/profile.d/rust-opt.sh
  else
    rm -rf "${CARGO_HOME}/registry/cache" "${CARGO_HOME}/registry/src"
  fi

  # Remove old kernels except the currently running one
  local cur_kver
  cur_kver="$(uname -r)"
  dpkg -l 'linux-image-*' 'linux-headers-*' 2>/dev/null \
    | awk '/^ii/{print $2}' \
    | grep -v -E "(${cur_kver}|generic-hwe-24\.04|linux-image-generic|linux-headers-generic)" \
    | xargs -r apt-get purge -y || true

  apt-get autoremove -y
  apt-get clean
  rm -rf /var/lib/apt/lists/*
  rm -rf /root/.cache /root/.bash_history /root/go
  find "${EXPT_ROOT}" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true

  echo "=== [clean] Disk usage ==="
  df -h /
  echo "Ready for CloudLab 'Create Disk Image'."
}

case "${1:-}" in
  stage1) stage1 ;;
  stage2) stage2 ;;
  clean)  clean ;;
  *)
    echo "Usage: $0 {stage1|stage2|clean}" >&2
    exit 1
    ;;
esac
