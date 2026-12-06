"""Command line: pgd ingest | status | backtest | forecast | serve | export-static | check-entsoe"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import typer

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


@app.command()
def ingest(
    backfill: bool = typer.Option(False, help="Full history instead of the last few days"),
    since: str = typer.Option(None, help="Backfill start date (YYYY-MM-DD), applies to all datasets"),
    dataset: list[str] = typer.Option(None, help="Only these datasets: load, weather, prices, generation, flows"),
) -> None:
    """Fetch data into ./data."""
    from . import ingest as ing

    ds = set(dataset) if dataset else None
    res = ing.backfill(since, ds) if (backfill or since) else ing.run(datasets=ds)
    failed = [k for k, v in ing.read_status().items() if v.get("error") and k in res]
    typer.echo(f"{sum(res.values())} rows written; {len(failed)} job(s) failed{': ' + ', '.join(failed) if failed else ''}")


@app.command()
def status() -> None:
    """Row counts and freshness per dataset and zone."""
    from . import ingest as ing
    from . import store

    for r in store.summary():
        typer.echo(f"{r['dataset']:<16} {r['zone']:<3} {r['rows']:>9} rows {r['series']:>3} series  {r['first_ts'][:16]} -> {r['last_ts'][:16]}")
    errors = {k: v["error"] for k, v in ing.read_status().items() if v.get("error")}
    if errors:
        typer.echo("\nFailing jobs:")
        for k, v in errors.items():
            typer.echo(f"  {k}: {v}")


@app.command()
def backtest(
    start: str = typer.Option("2025-12-01", help="First test month"),
    end: str = typer.Option("2026-12-01", help="End of test period (exclusive)"),
) -> None:
    """Walk-forward backtest of the load model against MAVIR and naive baselines."""
    from . import backtest as bt

    res = bt.run(start, end)
    typer.echo(json.dumps(res["overall"], indent=2))


@app.command()
def forecast(
    if_due: bool = typer.Option(False, "--if-due", help="Only after 10:00 Budapest time, and only if tomorrow has no forecast yet"),
) -> None:
    """Forecast tomorrow's Hungarian load and store it."""
    from . import model

    if if_due:
        typer.echo("Forecast issued" if model.forecast_if_due() else "No forecast due")
        return
    fc = model.forecast_tomorrow()
    typer.echo(f"Stored {len(fc)} quarter-hours for {fc.index[0]:%Y-%m-%d} (local); peak {fc.max():.0f} MW, min {fc.min():.0f} MW")


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000, reload: bool = False) -> None:
    """Run the API (and the built frontend, if present)."""
    import uvicorn

    uvicorn.run("pgd.api.main:app", host=host, port=port, reload=reload)


@app.command("export-static")
def export_static(
    out: Path = typer.Argument(None, help="Output directory (default: frontend/dist-static/data)"),
) -> None:
    """Write the API responses the frontend needs as JSON files, for hosting without a backend."""
    from . import config, static_export

    out = out or config.STATIC_DIST / "data"
    n, size = static_export.run(out)
    typer.echo(f"{n} files, {size / 1e6:.1f} MB in {out}")


@app.command("check-entsoe")
def check_entsoe() -> None:
    """Smoke test the ENTSO-E token: fetch yesterday's HU prices, load and one border flow."""
    import pandas as pd

    from .sources import entsoe

    end = pd.Timestamp.now(tz="Europe/Budapest").normalize()
    start = end - pd.Timedelta(days=1)
    for label, fn in [
        ("prices", lambda: entsoe.fetch_prices("HU", start, end)),
        ("load forecast", lambda: entsoe.fetch_load_forecast("HU", start, end)),
        ("generation+load", lambda: entsoe.fetch_public_power("HU", start, end)["generation"]),
    ]:
        df = fn()
        typer.echo(f"{label:<16} {len(df):>5} rows")
