# PartsPlanner — política de stock para repuestos que se venden poco

[![CI](https://github.com/pedromilla/spare-parts-demand-inventory/actions/workflows/ci.yml/badge.svg)](https://github.com/pedromilla/spare-parts-demand-inventory/actions/workflows/ci.yml)
![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-0E5A5C)
![Licencia: MIT](https://img.shields.io/badge/licencia-MIT-A4521B)

*[English version](README.md)*

![Demo animada: la app ubica 2.674 repuestos en el gráfico de clases de demanda ADI–CV², muestra un fan chart del pronóstico con el punto de reorden, mueve el deslizador de fill rate sobre la frontera de costo y reproduce una trayectoria simulada de stock.](reports/figures/demo.gif)

## Resumen

<!-- results:tldr:start -->
- **Dolor:** en Car Parts, el 75,9 % de los meses-pieza no vende nada y 1.969 de 2.674 piezas tienen demanda intermitente o irregular. Con el stock de seguridad normal de manual, solo el 70,4 % de las piezas cumplió su fill rate objetivo fuera de muestra y las ventas perdidas costaron 111.604 al año.
- **Modelo:** política (R, S) o (s, S) por pieza elegida por simulación Monte Carlo contra el stock de seguridad normal, fijada con datos hasta 2000-12 y probada en la demanda real de 2001-01 a 2002-03: fill rate 88,8 % frente a 80,1 %, costo total −7,3 %. En pronóstico, TSB/ADIDA por clase empata con la media móvil de 12 meses (pinball escalado 0,269 frente a 0,269).
- **Decisión:** reemplazar el stock de seguridad normal por la política simulada: más inventario (+59,3 % en valor) donde un quiebre cuesta más que mantener, y sin stock en 347 piezas (abastecimiento de emergencia). El método de pronóstico no es la palanca: la política no depende de él y los métodos empatan.
<!-- results:tldr:end -->

## Demo en vivo

- **App (Streamlit Community Cloud):** https://partsplanner.streamlit.app/
- **Respaldo estático (GitHub Pages, Python corriendo en el navegador con stlite):**
  https://pedromilla.github.io/spare-parts-demand-inventory/ (la primera carga descarga
  Python al navegador y puede tardar unos 20 segundos).

Ambas leen resultados precalculados de `data/app/` y nunca entrenan. También puedes subir tu
propio CSV en formato largo, `sku_id, period (YYYY-MM), qty` (hasta 300 piezas y 13–120 meses):
se procesa en memoria durante tu sesión y nunca se guarda. El costo unitario, la criticidad, el
lead time y el MOQ de las piezas subidas son supuestos que defines en la app. Pasos de
despliegue: [`docs/deploy.md`](docs/deploy.md).

## Datos y licencia

| Conjunto | Fuente | Licencia |
|---|---|---|
| Car Parts Dataset (without Missing Values), v2: 2674 series mensuales, 1998-01 a 2002-03 | [Zenodo, DOI 10.5281/zenodo.4656021](https://doi.org/10.5281/zenodo.4656021) (Godahewa et al., 2020; del paquete R expsmooth, Hyndman 2015) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Maestro de SKU sintético y demanda sintética calibrada (generados, semilla 42) | [`src/parts_planner/synth.py`](src/parts_planner/synth.py); validación en [`reports/synthetic_validation.md`](reports/synthetic_validation.md) | CC BY 4.0 (calibrado con Car Parts; misma atribución) |

La demanda es real; el costo unitario, la criticidad, el lead time y el MOQ son sintéticos,
porque los datos públicos no los traen. Por eso las cifras en dinero ilustran el método, no la
contabilidad de una empresa. Los datos crudos no se guardan en git: `make data` los descarga y
verifica su SHA256. Detalle, checksums y diccionario: [`data/README.md`](data/README.md).

## Enfoque

```mermaid
flowchart LR
    A["Demanda Car Parts<br/>2.674 piezas x 51 meses<br/>SHA256 verificado"] --> B["Contrato de datos<br/>pandera"]
    B --> C["Clases de demanda<br/>Syntetos-Boylan x ABC"]
    C --> F["Backtest de pronóstico<br/>origen móvil, 7 métodos<br/>vs media de 12 meses"]
    M["Maestro de SKU sintético<br/>costo, criticidad,<br/>lead time, MOQ"] --> P
    C --> P["Búsqueda de política<br/>Monte Carlo (R, S) y (s, S)<br/>nivel más barato que cumple"]
    P --> V["Prueba fuera de muestra<br/>demanda real posterior al corte<br/>vs stock de seguridad normal"]
    F --> X["Paquete de la app < 5 MB<br/>Streamlit + stlite"]
    V --> X
```

1. **Clasificar** cada pieza por patrón de demanda (ADI y CV², cortes 1,32 y 0,49) y por valor
   de consumo anual (ABC).
2. **Pronosticar** con statsforecast (Croston, SBA, TSB, ADIDA, IMAPA, AutoETS) e intervalos
   conformales; elegir un método por clase en ventanas de selección y compararlo con una media
   móvil de 12 meses en ventanas posteriores.
3. **Elegir una política de stock** por pieza: simular (R, S) y (s, S) en 12 niveles con lead
   time estocástico y ventas perdidas, costear mantención más quiebres ponderados por
   criticidad, y quedarse con el nivel más barato cuyo fill rate cumple el objetivo. El
   baseline es el punto de reorden de manual, con aproximación normal de la demanda en el lead
   time.
4. **Probar fuera de muestra:** fijar las políticas con datos hasta un corte y aplicar ambas
   estrategias a la demanda real que vino después.

## Resultados contra el baseline

Todas las cifras de esta sección y del resumen las escribe `make evaluate`
([`src/parts_planner/results.py`](src/parts_planner/results.py)) a partir de las salidas del
pipeline; ninguna se escribe a mano.

<!-- results:tables:start -->
### Política de inventario en demanda real

Políticas fijadas con datos hasta 2000-12 y aplicadas a la demanda mensual real de 2001-01 a 2002-03 (días de demanda y lead times aleatorios, 50 réplicas). Fill rate objetivo por criticidad: A 98 %, B 95 %, C 90 %. Costos anuales en las unidades del maestro de SKU sintético.

| Estrategia | Fill rate | Piezas que cumplen | Costo total | Costo de quiebre | Valor del inventario |
|---|--:|--:|--:|--:|--:|
| Baseline: stock de seguridad normal, (s, S) | 80,1 % | 70,4 % | 192.032 | 111.604 | 321.712 |
| Optimizada por simulación, (R, S) o (s, S) | 88,8 % | 81,7 % | 177.971 | 49.817 | 512.617 |

La simulación prometía 96,3 % frente a 83,0 %; la demanda real es menos amable con ambas. Subir el objetivo del baseline no cierra la brecha: su mejor fill rate real es 86,2 % (objetivo 99 %) con un costo de 187.932.

### Backtest de pronóstico

Origen móvil, horizontes 1-3, 6 cortes de evaluación (2001-07 a 2001-12) que no se usaron para elegir métodos. Métricas escaladas por el cambio mensual absoluto medio de cada pieza.

| Método | MASE | Pinball escalada | Sesgo escalado | Cobertura 80 % |
|---|--:|--:|--:|--:|
| Baseline: WindowAverage(12) | 0,957 | 0,269 | −0,060 | 86,9 % |
| Selección por clase (intermittent: TSB, lumpy: ADIDA, inactive: WindowAverage) | 0,955 | 0,269 | −0,077 | 85,8 % |

Diferencia de pinball, selección menos baseline: −0,0007 (IC 95 % bootstrap −0,0023 a +0,0009). Sin ganancia detectable: en estos datos, los métodos para demanda intermitente no superan a una media móvil de 12 meses.
<!-- results:tables:end -->

Reportes completos (en inglés): [clasificación](reports/classification.md) ·
[backtest de pronóstico](reports/forecast_backtest.md) ·
[política de inventario](reports/inventory_policy.md) (con sensibilidad de costos) ·
[validación de datos sintéticos](reports/synthetic_validation.md) ·
[model card](reports/model_card.es.md).

## Cómo reproducir

```bash
make setup   # .venv + dependencias fijadas (app, pipeline y desarrollo)
make all     # data -> features -> train -> evaluate (evaluate tarda unos 8 minutos)
make app     # app Streamlit en http://localhost:8501
make stlite  # copia estática en build/stlite/ (sírvela con: python -m http.server -d build/stlite)
make figures # gráficos de la app en PNG en reports/figures/ (necesita Chrome o Chromium)
make lint test
```

Python 3.11 o 3.12. Las semillas están fijas en `src/parts_planner/config.py`. La app solo
necesita `requirements.txt` (numpy, pandas, pyarrow, plotly, streamlit); scipy y statsforecast
son extras del pipeline.

## Limitaciones, sesgos y ética

- **Datos antiguos y cortos:** un solo catálogo de repuestos de autos, 1998–2002, 51 meses por
  pieza. Los métodos que necesitan historias largas o estacionalidad no pueden lucirse aquí.
- **Costos sintéticos:** las cifras en dinero dependen de costos unitarios, lead times y
  penalizaciones por quiebre supuestos. Si mantener cuesta el doble y el quiebre la mitad, la
  política simulada cuesta más que el baseline (tabla de sensibilidad en el reporte de
  inventario).
- **La simulación es optimista:** remuestrea los últimos 24 meses de cada pieza, así que no
  puede generar un mes mayor que todos los de esa ventana. Los resultados de arriba son sobre
  demanda real, no sobre la simulación.
- **Piezas nuevas:** las piezas sin demanda en la ventana de historia quedan sin stock en ambas
  estrategias; el aprovisionamiento inicial queda fuera de alcance.
- **Sesgos:** las clases ABC dependen del costo unitario sintético, así que el ranking por valor
  es un supuesto; los objetivos por criticidad (A 98 %, B 95 %, C 90 %) son decisiones del
  negocio, no salidas del modelo.
- **Ética:** sin datos personales. La app no tiene formularios que recolecten datos ni guarda
  archivos subidos. En piezas críticas para la seguridad un quiebre no es solo un costo: un
  planificador debe revisar la recomendación antes de aplicarla.
- Model card: [`reports/model_card.es.md`](reports/model_card.es.md).

## Próximos pasos

- Ajustar lead time, costo y criticidad con una extracción real del ERP (el contrato CSV ya
  acepta cualquier fuente).
- Aprovisionar piezas nuevas a partir de atributos de piezas similares.
- Agregar costo fijo de pedido y una bodega central con concesionarios (multinivel).
- Probar un modelo global (LightGBM con pérdida Tweedie) contra el mismo baseline de 12 meses.

---

Código bajo [licencia MIT](LICENSE) © Pedro Milla. Los datos conservan su licencia original.
