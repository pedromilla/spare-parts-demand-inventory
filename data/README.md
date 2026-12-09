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
| [DATASET_NAME] | [DATASET_URL] | [DATASET_LICENSE] | `raw/[FILE]` | `[SHA256]` |

Checksums are pinned in the download code (`src/parts_planner/`); `make data` fails on a mismatch.

## Attribution

[ATTRIBUTION_TEXT_AS_REQUIRED_BY_THE_LICENSE]

## Data dictionary

| Table | Column | Type | Unit | Description |
|---|---|---|---|---|
| `app/demo.parquet` | `asset_id` | str | — | Demo asset identifier (`A01`, `A02`, …). |
| `app/demo.parquet` | `period` | datetime | month | First day of the month. |
| `app/demo.parquet` | `value` | float | units | Seeded synthetic value, ≥ 0. |

Contracts live in `src/parts_planner/schemas.py` (pandera).

## Synthetic data and assumptions

- `app/demo.parquet` is a seeded synthetic demo table (seed 42) used only by the template.
- [SYNTHETIC_ASSUMPTION_1: what is synthetic, from which measured distributions, and how it was validated]
