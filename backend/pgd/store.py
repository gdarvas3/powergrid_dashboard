"""Parquet storage with one file per dataset/zone/year, queried through DuckDB.

Every dataset uses the same long format (see COLUMNS). Writes are upserts on
(ts_utc, zone, series) and are atomic (write to a temp file, then rename), so
the API can read while ingest runs.
"""

from __future__ import annotations

import fcntl
import os
from contextlib import contextmanager
from pathlib import Path

import duckdb
import pandas as pd

from . import config

COLUMNS = ["ts_utc", "zone", "series", "value", "unit", "source", "fetched_at"]
KEY = ["ts_utc", "zone", "series"]

DATASETS = {
    "load",  # zone load: actual, tso_forecast (HU from MAVIR, others from energy-charts)
    "generation",  # generation per production type, MW
    "flows",  # physical flows; zone=HU, series=neighbour code, MW, positive = import into HU
    "prices",  # day-ahead prices, EUR/MWh
    "weather",  # forecast weather for HU points (2-day-old run), hourly
    "tso_snapshots",  # first-seen TSO forecast values (keep first, never overwritten)
    "model_forecasts",  # live model forecasts (keep first issued)
}


def empty() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts_utc": pd.Series(dtype="datetime64[us, UTC]"),
            "zone": pd.Series(dtype="string"),
            "series": pd.Series(dtype="string"),
            "value": pd.Series(dtype="float64"),
            "unit": pd.Series(dtype="string"),
            "source": pd.Series(dtype="string"),
            "fetched_at": pd.Series(dtype="datetime64[us, UTC]"),
        }
    )


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    """Coerce a source frame to the canonical schema and dtypes."""
    if df.empty:
        return empty()
    out = df[COLUMNS].copy()
    out["ts_utc"] = pd.to_datetime(out["ts_utc"], utc=True).astype("datetime64[us, UTC]")
    out["fetched_at"] = pd.to_datetime(out["fetched_at"], utc=True).astype("datetime64[us, UTC]")
    for c in ("zone", "series", "unit", "source"):
        out[c] = out[c].astype("string")
    out["value"] = pd.to_numeric(out["value"], errors="coerce").astype("float64")
    return out


def _path(dataset: str, zone: str, year: int) -> Path:
    return config.DATA_DIR / dataset / zone / f"{year}.parquet"


def upsert(dataset: str, df: pd.DataFrame, keep: str = "last", drop_null: bool = True) -> int:
    """Merge rows into the store. keep='first' never overwrites existing values."""
    assert dataset in DATASETS, dataset
    df = normalise(df)
    if drop_null:
        df = df.dropna(subset=["value"])
    if df.empty:
        return 0
    written = 0
    for (zone, year), part in df.groupby([df["zone"], df["ts_utc"].dt.year], sort=False):
        path = _path(dataset, str(zone), int(year))
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            existing = pd.read_parquet(path)
            merged = pd.concat([existing, part], ignore_index=True)
        else:
            merged = part
        merged = merged.drop_duplicates(KEY, keep=keep).sort_values(KEY, ignore_index=True)
        tmp = path.with_suffix(".parquet.tmp")
        merged.to_parquet(tmp, index=False)
        os.replace(tmp, path)
        written += len(part)
    return written


def drop_rows(dataset: str, mask_fn) -> int:
    """Remove rows where mask_fn(frame) is True, file by file (atomic). Returns rows removed."""
    removed = 0
    for f in _files(dataset):
        df = pd.read_parquet(f)
        mask = mask_fn(df)
        if mask.any():
            removed += int(mask.sum())
            tmp = Path(f).with_suffix(".parquet.tmp")
            df[~mask].to_parquet(tmp, index=False)
            os.replace(tmp, f)
    return removed


def _files(dataset: str, zones: list[str] | None = None) -> list[str]:
    base = config.DATA_DIR / dataset
    if not base.exists():
        return []
    dirs = [base / z for z in zones] if zones else [d for d in base.iterdir() if d.is_dir()]
    return sorted(str(f) for d in dirs if d.exists() for f in d.glob("*.parquet"))


def read(
    dataset: str,
    zones: list[str] | None = None,
    series: list[str] | None = None,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Read rows with ts_utc in [start, end)."""
    files = _files(dataset, zones)
    if not files:
        return empty()
    where, params = [], []
    if series:
        where.append(f"series IN ({','.join('?' * len(series))})")
        params += series
    if start is not None:
        where.append("ts_utc >= ?")
        params.append(pd.Timestamp(start).to_pydatetime())
    if end is not None:
        where.append("ts_utc < ?")
        params.append(pd.Timestamp(end).to_pydatetime())
    sql = "SELECT * FROM read_parquet(?, union_by_name=true)"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY ts_utc, zone, series"
    with duckdb.connect() as con:
        con.execute("SET TimeZone='UTC'")
        df = con.execute(sql, [files, *params]).df()
    if df.empty:
        return empty()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], utc=True)
    df["fetched_at"] = pd.to_datetime(df["fetched_at"], utc=True)
    return df


def wide(df: pd.DataFrame, column: str = "series") -> pd.DataFrame:
    """Pivot long rows to ts_utc x column."""
    if df.empty:
        return pd.DataFrame(index=pd.DatetimeIndex([], tz="UTC", name="ts_utc"))
    return df.pivot_table(index="ts_utc", columns=column, values="value", aggfunc="last").sort_index()


def summary() -> list[dict]:
    """Per dataset/zone: row count, first/last timestamp, last fetch."""
    rows = []
    for dataset in sorted(DATASETS):
        files = _files(dataset)
        if not files:
            continue
        with duckdb.connect() as con:
            con.execute("SET TimeZone='UTC'")
            df = con.execute(
                """SELECT zone, count(*) AS rows, count(DISTINCT series) AS series,
                          min(ts_utc) AS first_ts, max(ts_utc) AS last_ts, max(fetched_at) AS last_fetch
                   FROM read_parquet(?, union_by_name=true) GROUP BY zone ORDER BY zone""",
                [files],
            ).df()
        for r in df.to_dict("records"):
            rows.append({"dataset": dataset, **{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()}})
    return rows


@contextmanager
def ingest_lock():
    """Process-wide exclusive lock so CLI ingest and the server's refresh never overlap."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.DATA_DIR / ".ingest.lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
