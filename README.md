# pp-expts

Experiment harness, worker configurations, traces, analysis tools, and CloudLab deployment scripts for posted-pricing vs. EEVDF / `sched_ext` experiments on Ilúvatar.

## Layout
- `run_experiment.py` — canonical experiment runner (see `ILUVATAR_EXPERIMENT_FLOW.md`).
- `run_*.sh` — experiment sweep launchers.
- `cmp_expt.py`, `tracecmp.py`, `plot_motiv_fig1.py` — comparison & plotting tools.
- `configurations/` — Ilúvatar worker JSON configs.
- `traces/` — invocation traces, function metadata CSVs, and trace generators.
- `setup-cpu-partition.sh`, `verify_scx_part.sh` — `scx.slice` CPU partitioning & IRQ pinning.
- `desktop-prep.sh` — desktop Ryzen miniPC power/frequency preparation.
- `kernel-patches/` — archived custom 6.11/7.0 `sched_ext` kfunc patches.
- `cloudlab/` — scripts and `geni-lib` profile to build and boot a single CloudLab disk image.
- `docs/` — design notes, plans, and `profiling-perm.md`.
- `iluvatar-faas/` — *(gitignored)* symlink (desktop) or clone (CloudLab) of `COS-IN/iluvatar-faas` (`late-binding-smc`).
- `results/` — *(gitignored)* symlink to results storage (`/data/results` on desktop, `/mydata/results` on CloudLab).

## Container Images
All custom local images are published on Docker Hub under `bleh123/`:
- `docker.io/bleh123/gz-md5-iluvatar-action:latest`
- `docker.io/bleh123/pcall-iluvatar-action:latest`
- `docker.io/bleh123/ml_inference-iluvatar-action:latest`
- `docker.io/bleh123/iluvatar-parsec:latest` (batch corunner)

See `cloudlab/images.txt` for the full list of images pulled during provisioning.

## CloudLab Quick Start
1. Instantiate 1 `UBUNTU24-64-STD` bare-metal node on CloudLab.
2. Clone this repo into `/opt/iluvatar/pp-expts`.
3. Run `sudo bash cloudlab/provision-image.sh stage1` (installs kernel 7.0 HWE), then reboot.
4. Run `sudo bash cloudlab/provision-image.sh stage2` (installs Docker/containerd/CNI/Rust/Python, clones & builds Ilúvatar, pulls all images).
5. Run a smoke test, then run `sudo bash cloudlab/provision-image.sh clean` and click **Create Disk Image** in the CloudLab UI.
6. Put the resulting image URN into `cloudlab/profile.py` to launch 1- or 2-node experiments.
