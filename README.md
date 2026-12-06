# Hungary power grid dashboard

Generation mix, cross-border flows and day-ahead prices for Hungary and its seven
neighbours (AT, SK, UA, RO, RS, HR, SI), plus a day-ahead Hungarian load forecaster
scored against MAVIR's own forecast.

**Live: https://gdarvas3.github.io/powergrid_dashboard/** (refreshed hourly by GitHub Actions)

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

### Running it on this Mac

```sh
make install-service      # launchd login service on http://127.0.0.1:8000, restarted if it dies
make service-status
make uninstall-service
```

Logs go to `~/Library/Logs/pgd-dashboard.log`. While the Mac sleeps nothing refreshes;
the next refresh after waking fetches the last three days, so short gaps fill themselves.
After changing backend code, run `make install-service` again to restart it.

### GitHub Pages

Pages serves files only, so the public site runs without the backend. `make static` builds
the frontend with `VITE_STATIC_DATA=1` and `pgd export-static` writes every API response the
page can ask for (each endpoint, preset window and zone) to `frontend/dist-static/data/*.json`.
The custom date range is hidden in this build because only the preset windows exist as files.

`.github/workflows/pages.yml` runs on every push to `main` and once an hour: it fetches the
last three days, issues tomorrow's forecast once it is past 10:00 Budapest time, builds the
static site and force-pushes it as a single commit to the `gh-pages` branch, which Pages
serves. The Parquet store is kept in the Actions cache between runs. If the cache is empty,
the run starts from the snapshot on the `data` branch and refetches everything since three
days before that snapshot.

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

- **Plan mode.** Before writing code the agent asked three questions: is there an ENTSO-E
  token yet, which stack, and how wide the forecaster should be.
- **A design canvas.** It drew four dashboard layouts (control room, analyst grid, plain
  language, daily briefing) and I picked one.
- **Its data-visualisation skill**, for the colour palette and chart rules.
- **Headless Chrome.** The agent took screenshots of every view, in light and dark mode,
  and corrected what it saw.

The agent wrote the code, the tests, this README and the commit history. The commits are
split into logical steps and were made under my git identity at my request.

### Key prompts

The prompts were short. The detail came from the agent's questions and from what it found
in the data.

| Prompt | What it produced |
|---|---|
| The assignment text, unchanged: "European power grid dashboard with forecasting. Show the generation mix, cross-border flows and day-ahead prices for Hungary and its neighbours. Train a 24-hour load forecaster and compare it with the TSO's own forecast." | A plan, then the store, the source clients, the forecaster, the backtest and a first frontend. My answers to its questions: no token yet, FastAPI + React, a Hungary-only gradient-boosting model. |
| "tervezzük meg a frontendet" (let's design the frontend), then "generálj 4 féle egyedi dizájnt" (generate 4 distinct designs) | Four mock-ups. I answered "B" (analyst grid) and that one was implemented. |
| "ezt most hol hostoljuk?" (where do we host this now?) | Hosting options. I chose to run it locally first, which became the launchd service. |
| "csinálj egy térképet az energia áramlásáról a határon keresztül a különböző irányokba" (make a map of the energy flowing across the border in each direction) | The flow map in the Flows view. Label placement took three rounds. |
| "ez kész van? van még bármi hátra?" (is this done? is anything left?), with the hand-in requirements pasted in | A gap list: no repository, no deployment, no section like this one. It also found that moving the project folder had broken the local service. |
| "deploy github pagesre" (deploy to GitHub Pages) | The static export, the GitHub Actions workflow and the live site. |

### What went wrong

None of these showed up by reading the code. Each was found by running it and looking at
the output.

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

Deployment:

- **It passed on the Mac and failed on Linux.** entsoe-py uses the zone name `Europe/Kiev`,
  which Ubuntu's time-zone database no longer ships. GitHub's job logs need a login, so the
  agent pushed a temporary branch that printed the pytest output as an annotation.
- **Pages refused the deployment.** Pushing a `gh-pages` branch switched Pages on with that
  branch as the only allowed source, so the deploy action on `main` was rejected. The
  workflow pushes to `gh-pages` instead.
- **A token that could have leaked.** ENTSO-E request URLs carry the token and connection
  errors quote the URL. Error text went into the status file, which the static site
  publishes. The token is now redacted and the published status keeps only the error type.
- **Moving the project folder** broke the virtual environment and the local service, both
  of which had the old path written into them.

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
