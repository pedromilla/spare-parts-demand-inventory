# PartsPlanner — stock policy for spare parts that sell rarely

[![CI](https://github.com/pedromilla/spare-parts-demand-inventory/actions/workflows/ci.yml/badge.svg)](https://github.com/pedromilla/spare-parts-demand-inventory/actions/workflows/ci.yml)
![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-0E5A5C)
![License: MIT](https://img.shields.io/badge/license-MIT-A4521B)

*[Versión en español](README.es.md)*

![Animated demo: the app plots the car parts on the ADI–CV² demand-class chart, shows a forecast fan chart with the recommended stock level, moves the fill-rate slider along the cost frontier and plays a simulated stock path.](reports/figures/demo.gif)

## TL;DR

<!-- results:tldr:start -->
- **Pain:** in Car Parts, 75.9% of part-months sell nothing and 1,969 of 2,674 parts have intermittent or lumpy demand. With the textbook normal safety stock, only 70.4% of parts met their fill-rate target out of sample, and lost sales cost 111,604 a year.
- **Model:** a per-part (R, S) or (s, S) policy chosen by Monte Carlo simulation vs the normal safety stock, fixed with data up to 2000-12 and tested on real demand from 2001-01 to 2002-03: fill rate 88.8% vs 80.1%, total cost −7.3%. For forecasting, TSB/ADIDA by class ties with a 12-month moving average (scaled pinball 0.269 vs 0.269).
- **Decision:** replace the normal safety stock with the simulated policy: more inventory (+59.3% in value) where a stockout costs more than holding, and no stock on 347 parts (emergency supply). The forecasting method is not the lever: the policy does not depend on it and the methods tie.
<!-- results:tldr:end -->

## In plain words

<!-- results:plain:start -->
**The problem.** A parts distributor or a workshop handles thousands of spare parts that sell a few times a year. Keep too few and the customer waits while the vehicle or machine stands still; keep too many and money sits on the shelf. In the data used here (2,674 car parts), a part sold nothing at all in 75.9% of the months.

**The usual method** sets a safety stock assuming monthly sales follow a bell curve (the normal distribution). That works for products that sell every month, not for parts that sell nothing for months and then several at once: some parts end up short and others overstocked.

**What PartsPlanner does.** For each part it simulates many possible months from that part's own sales history and the supplier's delivery time, and picks the cheapest ordering rule that meets the service target (for example, serving 95% of what customers ask for straight from the shelf). The answer is a concrete rule per part: when to order and up to how much.

**Result on real sales.** The rules were set with data up to 2000-12 and tested on what actually sold from 2001-01 to 2002-03: out of every 100 units customers asked for, PartsPlanner would have served 89 straight away and the usual method 80, at a 7.3% lower annual cost (holding stock plus lost sales). In exchange it holds more stock (+59.3% in value), placed where running out costs the most. Quantities sold are real; costs are synthetic assumptions.
<!-- results:plain:end -->

## Live demo

- **App (Streamlit Community Cloud):** https://partsplanner.streamlit.app/
- **Static backup (GitHub Pages, Python running in your browser with stlite):**
  https://pedromilla.github.io/spare-parts-demand-inventory/ (the first load downloads
  Python into the browser and can take about 20 seconds).

Both read precomputed results from `data/app/` and never train. You can also upload your own
CSV in long format, `sku_id, period (YYYY-MM), qty` (up to 300 parts and 13–120 months): it is
processed in memory for your session and never stored. Unit cost, criticality, lead time and
MOQ for uploaded parts are assumptions you set in the app. The interface is in Spanish.
Deployment steps (in Spanish): [`docs/deploy.md`](docs/deploy.md).

### Using the demo (5 minutes, no expertise needed)

The interface is in Spanish; these steps use its labels.

1. **Open the app** and open the «Guía rápida» (quick guide) at the top: the problem, why the
   approach pays off and the key words (fill rate, stockout, lead time).
2. **1. Datos (data):** keep the Car Parts sample or upload your CSV.
3. **2. Clasificación (classification):** optionally drag the mouse over the chart to lasso a
   group of parts; the rest of the app then works on those parts only.
4. **3. Pronóstico (forecast):** pick a part; the copper line is the stock it should hold.
5. **4. Política de inventario (stock policy):** move the service-target slider and switch to
   «Demanda real» (real demand) to see the test on real sales.
6. **5. Stock simulado (simulated stock):** watch both rules face the same demand for 24
   months; move «Simulación» for another draw.
7. **6. Descarga (download):** get each part's ordering rule as a CSV.

Each section opens with its conclusion in one sentence. Next to each chart, «Cómo leerlo» (how
to read it) sums it up in three points and «Más detalle» (more detail) explains it in full.

### Reading each chart

**1. Demand classification.** Each dot is a part. Further right, it sells less often (ADI: average
months between sales); higher up, the quantity varies more from one sale to the next (CV²). The
dashed lines split four types: smooth (bottom left, the easiest to plan), erratic, intermittent
and lumpy (top right, the hardest). Almost every part sits on the right: sporadic sales, exactly
where the usual method fails.

![Scatter of parts by ADI and CV² with the Syntetos-Boylan cut-off lines; almost all dots lie right of the ADI cut-off, in the intermittent and lumpy zones.](reports/figures/v1_clasificacion.png)

**2. Forecast.** Grey bars: sales each month. Dotted line: expected average sales for the next 3
months; the shaded bands show the likely range (the lightest covers almost every scenario).
Copper line: the recommended stock level; it sits above the forecast because stock must cover
what sells while the supplier's order is on its way, and the months with large sales.

![Monthly sales of one part as grey bars, a flat forecast with shaded bands for the next 3 months and a horizontal copper line at the recommended stock level.](reports/figures/v2_pronostico.png)

**3. Stock policy.** Each dot sums up the whole catalogue for one service target. Further right,
more service (fill rate: out of 100 units asked for, how many are served on the spot); lower,
less annual cost. Bottom right is best. On real sales, the copper curve (PartsPlanner) lies to
the right of and below the grey one (usual method), and the grey one cannot reach those service
levels even when asked for a higher target.

![Two curves of annual cost against fill rate on real demand: the grey curve of the usual method stops earlier; the copper curve of PartsPlanner reaches higher fill rates at lower cost.](reports/figures/v3_frontera.png)

**4. Simulated stock.** A 24-month film of one part, with the same demand for both rules. The line
drops with each sale and jumps when an order arrives; crosses at zero are lost sales. A good rule
rarely hits zero without holding too much.

![Two step lines of stock on hand over 24 months: PartsPlanner's copper line stays higher; the usual method's grey line hits zero several times, with crosses marking lost sales.](reports/figures/v4_stock.png)

## Data and license

| Dataset | Source | License |
|---|---|---|
| Car Parts Dataset (without Missing Values), v2: 2674 monthly series, 1998-01 to 2002-03 | [Zenodo, DOI 10.5281/zenodo.4656021](https://doi.org/10.5281/zenodo.4656021) (Godahewa et al., 2020; from R package expsmooth, Hyndman 2015) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Synthetic SKU master and calibrated synthetic demand (generated, seed 42) | [`src/parts_planner/synth.py`](src/parts_planner/synth.py); validation in [`reports/synthetic_validation.md`](reports/synthetic_validation.md) | CC BY 4.0 (calibrated on Car Parts; same attribution) |

The demand is real; unit cost, criticality, lead time and MOQ are synthetic, because the
public data has none. Money figures therefore illustrate the method, not a company's books.
Raw data is not stored in git: `make data` downloads it and verifies its SHA256. Details,
checksums and data dictionary: [`data/README.md`](data/README.md).

## Approach

```mermaid
flowchart LR
    A["Car Parts demand<br/>2,674 parts x 51 months<br/>SHA256 verified"] --> B["Data contract<br/>pandera"]
    B --> C["Demand classes<br/>Syntetos-Boylan x ABC"]
    C --> F["Forecast backtest<br/>rolling origin, 7 methods<br/>vs 12-month average"]
    M["Synthetic SKU master<br/>cost, criticality,<br/>lead time, MOQ"] --> P
    C --> P["Policy search<br/>Monte Carlo (R, S) and (s, S)<br/>cheapest level meeting the target"]
    P --> V["Out-of-sample replay<br/>real demand after the cut-off<br/>vs normal safety stock"]
    F --> X["App bundle < 5 MB<br/>Streamlit + stlite"]
    V --> X
```

1. **Classify** each part by demand pattern (ADI and CV², cut-offs 1.32 and 0.49) and by
   annual consumption value (ABC).
2. **Forecast** with statsforecast (Croston, SBA, TSB, ADIDA, IMAPA, AutoETS) and
   split-conformal intervals; pick a method per class on selection windows and compare it with
   a 12-month moving average on later windows.
3. **Choose a stock policy** per part: simulate (R, S) and (s, S) at 12 levels with stochastic
   lead time and lost sales, cost holding plus stockouts weighted by criticality, and keep the
   cheapest level whose fill rate meets the target. The baseline is the textbook reorder point
   from a normal approximation of lead-time demand.
4. **Check out of sample:** fix the policies with data up to a cut-off and replay both
   strategies on the real demand that followed.

## Results vs baseline

Every figure in this section and in the TL;DR is written by `make evaluate`
([`src/parts_planner/results.py`](src/parts_planner/results.py)) from the pipeline outputs;
none is typed by hand.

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

Full reports: [classification](reports/classification.md) ·
[forecast backtest](reports/forecast_backtest.md) ·
[inventory policy](reports/inventory_policy.md) (with cost sensitivity) ·
[synthetic data validation](reports/synthetic_validation.md) ·
[model card](reports/model_card.md).

## Reproduce

```bash
make setup   # .venv + pinned dependencies (app, pipeline and dev)
make all     # data -> features -> train -> evaluate (evaluate takes about 8 minutes)
make app     # Streamlit app on http://localhost:8501
make stlite  # static copy in build/stlite/ (serve it with: python -m http.server -d build/stlite)
make figures # the app's charts as PNG in reports/figures/ (needs Chrome or Chromium)
make lint test
```

Python 3.11 or 3.12. Seeds are fixed in `src/parts_planner/config.py`. The app only needs
`requirements.txt` (numpy, pandas, pyarrow, plotly, streamlit); scipy and statsforecast are
pipeline extras.

## Limitations, bias and ethics

- **Old and short data:** one catalogue of car parts, 1998–2002, 51 months per part. Methods
  that need long histories or seasonality cannot show their value here.
- **Synthetic costs:** money figures depend on assumed unit costs, lead times and stockout
  penalties. With holding twice as expensive and stockouts half as costly, the simulated policy
  costs more than the baseline (sensitivity table in the inventory report).
- **The simulation is optimistic:** it resamples each part's last 24 months, so it cannot
  produce a month larger than any in that window. The results above report real demand, not
  the simulation.
- **New parts:** parts with no demand in the history window get no stock under both
  strategies; initial provisioning is out of scope.
- **Bias:** ABC classes depend on the synthetic unit cost, so the value ranking is an
  assumption; criticality targets (A 98 %, B 95 %, C 90 %) are business choices, not model
  output.
- **Ethics:** no personal data. The app has no forms that collect data and stores no uploads.
  For safety-critical parts a stockout is not only a cost: a planner should review the
  recommendation before acting on it.
- Model card: [`reports/model_card.md`](reports/model_card.md).

## Next steps

- Fit lead time, cost and criticality from a real ERP extract (the CSV contract already
  accepts any source).
- Provision new parts from similar parts' attributes.
- Add fixed ordering costs and a central warehouse with dealers (multi-echelon).
- Try a global model (LightGBM with Tweedie loss) against the same 12-month baseline.

---

Code under the [MIT License](LICENSE) © Pedro Milla. Data keeps its original license.
