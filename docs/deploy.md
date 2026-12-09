# Deploy and demo GIF

Manual steps after the repository is on GitHub. The app never trains: it reads `data/app/`
(about 1.5 MB, written by `make evaluate`).

## 1. Streamlit Community Cloud (live app)

1. Sign in at <https://share.streamlit.io> with the GitHub account that owns the repository.
2. **Create app** → **Deploy a public app from GitHub**:
   - Repository: `[GITHUB_USER]/spare-parts-demand-inventory`, branch `main`.
   - Main file path: `app/streamlit_app.py`.
   - App URL: a short subdomain, for example `partsplanner`.
   - **Advanced settings** → Python version **3.12**. No secrets are needed.
3. **Deploy.** The build installs `requirements.txt` (numpy, pandas, pyarrow, pandera, plotly,
   streamlit and the package itself through `-e .`); the theme comes from
   `.streamlit/config.toml`.
4. Check that the five sections render, then copy the app URL into `DEMO_URL_P03` in the
   workspace's `profile.yaml` (Step 7 replaces the placeholders).

The app sleeps after a period without traffic and wakes on the next visit; the static copy
below is the backup.

## 2. GitHub Pages (static backup with stlite)

1. Repository **Settings** → **Pages** → **Build and deployment** → Source: **GitHub Actions**.
2. **Actions** → **Pages (static stlite demo)** → **Run workflow** (it also runs on every push to
   `main` that touches the app, the package or `data/app/`).
3. Open `https://[GITHUB_USER].github.io/spare-parts-demand-inventory/`. The first load
   downloads Python into the browser (Pyodide) and takes a few seconds more than the live app.

To check the build locally: `make stlite`, then `python -m http.server 8502 -d build/stlite` and
open <http://localhost:8502>.

## 3. Demo GIF (`reports/figures/demo.gif`)

Record about 20 seconds of the local app (`make app`) in a browser window of 1280 x 720, with
a screen recorder such as ScreenToGif. Suggested sequence:

1. Top of the page: title and the data metrics (2 s).
2. **2. Demand classification:** draw a box over the lumpy quadrant; the summary below the
   chart updates the number of selected parts.
3. **3. Forecast:** choose another part in the selector; the fan chart and the reorder line
   change.
4. **4. Inventory policy:** move the fill-rate slider to 95 %, then switch to the real-demand
   view.
5. **Simulated stock:** move the simulation draw slider once.

Export at 10–12 frames per second and 960 px wide, under 5 MB, as `reports/figures/demo.gif`.
The README already points to that path with descriptive alt text.
