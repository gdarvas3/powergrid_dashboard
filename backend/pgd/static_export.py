"""Pre-rendered API responses for hosting the dashboard without a backend (GitHub Pages).

Every request the frontend can make in a static build is written as one JSON file. The file
names are built the same way by `staticPath()` in frontend/src/api.ts:
`<endpoint>[.<days back>d][.<zone>][.<res>].json`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from . import backtest, config
from .api import main as api

# Days back from today; the same windows as WINDOWS in frontend/src/App.tsx.
WINDOWS = [0, 7, 30, 90, 365]


def _public_status() -> dict:
    """Status without error text: the page only shows which jobs fail, and messages can quote request URLs."""
    status = api.status()
    for job in status["jobs"].values():
        if job.get("error"):
            job["error"] = job["error"].split(":", 1)[0]
    return status


def responses() -> dict[str, object]:
    today = pd.Timestamp.now(tz=config.LOCAL_TZ).normalize()
    all_zones = ",".join(config.ZONES)
    out: dict[str, object] = {"overview": api.overview(), "status": _public_status()}
    metrics = backtest.OUT_DIR / "metrics.json"
    if metrics.exists():
        out["forecast-metrics"] = json.loads(metrics.read_text())
    for back in WINDOWS:
        rng = {
            "start": (today - pd.Timedelta(days=back)).date().isoformat(),
            "end": (today + pd.Timedelta(days=1)).date().isoformat(),
        }
        w = f"{back}d"
        out[f"load.{w}"] = api.load(**rng)
        out[f"flows.{w}"] = api.flows(**rng)
        out[f"flows.{w}.h"] = api.flows(**rng, res="h")
        out[f"prices.{w}"] = api.prices(zones=all_zones, **rng)
        out[f"prices.{w}.h"] = api.prices(zones=all_zones, **rng, res="h")
        out[f"generation.{w}.HU.h"] = api.generation(zone="HU", **rng, res="h")
        for z in config.ZONES:
            out[f"prices.{w}.{z}.h"] = api.prices(zones=z, **rng, res="h")
            out[f"generation.{w}.{z}"] = api.generation(zone=z, **rng)
    return out


def run(out_dir: Path) -> tuple[int, int]:
    """Write the files; returns (file count, total bytes)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    size = 0
    files = responses()
    for name, body in files.items():
        text = json.dumps(body, separators=(",", ":"), allow_nan=False)
        (out_dir / f"{name}.json").write_text(text)
        size += len(text)
    return len(files), size
