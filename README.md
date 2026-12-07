# Hungary power grid dashboard

Generation mix, cross-border flows and day-ahead prices for Hungary and its seven
neighbours (AT, SK, UA, RO, RS, HR, SI), plus a day-ahead Hungarian load forecaster
scored against MAVIR's own forecast.

**Live: https://gdarvas3.github.io/powergrid_dashboard/** (a static snapshot, rebuilt by a scheduled GitHub Actions job)

- Backend: Python 3.12, FastAPI, Parquet + DuckDB, LightGBM (`backend/pgd`)
- Frontend: React + TypeScript + ECharts, built with Vite (`frontend/`)

## Quick start

```sh
make install                 # uv sync + npm install
cp .env.example .env         # optional: add ENTSOE_API_TOKEN
make backfill                # load + weather since 2024, market data for 90 days (~10 min)
make backtest                # 12-month walk-forward backtest (~2 min)
make serve                   # builds the frontend, serves everything on http://127.0.0.1:8000
```

For frontend work, `make dev` runs the API on :8000 and Vite on :5173 (proxying `/api`).

The server refreshes data every hour and issues tomorrow's forecast once it is past
10:00 Budapest time. Set `PGD_AUTO_REFRESH=0` to switch that off.

### GitHub Pages

Pages serves files only, so the public site runs without the backend. `make static` builds
the frontend with `VITE_STATIC_DATA=1` and `pgd export-static` writes every API response the
page can ask for (each endpoint, preset window and zone) to `frontend/dist-static/data/*.json`.
The custom date range is hidden in this build because only the preset windows exist as files.

`.github/workflows/pages.yml` runs on every push to `main` and on a schedule: it fetches the
last three days, issues tomorrow's forecast once it is past 10:00 Budapest time, builds the
static site and force-pushes it as a single commit to the `gh-pages` branch, which Pages
serves. The Parquet store is kept in the Actions cache between runs. If the cache is empty,
the run starts from the snapshot on the `data` branch and refetches everything since three
days before that snapshot.

The public site is therefore a snapshot, as old as the last run. GitHub starts scheduled
runs on a best-effort basis: with one slot an hour, only two runs started in the first 25
hours. The schedule now asks three times an hour (minutes 7, 27 and 47), which makes a
refresh more likely but does not guarantee one. The "Run workflow" button on the Actions
tab refreshes the site on demand.

Adding `ENTSOE_API_TOKEN` as a repository secret is optional; without it the workflow uses
Energy-Charts, which is faster but see the licence note below. To fill a longer gap, run the
workflow by hand with the `since` input.

The public site is a non-commercial coursework demo, which is what Open-Meteo's free tier
is for. MAVIR's reuse terms are unknown.

## Data sources

| Data | Source | Notes |
|---|---|---|
| Hungarian load, MAVIR forecast | MAVIR chart 7678 xlsx export, keyless | ~60 exports/hour/IP |
| Prices, generation, flows, neighbour load | ENTSO-E Transparency Platform if `ENTSOE_API_TOKEN` is set, else Energy-Charts | Energy-Charts republishes ENTSO-E data |
| Weather for the forecaster | Open-Meteo Previous Runs API | forecasts issued ~2 days before each hour |

Things to know:

- **MAVIR columns.** `actual` is "Nettó rendszerterhelés tény - üzemirányítási" and
  `tso_forecast` is "Nettó rendszerterhelés becslés". Both match ENTSO-E's actual total load
  and day-ahead load forecast for Hungary within ~8 MW (checked 2026-12-01; a test guards it).
  Timestamps mark the start of the quarter-hour.
- **Ukraine's day-ahead price** comes in UAH/MWh from Energy-Charts; it is stored with its
  unit and kept out of EUR charts.
- **Energy-Charts' newest quarter-hour** of cross-border flows often reports 0 for borders
  not yet published; such quarter-hours are stored as missing until the data arrives.
- **Day-ahead prices** are 15-minute since 1 Oct 2025 and hourly before.
- **ENTSO-E is slow** (10–30 s per query; an hourly refresh is ~38 queries, ~10 min) and can
  stall a connection, so the client always runs with a 90 s timeout. It has no Ukrainian
  generation or load; Ukraine's price is published under UA_IPS in UAH. Serbian data and
  the UA/RS borders are hourly.
- **Licences.** Energy-Charts data is CC BY 4.0, except day-ahead prices outside HU/AT/SI,
  which are for private and internal use only: with no ENTSO-E token the public site would
  show those prices from Energy-Charts. Open-Meteo's free tier is non-commercial. MAVIR's
  reuse terms were not found.

## The forecaster

At 10:00 Budapest time on day D-1 it forecasts every quarter-hour of day D. Features use
only data available an hour before that: load two and seven days earlier, the last 24 hours
of load, Hungarian holidays, bridge days and working Saturdays, and forecast temperature,
solar radiation and cloud cover for six population-weighted cities.
`tests/test_features.py` checks that changing any load after the cutoff leaves the
features unchanged.

Backtest, 1 Dec 2025 – 30 Nov 2026, refitted monthly on an expanding window from Jan 2024:

| Method | MAPE | MAE (MW) | Bias (MW) |
|---|---|---|---|
| MAVIR, bias-corrected (trailing 30-day error removed) | 3.05% | 143 | +1 |
| LightGBM (ours) | 3.54% | 172 | −10 |
| MAVIR, as published | 4.39% | 217 | −172 |
| Same time last week | 8.81% | 427 | −6 |
| Same time two days ago | 10.56% | 508 | −3 |

Our model beats MAVIR's published forecast, but mainly because that forecast sits about
170 MW below the actual series. A MAVIR forecast shifted by its own recent error is better
than ours.

## Commands

```
pgd ingest [--backfill] [--since YYYY-MM-DD] [--dataset load|weather|prices|generation|flows]
pgd status            # rows and freshness per dataset and zone, failing sources
pgd backtest          # writes data/backtest/{predictions.parquet,metrics.json}
pgd forecast          # forecasts tomorrow, stores it (the first forecast issued for a day is kept);
                      # --if-due: only after 10:00 Budapest time and only if none is stored yet
pgd serve             # API + built frontend
pgd export-static     # API responses as JSON files for the backend-free build
pgd check-entsoe      # smoke test for the ENTSO-E token
```

## Layout

```
backend/pgd/
  sources/            mavir, energy_charts, entsoe, open_meteo, http (throttling, retries)
  store.py            Parquet per dataset/zone/year; atomic upserts; DuckDB reads
  ingest.py           backfill + refresh, source priority, per-job status
  features.py  model.py  backtest.py
  api/main.py         JSON endpoints + static frontend
  static_export.py    the same responses as files, for GitHub Pages
frontend/src/         views/, components/, charts.ts, theme.ts (validated colour palette)
tests/                parsers on saved fixtures, DST days, leakage, store, metrics
```

## Experience and lessons learned

### Tools

The whole project was built with one coding agent, **Claude Code** (Anthropic's CLI):
Claude Opus 5.5 for the application, Claude Fable 5.2 for the repository, CI and deployment.
No other copilot was used. The parts of it that mattered:

- **Plan mode.** Before writing code the agent asked several questions regarding the project.
- **/design** With the /design skill I asked the agent to design four dashboard layouts (control room, analyst grid, plain language, daily briefing) and I picked one.
- **Data-visualisation skill**, for the colour palette and chart rules.
- **Headless Chrome.** The agent took screenshots of every view, in light and dark mode,
  and corrected what it saw.

### Key prompts

The prompts were short. The detail came from the agent's questions and from what it found
in the data.

| Prompt | What it produced |
|---|---|
| The original assignment specification, verbatim: *"European power grid dashboard with forecasting. Show the generation mix, cross-border flows and day-ahead prices for Hungary and its neighbours. Train a 24-hour load forecaster and compare it with the TSO's own forecast."* | A system architecture plan, followed by the data storage layer, ENTSO-E API clients, load forecasting pipeline, backtesting module, and an initial frontend. I answered its clarifying questions by specifying: no API token yet, a FastAPI + React tech stack, and a Hungary-only gradient-boosting model. |
| *"Let's architect the frontend UI/UX. Generate four distinct layout and visual design concepts for the dashboard."* | Four interactive UI mock-ups. I selected option **B** (the data-dense analyst grid), which was then implemented. |
| *"What are the viable deployment and hosting options for this full-stack application?"* | A comparison of local and cloud hosting strategies. I opted for local deployment first, configured as a persistent macOS `launchd` background service. |
| *"Implement an interactive directional flow map visualizing cross-border electricity imports and exports between Hungary and its neighboring grids."* | The directional flow map integrated into the Flows view. Fine-tuning the dynamic label placement required three iterations. |
| *"Audit the project against these submission requirements—what deliverables or configurations are still missing?"* (with the grading rubric pasted in). | A comprehensive gap analysis identifying missing items: Git repository initialization, live deployment, and a prompt-engineering log like this section. The audit also detected that relocating the project directory had broken the `launchd` service path. |
| *"Configure a static build export and automate deployment to GitHub Pages."* | The static frontend bundle, a CI/CD GitHub Actions deployment workflow, and the live production URL. |

### What went wrong

The following problems found by running it and looking at the output.

Data:

- **Units and names.** Ukraine's price arrives in UAH and was first stored as EUR.
  entsoe-py returns two spellings of run-of-river hydro, which counted it twice, and empty
  consumption columns for Austria; about 15,000 rows were removed and fetched again.
- **Zeros that mean "not published yet".** Energy-Charts reports 0 for borders it has no
  value for in the newest quarter-hour. Those quarter-hours are now stored as missing.
- **Timestamps.** pandas 3 can hold timestamps in microseconds where the code expected
  another unit, so the API sent wrong epoch values. A test guards it now.
- **A hung refresh.** One stalled ENTSO-E connection held the ingest lock for over 30
  minutes. The client now has a 90-second timeout.
- **Invented numbers in the mock-ups.** The first design boards showed figures that did not
  come from the data. They were corrected on the canvas.

Model:

- **"We beat MAVIR" was misleading.** The model's MAPE is lower than that of MAVIR's
  published forecast, but that forecast sits about 170 MW below the actual series. Once the
  trailing error is removed, MAVIR is better (3.05% against 3.54%). That benchmark was added
  for this reason.
- **Midday.** Between 08:00 and 15:00 the model is worse even than MAVIR's unadjusted
  forecast, with a mean absolute error near 300 MW at noon. Rooftop solar is the suspected
  cause; this was not investigated further.
- **Slow backtest.** LightGBM with default threading spent over 20 minutes of system time
  in the backtest. Capping it at four threads brought the run down to about two minutes.

### What I did by hand

- Registered for the ENTSO-E token and handed it to the agent. It lives in the gitignored
  `.env`.
- Made the decisions: scope of the model, design direction, where to host, which repository.
- Created the GitHub repository and reinstalled the local service after moving the folder.

I did not edit the code by hand. Corrections went through the agent, either from my
prompts or from its own checks.

### Lessons

- **Short prompts work when the agent asks first and checks afterwards.** Where it did not
  check against the data, in the design mock-ups, wrong numbers got in.
- **Most defects were in the data, not in the code:** units, naming, zeros standing for
  missing values, time zones. Comparing two sources for the same quantity (MAVIR against
  ENTSO-E, ENTSO-E against Energy-Charts) found most of them.
- **A benchmark needs the same scrutiny as the model.** Without the bias-corrected MAVIR row
  the result table would claim a win that is not there.
- **The leakage test is what makes the backtest defensible.** It changes every load value
  after the cutoff and checks that the features stay the same.
- **Test where it will run.** A green test suite on macOS said nothing about Linux.
- **Publishing changes the requirements.** Error messages, licences and a personal token
  did not matter on localhost and all three did once the site was public.
