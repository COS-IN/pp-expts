# Task: Implement Online Self-Calibrating Pigouvian Congestion Pricing in `iluvatar_worker` (`scx1` branch)

## 1. Repository & System Context
We are extending `iluvatar_worker` (Rust, Tokio async runtime) on the `scx1` branch to add a new dispatch mode: `CongestionPricing`.

### Architecture & Non-Redundancy Principle
* **`scx1` Already Has PELT-Like Monitoring & Domain Maps:** Recent commits on `scx1` already implement PELT-like domain utilization/runnable tracking, per-domain DSQs, inter-domain work stealing, and execution telemetry in BPF and Rust.
* **Strict Single-Source-of-Truth Rule (No Redundant State or Logging):**
  * **Do NOT** create duplicate BPF maps or parallel Rust `in_flight` / `active_cpu_demand` accumulators for metrics `scx1` already tracks. Read directly from `scx1`'s existing BPF domain telemetry structs/maps.
  * **Do NOT** add verbose per-invocation `info!`/`debug!` log lines or duplicate metric CSV/JSON writers. Hook into `iluvatar_worker`'s existing `tracing` spans (use `trace!` only on the hot path) and existing periodic worker status/metrics summaries if needed.
  * Keep `scx1`'s existing **inter-domain work stealing** intact in `ops.dispatch` so the kernel remains host-wide work-conserving.

---

## 2. Mathematical Model (PELT Utilization + Online Self-Calibration)

All benefit and toll terms are expressed in physical **welfare-weighted milliseconds** ($\text{ms}^{1-\beta}$).

### 2.1 Normalized Domain Load ($\rho_d$) from `scx1` PELT Telemetry
Map `scx1`'s existing per-domain PELT metrics into a single dimensionless load ratio $\rho_d \ge 0$ (where $\rho_d = 1.0$ means all $C$ physical cores on domain $d$ are 100% saturated):
* If `scx1` exposes PELT `runnable_avg` (which includes runqueue wait pressure and grows past `1.0` under overload), set $\rho_d = \text{runnable\_avg}_d / \text{DOMAIN\_CAP}_d$.
* If `scx1` exposes on-CPU `util_avg` (capped at `1.0`) alongside `nr_running`, combine them without double-counting:
  $$\rho_d \;=\; \max\!\left(\frac{\text{util\_avg}_d}{\text{DOMAIN\_CAP}_d},\; \frac{\text{nr\_running}_d}{C}\right)$$

### 2.2 Online Supply Curves (Zero-Config Priors + Optional JSON Override)
1. **Warm Stretch Curve $\sigma_{\text{warm}}(\rho_d)$:**
   * **Uncontended regime ($\rho_d \le 1.0$):** $\sigma_{\text{warm}}(\rho_d) = 1.0$ ($\Delta\sigma_{\text{warm}} = 0$ — strictly work-conserving below full domain saturation, avoiding low-load DVFS artifacts).
   * **Over-saturated regime ($\rho_d > 1.0$):**
     $$\sigma_{\text{warm}}(\rho_d) \;=\; 1.0 + \theta_{\text{warm}}\,(\rho_d - 1.0)$$
     * **Initialization:** $\theta_{\text{warm}} = 1.0$ by default (or seeded from optional `invocation.pricing_calibration` in worker config JSON).
     * **Online update (active unless `freeze_calibration = true`):** When a warm invocation completes with realized domain load $\rho_{\text{obs}} > 1.05$ and execution time $T_{\text{exec}}$, compute $s_{\text{obs}} = \text{clamp}(T_{\text{exec}} / S_i, 1.0, 4.0)$ and update slope $\theta_{\text{warm}}$ via slow EWMA ($\alpha = 0.02$):
       $$\theta_{\text{obs}} = \frac{s_{\text{obs}} - 1.0}{\rho_{\text{obs}} - 1.0}, \qquad \theta_{\text{warm}} \leftarrow \text{clamp}\big((1 - \alpha)\,\theta_{\text{warm}} + \alpha\,\theta_{\text{obs}},\, 0.25,\, 3.0\big)$$
   * **Task-Specific Marginal Stretch $\Delta\sigma_{\text{warm}}(\rho_d, \eta_0)$:**
     Admitting task $0$ with CPU duty cycle $\eta_0 \in (0, 1]$ shifts normalized domain load by $\Delta\rho_0 = \eta_0 / C$:
     $$\Delta\sigma_{\text{warm}}(\rho_d, \eta_0) \;=\; \sigma_{\text{warm}}(\rho_d + \Delta\rho_0) - \sigma_{\text{warm}}(\rho_d)$$
   * **Sub-Saturation I/O Overlap Credit $\Delta\mu_{\text{warm}}(\rho_d, \eta_0)$:**
     When $\rho_d < 1.0$ and $\eta_0 < 0.8$ (off-CPU stalls leave spare cycles), $\Delta\mu_{\text{warm}} = \max(0.0, \min(1.0 - \rho_d, 1.0 - \eta_0) / C)$; $0.0$ otherwise.
2. **Cold-Boot Contention Slope $\theta_{\text{cold}}$:**
   * Prior $\theta_{\text{cold}} = 1.5$ (or loaded from optional config). Updated via EWMA ($\alpha = 0.05$) when a cold boot finishes alongside $k_{d,\text{cold}} \ge 2$ concurrent boots on domain $d$.
   * Marginal cold stretch: $\Delta\sigma_{\text{cold}}(k_{d,\text{cold}}) = \theta_{\text{cold}} \cdot \frac{k_{d,\text{cold}} + 1}{C}$.
3. **Home-Domain Cache Affinity $\phi_{\text{aff}}$:**
   * Default `0.05` (or from optional config), favoring $d_{\text{home}} = \text{hash}(\text{fqdn}) \bmod D$ to avoid unnecessary cross-domain work-stealing cache misses when domains are equally loaded.

### 2.3 Per-Function Demand & Duty-Cycle EWMAs ($S_i, T_{\text{boot}, i}, \eta_i$)
* **Priors (before first run):** $S_{\text{init}} = 10.0\text{ ms}$, $T_{\text{boot, init}} = 250.0\text{ ms}$, $\eta_{\text{init}} = 0.8$.
* **Online updates (reusing `scx1` per-task CPU runtime + Ilúvatar completion stats):**
  * **CPU duty cycle $\eta_i$:** Updated via EWMA from $\text{clamp}(\text{cpu\_exec\_ns} / \text{wall\_exec\_ns},\, 0.05,\, 1.0)$ (using `scx1`'s existing per-task runtime counter if exposed; otherwise derived from `util_avg` delta / default `0.8`).
  * **De-stretched warm duration $S_i$:** Only update $S_i$'s EWMA when realized $\rho_{\text{obs}} \le 1.0$ (or normalize by dividing $T_{\text{exec}} / \sigma_{\text{warm}}(\rho_{\text{obs}})$) so overload stretch never poisons $S_i$ upward.
* **Delay Valuation & Anti-Starvation Aging:**
  * Base valuation: $w_i = S_i^{-\beta}$ (default $\beta = 1.0$).
  * Queued effective valuation after waiting $t_{\text{wait}}$ ms:
    $$w_{i,\text{eff}}(t_{\text{wait}}) \;=\; w_i \cdot \left(1.0 + \frac{t_{\text{wait}}}{2.0 \cdot S_i}\right)$$

### 2.4 Net Welfare Gain: $B_0(d) - P_d(0)$
For task $0$ on candidate domain $d$ with live `scx1` load $\rho_d$ and residual active time $r_{\min, d}$ ($0.0$ if $\rho_d < 1.0$, otherwise $\max(0.25\text{ ms}, t_{\text{earliest\_finish}, d} - t_{\text{now}})$):

1. **Private Benefit $B_0(d)$:**
   $$B_0(d) = w_{0,\text{eff}} \Big[ \max\!\big(r_{\min, d}\,\sigma_{\text{warm}}(\rho_d),\, 0.01\big) - S_0\,\Delta\sigma_{\text{warm}}(\rho_d, \eta_0) + \mathbb{I}[d = d_{\text{home}}]\,\phi_{\text{aff}}\,S_0 \Big]$$
2. **Arnott–Kraus Factored Social Toll $P_d(0)$:**
   * **Active warm externality:** $\big(\Delta\sigma_{\text{warm}}(\rho_d, \eta_0) \cdot W_{\text{act}, d}\big) \cdot S_0$
   * **Cold-boot stampede toll:** $\mathbb{I}[\text{cold}_0] \cdot \big(\Delta\sigma_{\text{cold}}(k_{d,\text{cold}}) \cdot W_{\text{act}, d}\big) \cdot T_{\text{boot}, 0}$
   * **Queue backlog externality:** $\Phi_d(\mathcal{Q}_d) = r_{\min, d}\,\Delta\sigma_{\text{warm}}(\rho_d, \eta_0) \cdot W_{\text{q}, d}$
   * **Creation & I/O-overlap credits:**
     $$\Gamma_d = \mathbb{I}[\text{cold}_0 \land \neg b_f] \cdot w_{0,\text{eff}}\,T_{\text{boot}, 0}\,\min(m_f, C) \;+\; \Delta\mu_{\text{warm}}(\rho_d, \eta_0) \cdot S_0\,W_{\text{q}, d}$$
   * **Total Toll:** $P_d(0) = \text{warm\_toll} + \text{cold\_toll} + \Phi_d(\mathcal{Q}_d) - \Gamma_d$

### 2.5 Routing, Work-Conservation Override & Admission
1. **Candidate Selection:** Evaluate $d_{\text{home}} = \text{hash}(\text{fqdn}) \bmod D$ and one uniformly sampled non-home domain $d_{\text{spill}}$; pick $d^* = \arg\max [B_0(d) - P_d(0)]$.
2. **Global Work-Conservation Override:** If $B_0(d^*) - P_{d^*}(0) \le 0$, scan `scx1`'s domain telemetry for any domain $d_{\text{idle}}$ with $\rho_{d_{\text{idle}}} < 1.0$. If found, override $d^* \leftarrow d_{\text{idle}}$ and admit immediately.
3. **Admit vs. Queue:** If net gain $> 0$ (or idle override triggered), increment $W_{\text{act}, d^*}$ (and $k_{d^*,\text{cold}}$ if cold), record expected finish time, and dispatch to `scx.slice/domain_{d^*}`. Otherwise, enforce `max_queue_per_domain` (default `64`) and push onto $\mathcal{Q}_{d^*}$ ordered by $w_{i,\text{eff}}$.
4. **Completion Drain:** On task completion on domain $d$, decrement $W_{\text{act}, d}$, update online EWMAs ($\theta_{\text{warm}}, \theta_{\text{cold}}, S_i, \eta_i$), and pop/admit from $\mathcal{Q}_d$ while $B_{\text{head}}(d) - P_d(\text{head}) > 0$.

---

## 3. Agent TODO Checklist

- [ ] **1. Audit `scx1` Branch Telemetry & Logging First:**
  - Inspect recent commits on `scx1` (`git log -n 10 --stat`) to locate existing BPF maps (PELT domain utilization, `nr_running`, per-task runtime) and Rust telemetry readers.
  - Reuse those exact structs/readers directly—**do not** add duplicate BPF maps, duplicate `in_flight` counters, or extra per-request log files/spam.
- [ ] **2. Extend Worker Configuration (`iluvatar_worker`):**
  - Add `CongestionPricing` to the invocation dispatch mode enum.
  - Add optional config fields with zero-config defaults: `welfare_beta` (`1.0`), `cores_per_domain` (auto-detected from cgroup/topology, fallback `4`), `max_queue_per_domain` (`64`), and optional `pricing_calibration` override (`theta_warm`, `theta_cold`, `phi_aff`, `freeze_calibration`).
- [ ] **3. Implement `CongestionPricingCoordinator` (`src/services/invocation/congestion_pricing.rs`):**
  - Read $\rho_d$ directly from `scx1`'s existing BPF domain telemetry (with graceful fallback when `scx` is unloaded).
  - Track only what BPF does not know: per-domain `active_weight_sum` ($W_{\text{act}, d}$), `queue_weight_sum` ($W_{\text{q}, d}$), `cold_booting` ($k_{d,\text{cold}}$), `expected_finishes_ms` min-heap, and aged waiting queue $\mathcal{Q}_d$.
  - Protect coordinator state with `parking_lot::Mutex` (never held across `.await` points) and use a single monotonic Rust clock (`std::time::Instant`).
- [ ] **4. Wire Into Dispatcher & Container Lifecycle:**
  - Connect `route_or_enqueue`, `on_cold_boot_finished`, and `on_completion` to `iluvatar_worker`'s invocation path and container pool (`has_idle_warm_container`, `num_containers_starting`).
  - Keep `StockQueue`, `NoQueuePo2`, and `scx1` inter-domain work stealing completely unchanged.
- [ ] **5. Write Unit & Integration Tests:**
  - Test zero-config startup (no `pricing_calibration` JSON), optional calibration override + `freeze_calibration`, PELT sub-saturation admission ($\rho_d < 1.0$), heavy-vs-short gating + anti-starvation aging at $\rho_d \ge 1.0$, idle-domain work-conservation override, and cold-start deduplication credit.
