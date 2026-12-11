"""Plain-language texts for readers who are not inventory experts.

The app (Spanish) and the generated "in plain words" block of the READMEs share the problem,
method and result paragraphs, so wording and figures cannot drift apart. Every number comes from
the arguments (precomputed results); the texts hold none of their own, except the published
Syntetos-Boylan cut-offs. Light module: it also runs in stlite.
"""

from __future__ import annotations

from collections.abc import Mapping

from parts_planner.fmt import num, pct
from parts_planner.intermittency import ADI_CUT, CV2_CUT

PROBLEM = {
    "es": (
        "**El problema.** Un distribuidor o un taller maneja miles de repuestos que se venden "
        "pocas veces al año. Si guarda poco, el cliente espera y el vehículo o la máquina queda "
        "detenido; si guarda mucho, inmoviliza dinero en bodega. En los datos usados aquí "
        "({skus} repuestos de autos), en el {zero} de los meses una pieza no vendió ni una "
        "unidad."
    ),
    "en": (
        "**The problem.** A parts distributor or a workshop handles thousands of spare parts "
        "that sell a few times a year. Keep too few and the customer waits while the vehicle or "
        "machine stands still; keep too many and money sits on the shelf. In the data used here "
        "({skus} car parts), a part sold nothing at all in {zero} of the months."
    ),
}

TRADITIONAL = {
    "es": (
        "**El método tradicional** calcula un stock de seguridad suponiendo que las ventas "
        "mensuales siguen una campana (la distribución normal). Funciona con productos que se "
        "venden todos los meses, pero no con repuestos que pasan meses sin venderse y de pronto "
        "salen varios juntos: en unas piezas el stock queda corto y en otras sobra."
    ),
    "en": (
        "**The usual method** sets a safety stock assuming monthly sales follow a bell curve "
        "(the normal distribution). That works for products that sell every month, not for parts "
        "that sell nothing for months and then several at once: some parts end up short and "
        "others overstocked."
    ),
}

APPROACH = {
    "es": (
        "**Lo que hace PartsPlanner.** Para cada pieza simula muchos meses posibles a partir de "
        "su propia historia de ventas y del tiempo que tarda el proveedor en entregar, y elige "
        "la regla de pedido más barata que cumple la meta de servicio (por ejemplo, entregar al "
        "momento el {target} de lo que piden los clientes). El resultado es una regla concreta "
        "por pieza: cuándo pedir y hasta cuánto."
    ),
    "en": (
        "**What PartsPlanner does.** For each part it simulates many possible months from that "
        "part's own sales history and the supplier's delivery time, and picks the cheapest "
        "ordering rule that meets the service target (for example, serving {target} of what "
        "customers ask for straight from the shelf). The answer is a concrete rule per part: "
        "when to order and up to how much."
    ),
}


def problem(skus: int, zero_share: float, lang: str = "es") -> str:
    return PROBLEM[lang].format(skus=num(skus, lang), zero=pct(zero_share, lang))


def approach(target: float, lang: str = "es") -> str:
    return APPROACH[lang].format(target=pct(target, lang, decimals=0))


def real_test(o: Mapping, b: Mapping, period: Mapping, lang: str = "es") -> str:
    """The out-of-sample comparison in plain words.

    `o` and `b` hold fill, total_cost and inventory_value of the optimised and baseline
    strategies; `period` holds as_of, first and last.
    """
    cost = o["total_cost"] / b["total_cost"] - 1
    stock = o["inventory_value"] / b["inventory_value"] - 1
    served_o, served_b = round(o["fill"] * 100), round(b["fill"] * 100)
    if lang == "es":
        cheaper = f"un costo anual {pct(abs(cost), lang)} {'menor' if cost < 0 else 'mayor'}"
        trade = (
            f"A cambio, guarda más inventario ({pct(stock, lang, signed=True)} en valor): lo "
            "concentra donde quedarse sin la pieza sale más caro."
            if stock > 0
            else f"Además, guarda menos inventario ({pct(stock, lang, signed=True)} en valor)."
        )
        return (
            f"**Resultado con ventas reales.** Las reglas se fijaron con datos hasta "
            f"{period['as_of']} y se probaron con lo que de verdad se vendió de "
            f"{period['first']} a {period['last']}: de cada 100 unidades que pidieron los "
            f"clientes, PartsPlanner habría entregado {served_o} al momento y el método "
            f"tradicional {served_b}, con {cheaper} (mantener el stock más las ventas perdidas). "
            f"{trade} Las cantidades vendidas son reales; los costos son supuestos sintéticos."
        )
    cheaper = f"{pct(abs(cost), lang)} {'lower' if cost < 0 else 'higher'} annual cost"
    trade = (
        f"In exchange it holds more stock ({pct(stock, lang, signed=True)} in value), placed "
        "where running out costs the most."
        if stock > 0
        else f"It also holds less stock ({pct(stock, lang, signed=True)} in value)."
    )
    return (
        f"**Result on real sales.** The rules were set with data up to {period['as_of']} and "
        f"tested on what actually sold from {period['first']} to {period['last']}: out of "
        f"every 100 units customers asked for, PartsPlanner would have served {served_o} "
        f"straight away and the usual method {served_b}, at a {cheaper} (holding stock plus "
        f"lost sales). {trade} Quantities sold are real; costs are synthetic assumptions."
    )


# ---------------------------------------------------------------- app only (Spanish)

INTRO = (
    "Para cada repuesto responde **cuánto tener en bodega y cuándo volver a pedir**, al menor "
    "costo que cumple una meta de servicio. Está pensada para un planificador de repuestos o un "
    "gerente de postventa: no hace falta saber estadística para usarla."
)

HOW_TO = """**Cómo usarla, en 4 pasos** (unos 5 minutos):

1. **Datos.** Deja la muestra de Car Parts (ventas reales de repuestos de autos) o sube tu
   propio CSV de ventas mensuales.
2. **Clasificación.** Mira qué tipo de demanda tiene cada pieza. Si quieres, encierra un grupo
   de puntos con el mouse para trabajar solo con esas piezas.
3. **Pronóstico y política.** Elige una pieza y una meta de servicio: la app muestra cuánto
   stock tener, cuándo volver a pedir y cuánto cuesta frente al método tradicional.
4. **Descarga.** Baja una tabla con la regla de pedido de cada pieza.

Cada sección empieza con su conclusión en una frase, que cambia con los controles. Junto al
gráfico, **«Cómo leerlo»** lo resume en tres puntos y **«Más detalle»** lo explica completo.

**En todos los gráficos:** pasa el mouse sobre un punto, una barra o una línea para ver su valor
exacto; arrastra el mouse sobre el gráfico para acercar una zona (en la Clasificación, arrastrar
selecciona piezas) y haz doble clic para volver a la vista completa; haz clic en un nombre de la
leyenda para ocultarlo o mostrarlo (doble clic para dejar solo ese). La pestaña **«Tabla»**
junto a cada gráfico muestra las cifras."""

GLOSSARY = """- **Fill rate (nivel de servicio):** de cada 100 unidades que piden los clientes,
  cuántas se entregan al momento desde bodega.
- **Quiebre de stock o venta perdida:** el cliente pide la pieza y no hay.
- **Lead time:** días entre hacer un pedido al proveedor y recibirlo.
- **Política o regla de pedido:** cuándo pedir y cuánto. **(R, S):** revisar una vez al mes y
  pedir lo que falte para llegar a S. **(s, S):** cuando el stock (contando lo ya pedido) baja
  hasta s, pedir lo que falte para llegar a S.
- **Baseline normal:** el método tradicional, el punto de comparación.
- **Criticidad A, B, C:** qué tan grave es quedarse sin la pieza (A es lo más grave).
- **Costo total anual:** mantener el stock en bodega más el costo de las ventas perdidas."""

CLASSIFICATION = f"""**Qué muestra.** Cada punto es una pieza del catálogo, ubicada según dos
preguntas:

- **Eje horizontal (ADI): ¿cada cuánto se vende?** Meses promedio entre una venta y la
  siguiente. 1 = se vende todos los meses; 6 = una vez cada seis meses. Más a la derecha, más
  esporádica.
- **Eje vertical (CV²): ¿cuánto cambia la cantidad cuando se vende?** Abajo, casi siempre la
  misma cantidad; arriba, a veces 1 unidad y a veces muchas.

Las líneas punteadas (cortes de Syntetos y Boylan: ADI {num(ADI_CUT, decimals=2)} y CV²
{num(CV2_CUT, decimals=2)}) separan cuatro tipos de demanda:

| Zona del gráfico | Tipo | Qué significa |
|---|---|---|
| abajo a la izquierda | suave | casi todos los meses, en cantidades parecidas: la más fácil |
| arriba a la izquierda | errática | casi todos los meses, en cantidades muy distintas |
| abajo a la derecha | intermitente | meses sin ventas; cuando se vende, en cantidades parecidas |
| arriba a la derecha | irregular | meses sin ventas y cantidades muy distintas: la más difícil |

**Cómo leerlo.** Mientras más puntos queden a la derecha, más esporádico es el catálogo: justo
donde el método tradicional falla más. Los ejes usan escala logarítmica (cada marca multiplica
el valor) para que quepan piezas muy distintas.

**Cómo usarlo.** Pasa el mouse sobre un punto para ver la pieza. Para elegir un grupo,
arrastra el mouse sobre el gráfico y dibuja un lazo alrededor de los puntos (si prefieres una
caja, elige su ícono arriba a la derecha del gráfico): la frase bajo el título cuenta las
piezas elegidas, y el selector del Pronóstico y la Descarga se limitan a ellas. Para borrar la
selección, haz doble clic sobre el gráfico. Un clic en un tipo de la leyenda lo oculta."""

FORECAST = """**Qué muestra.** La historia de ventas de la pieza elegida y lo que se espera
para los 3 meses siguientes.

- **Barras grises:** unidades vendidas cada mes en los últimos 24 meses. Un mes sin barra es un
  mes sin ventas.
- **Línea con puntos:** el pronóstico, la cantidad promedio esperada por mes. En piezas
  esporádicas suele tener decimales (por ejemplo 2,1): no significa vender 2,1 unidades cada
  mes, sino el promedio entre meses con y sin ventas.
- **Bandas sombreadas:** el rango de lo que puede pasar. La más oscura (50 %) cubre la mitad de
  los escenarios; la más clara (95 %), casi todos. Más ancha, más incertidumbre.
- **Línea horizontal cobre:** el stock que recomienda la app para esta pieza, el nivel S hasta
  el que se pide o el punto de reorden s. Suele quedar por encima del pronóstico porque el stock
  debe cubrir lo que se venda mientras llega el pedido del proveedor y los meses de ventas
  grandes, no solo un mes promedio. Si la app recomienda no tener stock, no aparece.

**Cómo usarlo.** Elige la pieza en el selector (ordenadas de mayor a menor consumo anual; si
seleccionaste puntos en la Clasificación, solo aparecen esas). La meta de servicio que elijas en
la sección 4 mueve la línea cobre. Pasa el mouse sobre el gráfico para ver los valores exactos."""


def policy(targets: Mapping[str, float], lowest: float, highest: float) -> str:
    """Guide for the frontier chart and its controls."""
    a, b, c = (pct(targets[k], decimals=0) for k in "ABC")
    return f"""**Qué decide esta sección.** La regla de pedido de cada pieza. Compara dos
estrategias sobre las mismas piezas: **Optimizada** (la de PartsPlanner, en cobre) y
**Baseline normal** (el método tradicional, en gris).

**Qué muestra el gráfico.** Cada punto resume todo el catálogo para una meta de servicio
distinta (de {pct(lowest, decimals=0)} a {pct(highest, decimals=0)}).

- **Eje horizontal:** fill rate logrado, el porcentaje de las unidades pedidas que se entregó al
  momento.
- **Eje vertical:** costo anual total: mantener el stock más las ventas perdidas.
- **Rombos:** la meta que elegiste en el deslizador, sobre cada curva.

**Cómo leerlo.** Lo ideal está **abajo a la derecha**: más servicio por menos dinero. Si la
curva cobre queda más abajo o más a la derecha que la gris, PartsPlanner da más servicio por el
mismo costo, o el mismo servicio por menos. Si la curva gris se corta antes, el método
tradicional no llega a ese servicio aunque se le pida una meta más alta. Las tres cifras bajo el
gráfico son de la estrategia optimizada; la flecha las compara con el baseline (verde, mejor;
rojo, peor).

**Cómo usarlo.**

- **Fill rate objetivo:** mueve el deslizador para elegir la meta. «Por criticidad» pide {a} en
  las piezas A (críticas), {b} en las B y {c} en las C. Una meta más alta da mejor servicio y
  cuesta más.
- **Evaluar con:** *Simulación* muestra lo que predice el modelo (optimista, porque se evalúa con
  el mismo modelo que eligió las reglas). *Demanda real* es la prueba honesta: reglas fijadas con
  datos antiguos y aplicadas a lo que de verdad se vendió después. Usa esta para juzgar la
  ventaja."""


TRAJECTORY = """**Qué muestra.** Una simulación de 24 meses de la pieza elegida en el Pronóstico,
como una película: las dos reglas enfrentan exactamente la misma demanda.

- **Línea cobre:** unidades en bodega con la política optimizada. **Línea gris:** con el
  baseline normal.
- Cuando una línea **baja**, se vendieron unidades; cuando **sube de golpe**, llegó un pedido
  del proveedor.
- **Cruces (x) en cero:** clientes que pidieron la pieza cuando no había stock, es decir, ventas
  perdidas.

**Cómo leerlo.** Una buena regla casi nunca toca cero sin guardar stock de más. Compara cuántas
cruces tiene cada color y la frase bajo el título: unidades perdidas, stock promedio y número
de pedidos.

**Cómo usarlo.** El deslizador **«Simulación»** genera otra historia posible de ventas y plazos
de entrega: muévelo para comprobar que el resultado no depende de un caso afortunado. Para ver
otra pieza, cámbiala en el selector del Pronóstico; la meta se cambia en la sección 4."""

DOWNLOAD = (
    "**Para qué sirve.** Una fila por pieza con su regla de pedido, lista para llevarla a una "
    "planilla o al sistema de compras."
)

# Three bullets per section, shown next to its chart under «Cómo leerlo».
TIPS = {
    "data": [
        "Car Parts: ventas mensuales reales de repuestos de autos de baja rotación.",
        "Costo, criticidad, lead time y pedido mínimo son supuestos sintéticos.",
        "Puedes subir tu CSV: se procesa en memoria y nunca se guarda.",
    ],
    "classification": [
        "Cada punto es una pieza; más a la derecha, se vende más rara vez.",
        "Más arriba, más cambia la cantidad cuando se vende.",
        "Dibuja un lazo sobre los puntos para trabajar solo con esas piezas.",
    ],
    "forecast": [
        "Barras grises: ventas de cada mes; línea: pronóstico de los 3 siguientes.",
        "Bandas: lo que puede pasar; más ancha, más incertidumbre.",
        "Línea cobre: el stock que recomienda la app para esta pieza.",
    ],
    "policy": [
        "Cada punto resume todo el catálogo con una meta de servicio.",
        "Abajo a la derecha es mejor: más servicio por menos costo.",
        "«Demanda real» es la prueba honesta: úsala para juzgar la ventaja.",
    ],
    "trajectory": [
        "Cobre: stock con la regla optimizada; gris: con el método tradicional.",
        "Las dos reglas enfrentan exactamente la misma demanda.",
        "Cruces en cero: ventas perdidas por falta de stock.",
    ],
}
