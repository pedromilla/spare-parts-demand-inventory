# Model card — PartsPlanner

*[English version](model_card.md)*

Pronóstico y política de stock para repuestos con demanda intermitente. Dos componentes: un
pronóstico por clase (statsforecast) y una política de inventario por pieza elegida por
simulación Monte Carlo. La política es la decisión; el pronóstico alimenta el fan chart de la app
y la mirada del planificador a los meses siguientes.

## Uso previsto

- **Usuario:** un planificador de repuestos o un gerente de postventa.
- **Decisión que apoya:** para cada pieza, si tenerla en stock, qué política de reposición usar
  ((R, S) con revisión mensual o (s, S) con revisión continua) y en qué nivel, para cumplir un
  fill rate objetivo por criticidad al menor costo de mantención más quiebres.
- **Fuera de alcance:** aprovisionamiento inicial de piezas nuevas (sin historia), costos fijos
  de pedido y pedidos conjuntos, redes multinivel, decisiones críticas para la seguridad sin
  revisión humana, y cualquier uso de las cifras en dinero como costos reales (salen de un
  maestro de SKU sintético).

## Datos

- **Fuentes:** ver [`data/README.md`](../data/README.md) (licencias y checksums).
- **Período y cobertura:** Car Parts, 2.674 series mensuales de 1998-01 a 2002-03 (51 meses),
  un solo catálogo de repuestos de autos; sin datos personales.
- **Componentes sintéticos:** costo unitario, criticidad (A/B/C), lead time (media y CV
  lognormal) y MOQ por pieza; una demanda sintética calibrada y validada contra la real
  ([`synthetic_validation.md`](synthetic_validation.md)) sirve para pruebas de robustez
  (clasificación y ranking de métodos); los resultados de abajo usan solo demanda real.

## Evaluación

- **Esquema de validación:** origen móvil para el pronóstico (ventanas de calibración, selección
  y evaluación en orden temporal; cada ajuste usa solo los meses hasta su corte). Para la
  política, una retención temporal: el modelo de demanda se eligió con datos hasta 1999-12 y los
  12 meses siguientes, y las políticas reportadas se fijaron con datos hasta 2000-12 y se
  aplicaron a la demanda real que vino después. Las piezas sin demanda en la ventana de historia
  se excluyen y se reportan aparte.
- **Baselines:** una media móvil de 12 meses para el pronóstico; para la política, (s, S) con el
  punto de reorden de la aproximación normal de la demanda en el lead time, simulada y aplicada
  en las mismas condiciones.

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

Generado por `make evaluate` ([`src/parts_planner/results.py`](../src/parts_planner/results.py)).
El pronóstico no supera a su baseline. Los métodos desplegados por clase (TSB, ADIDA) salen de la
regla de selección fijada antes de la primera corrida y empatan con la media de 12 meses; la
política de stock no usa el pronóstico (remuestrea la historia de cada pieza).

## Limitaciones

- 51 meses de datos de 1998–2002 de un solo catálogo: pocas ventanas de backtest y ninguna
  evidencia sobre otras industrias o condiciones de abastecimiento recientes.
- La simulación remuestrea los últimos 24 meses de cada pieza: no puede generar un mes mayor que
  todos los de esa ventana y supone que el pasado se repite (sin tendencia). Los fill rates
  simulados sobrestiman los reales en ambas estrategias.
- Las cifras en dinero dependen de los costos sintéticos: el reporte de inventario incluye una
  tabla de sensibilidad donde la ventaja se achica o se invierte si mantener es caro y el quiebre
  barato.
- Los datos mensuales permiten un evento de demanda por mes; los lead times y los días de demanda
  dentro del mes se simulan.

## Sesgos y equidad

- No se evalúa a personas; la equidad en el sentido habitual no aplica.
- Las clases ABC usan costos unitarios sintéticos, así que un ranking por valor puede favorecer
  piezas que solo parecen caras bajo la distribución supuesta.
- Los fill rates objetivo por criticidad son decisiones del negocio; el modelo optimiza el costo
  dados esos objetivos y no juzga si son correctos.

## Consideraciones éticas

- En piezas críticas para la seguridad, un quiebre puede detener un vehículo o una máquina: un
  planificador debe revisar las recomendaciones, y la criticidad A la deben fijar personas que
  conozcan las consecuencias.
- Los CSV subidos se procesan en memoria y nunca se guardan; la app no recolecta datos
  personales.

## Reproducibilidad

`make setup && make all` con Python 3.11 o 3.12, dependencias fijadas y semillas fijas.
