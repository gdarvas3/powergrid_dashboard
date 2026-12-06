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
static site and deploys it. The Parquet store is kept in the Actions cache between runs. If
the cache is empty, the run starts from the snapshot on the `data` branch and refetches
everything since three days before that snapshot.

One-time setup: in the repository settings set Pages → Source to "GitHub Actions". Adding
`ENTSOE_API_TOKEN` as a repository secret is optional; without it the workflow uses
Energy-Charts, which is faster but see the licence note below. To fill a longer gap, run the
workflow by hand with the `since` input.

The public site is a non-commercial coursework demo. Open-Meteo's free tier allows that;
MAVIR's reuse terms are unknown.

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
