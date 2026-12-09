# Model card — PartsPlanner

*[Versión en español](model_card.es.md)*

Forecasting and stock policy for spare parts with intermittent demand. Two components: a
per-class forecast (statsforecast) and a per-part inventory policy chosen by Monte Carlo
simulation. The policy is the decision; the forecast feeds the app's fan chart and the planner's
view of next months.

## Intended use

- **User:** a spare-parts planner or after-sales manager.
- **Decision supported:** for each part, whether to stock it, which review policy to use
  ((R, S) monthly review or (s, S) continuous review) and at what level, to meet a fill-rate
  target by criticality at the lowest holding plus stockout cost.
- **Out of scope:** initial provisioning of new parts (no history), fixed ordering costs and
  joint orders, multi-echelon networks, safety-critical decisions without human review, and any
  use of the money figures as real costs (they come from a synthetic SKU master).

## Data

- **Sources:** see [`data/README.md`](../data/README.md) (licenses and checksums).
- **Period and coverage:** Car Parts, 2,674 monthly series from 1998-01 to 2002-03 (51 months),
  one catalogue of car parts; no personal data.
- **Synthetic components:** unit cost, criticality (A/B/C), lead time (lognormal mean and CV)
  and MOQ per part; a calibrated synthetic demand set validated against the real one
  ([`synthetic_validation.md`](synthetic_validation.md)) supports robustness checks
  (classification and method ranking); the results below use real demand only.

## Evaluation

- **Validation scheme:** rolling origin for the forecast (calibration, selection and
  evaluation windows in time order; each fit uses months up to its cut-off only). For the
  policy, a temporal hold-out: the demand model was chosen with data up to 1999-12 and the
  following 12 months, and the reported policies were fixed with data up to 2000-12 and replayed
  on the real demand that followed. Parts with no demand in the history window are excluded and
  reported separately.
- **Baselines:** a 12-month moving average for the forecast; for the policy, (s, S) with the
  reorder point from the normal approximation of lead-time demand, simulated and replayed under
  the same conditions.

<!-- results:tables:start -->
### Inventory policy on real demand

Policies fixed with data up to 2000-12, replayed on the real monthly demand of 2001-01 to 2002-03 (random demand days and lead times, 50 replicates). Fill-rate targets by criticality: A 98%, B 95%, C 90%. Costs per year in the units of the synthetic SKU master.

| Strategy | Fill rate | Parts meeting target | Total cost | Stockout cost | Inventory value |
|---|--:|--:|--:|--:|--:|
| Baseline: normal safety stock, (s, S) | 80.1% | 70.4% | 192,032 | 111,604 | 321,712 |
| Simulation-optimised (R, S) or (s, S) | 88.8% | 81.7% | 177,971 | 49,817 | 512,617 |

The simulation promised 96.3% vs 83.0%; real demand is less kind to both. Raising the baseline's target does not close the gap: its best real fill is 86.2% (target 99%) at a cost of 187,932.

### Forecast backtest

Rolling origin, horizons 1-3, 6 evaluation cutoffs (2001-07 to 2001-12) not used to choose methods. Metrics scaled by each part's mean absolute monthly change.

| Method | MASE | Scaled pinball | Scaled bias | 80% coverage |
|---|--:|--:|--:|--:|
| Baseline: WindowAverage(12) | 0.957 | 0.269 | −0.060 | 86.9% |
| Per-class selection (intermittent: TSB, lumpy: ADIDA, inactive: WindowAverage) | 0.955 | 0.269 | −0.077 | 85.8% |

Pinball difference, selection minus baseline: −0.0007 (95% bootstrap CI −0.0023 to +0.0009). No detectable gain: on this data, the intermittent-demand methods do not beat a 12-month moving average.
<!-- results:tables:end -->

Produced by `make evaluate` ([`src/parts_planner/results.py`](../src/parts_planner/results.py)).
The forecast does not beat its baseline. The deployed per-class methods (TSB, ADIDA) come from
the selection rule fixed before the first run and tie with the 12-month average; the stock policy
does not use the forecast (it resamples each part's history).

## Limitations

- 51 months of 1998–2002 data from one catalogue: few backtest windows and no evidence about
  other industries or recent supply conditions.
- The simulation resamples each part's last 24 months: it cannot produce a month larger than
  any in that window and assumes the past repeats (no trend). Simulated fill rates overstate
  real ones for both strategies.
- Money figures depend on the synthetic costs: the inventory report includes a sensitivity
  table where the advantage shrinks or reverses when holding is expensive and stockouts cheap.
- Monthly data allows one demand event per month; lead times and demand days within a month are
  simulated.

## Bias and fairness

- No people are scored; fairness in the usual sense does not apply.
- ABC classes use synthetic unit costs, so a value-based ranking can favour parts that only look
  expensive under the assumed distribution.
- Fill-rate targets by criticality are business choices; the model optimises cost given them
  and does not judge whether they are right.

## Ethical considerations

- For safety-critical parts, a stockout can stop a vehicle or a machine; recommendations should
  be reviewed by a planner, and criticality A should be set by people who know the consequences.
- Uploaded CSVs are processed in memory and never stored; the app collects no personal data.

## Reproducibility

`make setup && make all` with Python 3.11 or 3.12, pinned dependencies and fixed seeds.
