Objective: Implement the clean-room, late-binding Social Marginal Cost (SMC) congestion pricing architecture across `congestion_pricing.rs`, `cpu_q_invoke.rs`, and `acquire_cores`, preserving all existing `scx1` BPF maps, PELT polling, systemd/Docker cgroup plumbing, and telemetry scripts.

Scope & Git Hygiene:
- Work on a new branch off current HEAD (e.g., `git checkout -b late-binding-smc`).
- Do NOT modify any `scx1` BPF C code or kernel map schemas.
- Rewrite `congestion_pricing.rs` clean-room (do not carry over admission-time `preferred_domain` fields, split `warm_toll`/`queue_toll` paths, or `rho_knee` dead-zone hacks).
- Inspect `cpu_q_invoke.rs` and the resource manager (`acquire_cores`): strip all legacy admission-time domain binding, `cold_wave_coalescing` branches, and independent `power_of_two` fallback logic (or `git checkout <pre-pricing-commit>` on those two files first if cleaner) before wiring the three late-binding hooks below.
- Call this new policy 'posted_price'
- Config / CLI key: posted_price
- Rust enum variant: PostedPrice
- Coordinator / module: PostedPriceCoordinator (either in posted_price.rs or as a clean variant alongside the legacy policy if you want side-by-side ablations)
- Paper / Matplotlib legend: PostedPrice
---

### 1. Clean-Room 3-Stage Pipeline (`congestion_pricing.rs`)

Implement three strictly separated stages so load estimation and pure CPU pricing stay modular:

#### Stage A: Pluggable `DomainLoadEstimator` Trait + `UnitFootprintEstimator`
Define:
- `pub struct DomainLoadEstimate { pub effective_rho: f64, pub active_weight: f64 }`
- `pub trait DomainLoadEstimator: Send + Sync`:
  - `fn on_dispatch(&mut self, domain: DomainId, fqdn: &str, weight: f64);`
  - `fn on_complete(&mut self, domain: DomainId, fqdn: &str, weight: f64);`
  - `fn on_boot_start(&mut self, domain: DomainId, fqdn: &str);`
  - `fn on_boot_end(&mut self, domain: DomainId, fqdn: &str);`
  - `fn on_pelt_sample(&mut self, domain: DomainId, pelt_util: f64, pelt_runnable: f64);`
  - `fn predict(&self, domain: DomainId) -> DomainLoadEstimate;`
- Implement `UnitFootprintEstimator` as the initial default (`u_f = 1.0`, `u_boot = 1.0`, `b_d = 0.0`):
  - `effective_rho = (in_flight_count + active_boot_count) / cores_per_domain`
  - `active_weight = sum(weight of active invocations on domain)` (use kernel-reported `W_d` if available and non-zero, or track in-flight weights cleanly).
  - Store latest kernel `pelt_util` per domain for telemetry logging and future NLMS/RLS calibration.

#### Stage B: Pure Narrow-Waist Unit Pricer (`domain_cpu_price`)
- `pub struct DomainUnitPrice { pub sigma_d: f64, pub p_d: f64 }`
- `pub fn domain_cpu_price(est: DomainLoadEstimate, cores_per_domain: f64) -> DomainUnitPrice`
- Zero Ilúvatar state (no `fqdn`, `C_boot`, or container state).
- `sigma_d` (unit self-slowdown factor): smoothly increasing from `0.0` in `est.effective_rho` (no flat zero dead zone at moderate load, so quieter domains are strictly cheaper).
- `p_d` (marginal co-runner externality rate per unit CPU time): `est.active_weight * phi(est.effective_rho)`, rising superlinearly as `effective_rho -> 1.0+`.

#### Stage C: Unified SMC Shopper (`invocation_price` & `rank_domains_for_dispatch`)
Keep all terms in identical **welfare units** (`weight * time`) matching marginal benefit `B_i = w_0 * s_i`, where `w_0 = s_i.powf(-beta)`:
- `private_cost = w_0 * unit.sigma_d * s_i`
- `externality_cost = unit.p_d * s_i`
- `state_cost =`
  - `0.0` if an idle warm container for `fqdn` exists on domain `d` (checked via app-level `container.last_domain`),
  - `w_0 * C_mig` if an idle warm container exists on another domain `d' != d` (`C_mig ≈ 2.5 ms`, `MIGRATION_COST_BOOT_FRACTION = 0.01`),
  - `w_0 * (C_boot(d) - Gamma_create)` if running on `d` requires a cold boot.
- `total_price P_i(d) = private_cost + externality_cost + state_cost`
- `rank_domains_for_dispatch(...) -> (Vec<DomainId>, DispatchPriceSnapshot)`:
  - Evaluates `P_i(d)` across all `d in 0..num_domains` using fresh `DomainLoadEstimator::predict(d)`.
  - Sorts ascending by `P_i(d)` with deterministic round-robin or `fqdn`-hash tie-breaking across equally priced empty domains.
  - Exposes a lightweight helper for express-lane (`hello`) invocations that returns `[warm_domain, least_loaded...]` from the same coordinator so there is no second placement policy anywhere.
  - Cold-start admission rule: allow a cold boot on `d* = ranked[0]` only when `P_i(d*) <= B_i`; otherwise defer the boot.

---

### 2. Three Late-Binding Dispatch Touchpoints (`cpu_q_invoke.rs` & `acquire_cores`)

1. **Admission / Queueing (`pricing_queue`):**
   - Order queued invocations by `w_0 = s_i^(-beta)`.
   - Store NO `preferred_domain` on queued items.
   - Ensure deferred cold-start invocations never spin-block or head-of-line block `WarmIdle` invocations behind them in `pricing_queue`.

2. **Dispatch-Time Ranking & Lock-Free Acquisition:**
   - Right after popping an invocation to execute (and before `acquire_cores`), acquire a brief read lock on `CongestionPricingCoordinator`, call `rank_domains_for_dispatch`, and **release the lock**.
   - Never hold the coordinator lock while calling `acquire_cores`.
   - Change `acquire_cores` to accept `&[DomainId]` instead of `Option<DomainId>`, removing `power_of_two` completely.
   - Inside `acquire_cores`, atomically acquire cores from the first domain in the ranked slice that currently has free capacity (spilling down `[d_(1), ..., d_(D)]` only when higher-ranked domains are full) and return `actual_domain`.

3. **1:1 Attribution & Lifecycle Callbacks:**
   - Immediately upon `acquire_cores` returning `actual_domain`:
     - Call `coordinator.on_dispatch(actual_domain, fqdn, w_0)` (and `on_boot_start` if cold).
     - Update the container handle's app-level `last_domain = Some(actual_domain)`.
     - Update the BPF cgroup assignment map (`cgroup_assigned_to_function`) with `(actual_domain, s_i, w_0)`.
     - Emit the dispatch-time telemetry record tagged with `actual_domain`.
   - On invocation completion and boot completion, call `on_complete(actual_domain, fqdn, w_0)` and `on_boot_end(actual_domain, fqdn)` (use RAII/drop guards if helpful so early errors never leak in-flight counts).

---

### 3. Telemetry & `analyze_congestion_prices.py`

- Emit candidate-domain pricing telemetry at **dispatch time** (not enqueue time) so timestamps align with kernel PELT samples.
- Include per-domain fields: `effective_rho`, `pelt_util`, `sigma_d`, `p_d`, `private_cost`, `externality_cost`, `state_cost`, `total_price`, `benefit_B_i`, `toll_to_benefit = total_price / benefit_B_i`, and `actual_domain`.
- Update `analyze_congestion_prices.py` to plot linear-scale, dimensionless `toll_to_benefit` (and unit price) vs. `pelt_util` in `unit_congestion_price_vs_pelt.png`, plus per-domain dispatch counts and attribution consistency checks.

---

### 4. Unit Tests & Benchmark Verification

1. **Unit Tests (must pass before benchmarking):**
   - **Unit parity:** Verify `private_cost`, `externality_cost`, `state_cost`, and `B_i` scale consistently across both short (`s_i = 2 ms`) and long (`s_i = 400 ms`) functions under `beta = 0.5`.
   - **Monotonicity:** Verify `domain_cpu_price` is strictly increasing in `effective_rho` from `0.0` upward with no flat dead zone.
   - **Locality vs. spill:** Verify warm-domain preference holds when balanced and spills to a quieter domain once `sigma_d0 - sigma_d*` savings exceed `C_mig / s_i`.
   - **Atomic spill & 1:1 accounting:** Verify `acquire_cores(&[d0, d1, ...])` spills to `d1` when `d0` is full and updates `on_dispatch`, `last_domain`, and BPF assignment on `d1`.
   - **No HOL blocking:** Verify a deferred cold boot (`P_i(d*) > B_i`) does not block a `WarmIdle` invocation behind it.
   - **Leak-free lifecycle:** Verify in-flight and boot counts return to `0` across normal completions and error paths.

2. **Benchmark 1 — Baseline Recovery (`hzga-mmpp-5-6.csv`):**
   - Run `cpu24-d4`, `beta=0.5`, `prewarms=1`.
   - Run `analyze_congestion_prices.py` and confirm:
     - Warm mean E2E recovers to `~202 ms` (`012756` level) with no wait/acquire regression.
     - Balanced dispatch counts across `d0..d3` and 100% 1:1 `actual_domain` match.

3. **Benchmark 2 — Overload Validation (`hzga-mmpp-5-7.csv`):**
   - Run the exact same frozen configuration on `hzga-mmpp-5-7.csv`.
   - Compare E2E mean and `hello` p99 against `local-cfs` (`533 ms` mean, `3.87 s` `hello` p99).
   - Generate and inspect `unit_congestion_price_vs_pelt.png` to confirm a smooth, monotonic rise in congestion price across the full PELT range.
