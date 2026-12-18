#!/usr/bin/env bash
set -euo pipefail

ACTION=${1:-all}
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
WORK_DIR=${WORK_DIR:-"$SCRIPT_DIR/../kernel-7.0-finesched"}
SOURCE_PACKAGE=${SOURCE_PACKAGE:-linux-hwe-7.0}
SOURCE_VERSION=${SOURCE_VERSION:-7.0.0-34.34~24.04.1}
RUNNING_RELEASE=$(uname -r)
CONFIG_FILE=${CONFIG_FILE:-"/boot/config-$RUNNING_RELEASE"}
PATCH_FILE="$SCRIPT_DIR/linux-7.0-iluvatar-kfuncs.patch"
LOCAL_VERSION=${LOCAL_VERSION:--iluvatar}
JOBS=${JOBS:-$(nproc)}

usage() {
	cat <<EOF
Usage: $0 [prepare|build|install|all]

Environment overrides:
  WORK_DIR       Source/build directory ($WORK_DIR)
  SOURCE_VERSION Ubuntu source version ($SOURCE_VERSION)
  CONFIG_FILE    Kernel config to reuse ($CONFIG_FILE)
  LOCAL_VERSION  Kernel release suffix ($LOCAL_VERSION)
  JOBS           Parallel build jobs ($JOBS)

The install stage installs generated image/header packages and updates GRUB.
It does not reboot or change the saved GRUB default.
EOF
}

source_dir() {
	find "$WORK_DIR" -maxdepth 1 -type d -name 'linux-hwe-7.0-*' -print -quit
}

prepare() {
	command -v apt-get >/dev/null
	command -v patch >/dev/null
	test -r "$CONFIG_FILE" || {
		echo "Cannot read kernel config: $CONFIG_FILE" >&2
		exit 1
	}

	mkdir -p "$WORK_DIR"
	sudo apt-get build-dep -y "$SOURCE_PACKAGE"
	sudo apt-get install -y dwarves fakeroot

	if [[ -z "$(source_dir)" ]]; then
		(
			cd "$WORK_DIR"
			apt-get source "$SOURCE_PACKAGE=$SOURCE_VERSION"
		)
	fi

	local src
	src=$(source_dir)
	if ! grep -q '^__bpf_kfunc void scx_bpf_switch_to_scx' "$src/kernel/sched/ext.c" ||
		! grep -q '^__bpf_kfunc void scx_bpf_switch_to_normal' "$src/kernel/sched/ext.c" ||
		! grep -q '^__bpf_kfunc u64 scx_bpf_task_ip' "$src/kernel/sched/ext.c"; then
		patch -d "$src" -p1 --forward < "$PATCH_FILE"
	fi

	cp "$CONFIG_FILE" "$src/.config"
	"$src/scripts/config" --file "$src/.config" --set-str LOCALVERSION "$LOCAL_VERSION"
	"$src/scripts/config" --file "$src/.config" --disable LOCALVERSION_AUTO
	"$src/scripts/config" --file "$src/.config" --set-str SYSTEM_TRUSTED_KEYS ""
	"$src/scripts/config" --file "$src/.config" --set-str SYSTEM_REVOCATION_KEYS ""
	make -C "$src" olddefconfig

	echo "Prepared $src using $CONFIG_FILE"
}

build() {
	local src
	src=$(source_dir)
	[[ -n "$src" && -f "$src/.config" ]] || {
		echo "Source is not prepared; run '$0 prepare' first." >&2
		exit 1
	}

	make -C "$src" -j"$JOBS" bindeb-pkg
	echo "Packages created under $(dirname "$src")"
}

install_packages() {
	local src package_dir
	local -a packages=()
	src=$(source_dir)
	[[ -n "$src" ]] || {
		echo "No prepared source tree under $WORK_DIR" >&2
		exit 1
	}
	package_dir=$(dirname "$src")

	shopt -s nullglob
	packages+=("$package_dir"/linux-headers-*"$LOCAL_VERSION"*.deb)
	packages+=("$package_dir"/linux-image-*"$LOCAL_VERSION"*.deb)
	packages+=("$package_dir"/linux-libc-dev_*"$LOCAL_VERSION"*.deb)
	shopt -u nullglob

	((${#packages[@]})) || {
		echo "No $LOCAL_VERSION packages found in $package_dir; run build first." >&2
		exit 1
	}

	if command -v mokutil >/dev/null && mokutil --sb-state 2>/dev/null | grep -q 'SecureBoot enabled'; then
		echo "Warning: Secure Boot is enabled; this unsigned local kernel may not boot." >&2
	fi

	printf 'Installing %s\n' "${packages[@]}"
	sudo dpkg -i "${packages[@]}"
	sudo update-grub

	echo "Kernel installed. Reboot manually, then verify with: uname -r"
}

case "$ACTION" in
	prepare)
		prepare
		;;
	build)
		build
		;;
	install)
		install_packages
		;;
	all)
		prepare
		build
		install_packages
		;;
	-h|--help|help)
		usage
		;;
	*)
		usage >&2
		exit 2
		;;
esac
