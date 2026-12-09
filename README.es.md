# [PROJECT_NAME] — [LINEA_DE_VALOR]

[![CI](https://github.com/[GITHUB_USER]/spare-parts-demand-inventory/actions/workflows/ci.yml/badge.svg)](https://github.com/[GITHUB_USER]/spare-parts-demand-inventory/actions/workflows/ci.yml)
![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-0E5A5C)
![Licencia: MIT](https://img.shields.io/badge/licencia-MIT-A4521B)

*[English version](README.md)*

![[TEXTO_ALT_GIF]](reports/figures/demo.gif)

## Resumen

- **Dolor:** [DOLOR_DE_NEGOCIO_EN_COSTO]
- **Modelo:** [MODELO_VS_BASELINE] — [RESULTADO_CLAVE_P03]
- **Decisión:** [DECISION_RECOMENDADA]

## Demo en vivo

- **App (Streamlit Community Cloud):** [DEMO_URL_P03]
- **Respaldo estático (GitHub Pages):** https://[GITHUB_USER].github.io/spare-parts-demand-inventory/

La app lee artefactos precalculados de `data/app/` y nunca entrena. Puede tardar unos
segundos en despertar tras un período sin tráfico.

## Datos y licencia

| Conjunto | Fuente | Licencia |
|---|---|---|
| Car Parts Dataset (without Missing Values), v2: 2674 series mensuales, 1998-01 a 2002-03 | [Zenodo, DOI 10.5281/zenodo.4656021](https://doi.org/10.5281/zenodo.4656021) (Godahewa et al., 2020; del paquete R expsmooth, Hyndman 2015) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Maestro de SKU sintético y demanda sintética calibrada (generados, semilla 42) | [`src/parts_planner/synth.py`](src/parts_planner/synth.py); validación en [`reports/synthetic_validation.md`](reports/synthetic_validation.md) | CC BY 4.0 (calibrado con Car Parts; misma atribución) |

Los datos crudos no se guardan en git: `make data` los descarga y verifica su SHA256.
Detalle, checksums y diccionario: [`data/README.md`](data/README.md).

## Enfoque

```mermaid
flowchart LR
    A[Datos crudos<br/>checksum verificado] --> B[Contrato de datos<br/>pandera]
    B --> C[Features<br/>solo información pasada]
    C --> D[Modelo vs baseline<br/>validación sin fuga]
    D --> E[Decisión<br/>basada en costo]
    E --> F[App<br/>artefactos precalculados]
```

## Resultados contra el baseline

Todas las cifras salen de `make evaluate`; ninguna se escribe a mano.

| Método | [METRICA_1] | [METRICA_2] | [METRICA_3] |
|---|---|---|---|
| Baseline: [NOMBRE_BASELINE] | [VALOR] | [VALOR] | [VALOR] |
| [NOMBRE_MODELO] | [VALOR] | [VALOR] | [VALOR] |

## Cómo reproducir

```bash
make setup   # .venv + dependencias fijadas
make all     # data -> features -> train -> evaluate
make app     # ejecuta la app Streamlit en local
make lint test
```

Python 3.11 o 3.12. Las semillas están fijas en `src/parts_planner/config.py`.

## Limitaciones, sesgos y ética

- [LIMITACION_1]
- [SESGO_1]
- Model card: [`reports/model_card.md`](reports/model_card.md).

## Próximos pasos

- [PROXIMO_PASO_1]

---

Código bajo [licencia MIT](LICENSE) © [NOMBRE_APELLIDO]. Los datos conservan su licencia original.
