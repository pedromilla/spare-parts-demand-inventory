# Data

## Layout

| Folder | In git | Content |
|---|---|---|
| `raw/` | no | Downloaded files, untouched. Created by `make data`. |
| `interim/` | no | Intermediate tables. |
| `processed/` | no | Clean tables that pass the data contract. |
| `app/` | **yes** (< 5 MB total) | Precomputed artifacts the app reads. Larger files go to GitHub releases. |

## Sources and licenses

| Dataset | Source | License | File | SHA256 |
|---|---|---|---|---|
| Car Parts Dataset (without Missing Values), version 2 | [Zenodo record 4656021](https://zenodo.org/records/4656021) · DOI [10.5281/zenodo.4656021](https://doi.org/10.5281/zenodo.4656021) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | `raw/car_parts_dataset_without_missing_values.zip` (39,609 bytes) | `a0b1e87e2329098837e5cfd020e16a36e30efa9a29a1fae8d1bd3603dfefcfea` |

The checksum is pinned in `src/parts_planner/ingest.py`; `make data` fails on a mismatch.
The downloaded file also matches the MD5 published by Zenodo (`59849a426b797fd5b89f7890fa35ae18`).

## Attribution

Godahewa, R., Bergmeir, C., Webb, G., Hyndman, R., and Montero-Manso, P. (2020).
*Car Parts Dataset (without Missing Values)* (Version 2) [Data set]. Zenodo.
https://doi.org/10.5281/zenodo.4656021. Licensed under CC BY 4.0.

Part of the Monash Time Series Forecasting Repository. The series were extracted from the R package
*expsmooth* (Hyndman, R. J., 2015, *expsmooth: Data Sets from Forecasting with Exponential
Smoothing*, R package version 2). Changes made here: the monthly series are reshaped to a long
table (`sku_id`, `period`, `qty`); values are not modified.

## Source notes

- 2674 intermittent monthly series of car parts sales, January 1998 to March 2002 (51 months).
- The original dataset has missing values; this version replaces them with zeros (as published).
  Zeros therefore mix "no demand" with "not recorded"; this is a known limitation.
- No costs, lead times or criticality: those attributes are synthetic (Step 3.2).

## Data dictionary

| Table | Column | Type | Unit | Description |
|---|---|---|---|---|
| `processed/demand.parquet` | `sku_id` | str | — | Series name from the source (`T1` … `T2674`). |
| `processed/demand.parquet` | `period` | str | month | Calendar month, `YYYY-MM`. |
| `processed/demand.parquet` | `qty` | int64 | units | Units sold in the month, ≥ 0. |
| `processed/synthetic_demand.parquet` | `sku_id`, `period`, `qty` | as above | — | Synthetic SKUs `S0001` … `S2674`, same contract as `demand.parquet`; new SKUs only have rows from launch. |
| `processed/synthetic_profiles.parquet` | `sku_id` | str | — | Synthetic SKU. |
| | `p_occ`, `mean_size`, `cv2` | float | — | Generating parameters: monthly demand probability, mean size, target CV² of sizes. |
| | `launch_month` | int | month index | First active month (0 = start). |
| | `seasonal`, `obsolete`, `new`, `campaign` | bool | — | Phenomena applied to the SKU (ground truth for tests). |
| `processed/sku_master.parquet` | `sku_id` | str | — | Every SKU of `demand.parquet` (`T…`) and `synthetic_demand.parquet` (`S…`). |
| | `unit_cost` | float | currency units | Synthetic unit cost (> 0). |
| | `criticality` | str | — | `A` (vehicle or machine down), `B`, `C` (least critical). |
| | `lead_time_mean_d` | float | days | Mean supplier lead time. |
| | `lead_time_cv` | float | — | Lead-time coefficient of variation; lead times are lognormal with this mean and CV. |
| | `moq` | int64 | units | Minimum order quantity (≥ 1). |
| `processed/classification.parquet` | `sku_id`, `dataset` | str | — | SKU and source (`carparts` or `synthetic`); built by `make features`. |
| | `n_periods`, `n_demands` | int64 | months | Observed months and months with demand, up to `as_of`. |
| | `adi`, `cv2`, `zero_share`, `mean_size` | float | — | Intermittency statistics (`src/parts_planner/intermittency.py`); ADI follows the Croston convention. |
| | `annual_qty`, `annual_value` | float | units, currency | 12 × mean monthly units over the last 12 months (× unit cost). |
| | `sb_class` | str | — | Syntetos-Boylan class (ADI 1.32, CV² 0.49), or `insufficient` with < 2 demands. |
| | `inactive` | bool | — | No demand in the last 12 months. |
| | `demand_class` | str | — | `sb_class`, replaced by `inactive` when the flag is set. |
| | `abc_class`, `segment` | str | — | ABC by annual value (80 / 95 % cumulative cuts); `segment` = `<abc>-<demand_class>`. |
| | `as_of` | str | month | Last month used (no information after it). |
| `processed/backtest_raw.parquet` | `sku_id`, `cutoff`, `period`, `h`, `method` | str / int | — | Rolling-origin forecasts (`make train`): 18 cutoffs, horizons 1–3, 7 methods. |
| | `y`, `yhat` | float | units | Actual and forecast (clipped at 0). |
| `processed/forecast_raw.parquet` | as above | | | Every method fitted on all months; `y` is empty. |
| `processed/backtest_scored.parquet` | `scale`, `scale_eff`, `demand_class`, `group` | float / str | — | MASE scale and class as of each cutoff (`make evaluate`). |
| | `q2.5` … `q97.5` | float | units | Pooled split-conformal quantile forecasts (levels 50/80/95 %). |
| | `ae_s`, `err_s`, `pinball_s`, `cov50`, `cov80`, `cov95` | float | — | Scaled absolute error, scaled bias, scaled pinball, interval coverage. |
| `processed/forecasts.parquet` | `sku_id`, `period`, `h`, `method`, `group`, `yhat`, `q2.5` … `q97.5` | | units | Next 3 months per SKU with the method selected for its group (input to Step 3.5 and the app). |
| `processed/policy.parquet` | `sku_id`, `policy`, `level` | str / str / float | units | Recommended policy per Car Parts SKU (`make evaluate`): `RS` (monthly review, order up to `level`) or `sS` (reorder when inventory position ≤ `level`); `order_up_to` = S; `level` 0 (`RS`) or −1 (`sS`) means no stock. |
| `processed/policy.parquet` | `on_hand_avg`, `demand_yr`, `lost_yr`, `orders_yr`, `fill` | float | units, units/yr, share | Simulated average stock, yearly demand, lost units, orders and fill rate. |
| `processed/policy.parquet` | `inventory_value`, `holding_cost`, `stockout_cost`, `total_cost` | float | currency/yr | Synthetic-cost valuation (see `reports/inventory_policy.md`). |
| `processed/policy.parquet` | `target`, `met`, `at_grid_top`, `baseline_s`, `baseline_S`, `baseline_fill`, `baseline_cost` | float / bool | — | Fill target, whether it is met, grid-edge flag and the normal safety-stock baseline. |
| `processed/policy_grid.parquet` | `sku_id`, `kind`, `policy`, `level` + the simulated and cost columns above | | | Every simulated level (`grid_RS`, `grid_sS`) and baseline (`baseline`, `baseline@<target>`) per SKU. |
| `processed/frontier.parquet` | `target`, `strategy` + portfolio totals | | | Simulated efficient frontier: one fill target for every SKU, optimised vs normal baseline. |
| `processed/frontier_out_of_sample.parquet` | `target`, `strategy`, `simulated fill`, `real fill`, `real …` | | | Policies chosen on history up to 2000-12, then run on the real demand of 2001-01 … 2002-03. |
| `app/*.parquet`, `app/meta.json` | — | — | — | Versioned sample bundle read by the app (`make evaluate`, `app_data.py`, < 5 MB): Car Parts SKUs only. |
| `app/demand.parquet` | `sku_id`, `period`, `qty` | | units | Same as `processed/demand.parquet`. |
| `app/skus.parquet` | `sku_id`, class and ABC columns, master columns, `method` | | | One row per SKU: classification, synthetic master and forecast method. |
| `app/forecasts.parquet` | as `processed/forecasts.parquet` without `cutoff`, `demand_class`, `group` | | units | Next 3 months with intervals. |
| `app/policy_by_target.parquet` | `target_label`, `strategy`, `sku_id`, `policy`, `level`, `order_up_to` + simulated columns | | | Optimised and baseline policy per SKU for the criticality targets and each frontier target. |
| `app/frontier.parquet` | `source`, `target_label`, `strategy` + portfolio totals | | | Simulated frontier and the out-of-sample frontier on real demand. |

`processed/demand.parquet` (from `make data`): 136,374 rows = 2674 SKUs × 51 months,
1998-01 to 2002-03, 75.91 % of months with zero demand, 66,194 units in total.
Unique key: (`sku_id`, `period`). This is also the app contract for uploaded CSV files.
Contracts live in `src/parts_planner/schemas.py` (pandera).

## Synthetic data and assumptions

All synthetic tables come from `src/parts_planner/synth.py` with seed 42 (`make data`).

**Synthetic demand (calibrated on Car Parts).**
- Demand = occurrence (Bernoulli) × size (1 + negative binomial; Poisson or binomial when the
  target variance is at or below the mean).
- Per-SKU occurrence rate and mean size are bootstrapped from the 2674 measured Car Parts SKUs,
  with lognormal jitter (sd 0.15 on the log scale).
- Size variance follows a variance–mean law fitted on Car Parts
  (coefficients in `reports/synthetic_validation.md`). Re-using each SKU's own measured CV² was
  tried and fails the CV² check; it is kept in the report as an ablation.
- Phenomena (assumed shares): seasonality (30 % of SKUs), obsolescence with exponential decay
  (25 %), new SKUs with 13–30 months of history (8 %), and 3 campaign months affecting 20 % of
  SKUs. They change *when* demand happens: each SKU keeps its sampled rate over its active months.
- Validation (`reports/synthetic_validation.md`, regenerated by `make data`): two-sample KS on
  ADI, CV², zero share and size, with criterion D ≤ 0.10; Spearman ρ ≥ 0.80 between the
  forecasting-method rankings on real and synthetic data. Both criteria were fixed before the
  first run.

**Synthetic SKU master (assumptions, no public source).**
- `unit_cost`: lognormal, median 40, log-sd 1.0, correlated −0.3 with log demand rate
  (slow movers cost more). Floor 0.5.
- `criticality`: A 15 %, B 35 %, C 50 %, independent of demand.
- `lead_time_mean_d`: lognormal, median 21 days, log-sd 0.6, clipped to 2–180 days;
  `lead_time_cv`: uniform 0.1–0.6.
- `moq`: 1, 5 or 10 (40/40/20 %) when cost < 10; 1, 2 or 5 (60/30/10 %) for cost 10–100;
  1 above 100.
- Decisions that depend on these values are shown with sensitivity analysis (Step 3.5).

`app/` holds the app's sample bundle; an uploaded CSV is processed in memory and never stored.
