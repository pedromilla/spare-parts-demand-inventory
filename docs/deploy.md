# Despliegue, figuras y GIF de la demo

Pasos manuales una vez que el repositorio está en GitHub. La app nunca entrena: lee `data/app/`
(unos 1,5 MB, escritos por `make evaluate`). La interfaz está en español.

## 1. Streamlit Community Cloud (app en vivo)

1. Entra a <https://share.streamlit.io> con la cuenta de GitHub dueña del repositorio.
2. **Create app** → **Deploy a public app from GitHub**:
   - Repository: `[GITHUB_USER]/spare-parts-demand-inventory`, branch `main`.
   - Main file path: `app/streamlit_app.py`.
   - App URL: un subdominio corto, por ejemplo `partsplanner`.
   - **Advanced settings** → Python **3.12**. No se necesitan secretos.
3. **Deploy.** La instalación usa `requirements.txt` (numpy, pandas, pyarrow, pandera, plotly,
   streamlit y el propio paquete con `-e .`); el tema sale de `.streamlit/config.toml`.
4. Revisa que se vean las cinco secciones y copia la URL de la app en `DEMO_URL_P03` del
   `profile.yaml` del espacio de trabajo (el Paso 7 reemplaza los placeholders).

Cada push a `main` vuelve a desplegar la app. Si pasa un tiempo sin visitas, la app se duerme y
despierta con la siguiente; la copia estática de abajo es el respaldo.

## 2. GitHub Pages (respaldo estático con stlite)

1. En el repositorio: **Settings** → **Pages** → **Build and deployment** → Source:
   **GitHub Actions**. Con `gh`:
   `gh api -X POST repos/[GITHUB_USER]/spare-parts-demand-inventory/pages -f build_type=workflow`.
2. **Actions** → **Pages (static stlite demo)** → **Run workflow**. También corre solo en cada push
   a `main` que toque la app, el paquete o `data/app/`.
3. Abre `https://[GITHUB_USER].github.io/spare-parts-demand-inventory/`. La primera carga descarga
   Python al navegador (Pyodide) y tarda unos segundos más que la app en vivo.

Para probar la copia en local: `make stlite`, luego `python -m http.server 8502 -d build/stlite`
y abre <http://localhost:8502>.

## 3. Figuras para el README y el portafolio

`make figures` exporta los cuatro gráficos de la app a `reports/figures/*.png` con el mismo
código de la app (`src/parts_planner/charts.py`). Necesita kaleido (incluido en `make setup`) y
Chrome o Chromium instalado. Para copiarlas también al sitio:

```bash
.venv/Scripts/python -m parts_planner.figures --copy-to ../portfolio-site/proyectos/img/partsplanner
```

## 4. GIF de la demo (`reports/figures/demo.gif`)

Graba unos 20 segundos de la app local (`make app`) en una ventana del navegador de 1280 x 720,
con un grabador de pantalla como ScreenToGif. Secuencia sugerida:

1. Arriba de la página: título y métricas de los datos (2 s).
2. **2. Clasificación de la demanda:** dibuja una caja sobre el cuadrante «irregular»; el resumen
   bajo el gráfico actualiza el número de piezas seleccionadas.
3. **3. Pronóstico:** elige otra pieza en el selector; cambian el fan chart y la línea del nivel
   de stock.
4. **4. Política de inventario:** mueve el deslizador de fill rate a 95 % y cambia a la vista de
   demanda real.
5. **Stock simulado:** mueve una vez el deslizador «Simulación».

Exporta a 10–12 cuadros por segundo y 960 px de ancho, bajo 5 MB, como
`reports/figures/demo.gif`. El README ya apunta a esa ruta con un texto alternativo descriptivo.
