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
| `app/demo.parquet` | `asset_id` | str | — | Template demo asset identifier (replaced in Step 3.6). |
| `app/demo.parquet` | `period` | datetime | month | First day of the month. |
| `app/demo.parquet` | `value` | float | units | Seeded synthetic value, ≥ 0. |

`processed/demand.parquet` (from `make data`): 136,374 rows = 2674 SKUs × 51 months,
1998-01 to 2002-03, 75.91 % of months with zero demand, 66,194 units in total.
Unique key: (`sku_id`, `period`). This is also the app contract for uploaded CSV files.
Contracts live in `src/parts_planner/schemas.py` (pandera).

## Synthetic data and assumptions

- `app/demo.parquet` is a seeded synthetic demo table (seed 42) kept until the app is built.
- [SYNTHETIC_ASSUMPTION_1: added in Step 3.2 — what is synthetic, from which measured distributions, and how it was validated]
