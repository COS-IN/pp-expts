# Iluvatar kernel patches

`linux-6.11-iluvatar-kfuncs.patch` archives the source-only changes from the
custom 6.11 kernel on `v-020`. It preserves commits `f35f2c075`, `85f2167cc`,
`cc0e7597c`, `fe5607145`, and `b7aecaaa4` while excluding generated build logs,
machine configs, and unrelated experimental commits.

Apply it to the original 6.11 tree with:

```sh
git am /path/to/linux-6.11-iluvatar-kfuncs.patch
```

The 7.0 port is separate because sched_ext internals and existing upstream
kfuncs must be checked against the exact Ubuntu source release.

`linux-7.0-iluvatar-kfuncs.patch` is the port for Ubuntu's
`linux-hwe-7.0` version `7.0.0-34.34~24.04.1`. It preserves the two custom task
migration kfuncs and the task-IP monitoring kfunc. The worker configuration can
select either the migration kfunc or `sched_setscheduler()` and can disable
task-IP monitoring.

Run the build in explicit stages:

```sh
bash build-install-linux-7.0-iluvatar.sh prepare
bash build-install-linux-7.0-iluvatar.sh build
bash build-install-linux-7.0-iluvatar.sh install
```

Or run all stages with `bash build-install-linux-7.0-iluvatar.sh all`. The
script copies the running kernel's `/boot/config-$(uname -r)`, adds the
`-iluvatar` local version, builds Debian packages, installs them, and updates
GRUB. It never reboots automatically.
