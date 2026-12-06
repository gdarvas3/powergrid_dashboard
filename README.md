Snapshot of the dashboard's Parquet store (see `backend/pgd/store.py` on `main`).

The Pages workflow starts from this snapshot when its Actions cache is empty. It is not
updated on every run.

Sources: MAVIR (Hungarian load), ENTSO-E Transparency Platform and Energy-Charts (prices,
generation, flows, neighbour load), Open-Meteo (weather forecasts). `backtest/` holds the
walk-forward backtest output, `model_forecasts/` the forecasts issued live.
