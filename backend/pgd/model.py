"""LightGBM day-ahead load model: fit, and issue tomorrow's forecast."""

from __future__ import annotations

import datetime as dt
import logging

import lightgbm as lgb
import pandas as pd

from . import config, features, store

log = logging.getLogger(__name__)
MODEL_PATH = config.DATA_DIR / "models" / "lgbm.txt"

PARAMS = dict(
    objective="l1",
    learning_rate=0.03,
    n_estimators=1500,
    num_leaves=63,
    min_child_samples=40,
    subsample=0.8,
    subsample_freq=1,
    colsample_bytree=0.8,
    reg_lambda=1.0,
    n_jobs=4,  # more threads mostly adds OpenMP contention on ~70k rows
    verbose=-1,
)


def fit(X: pd.DataFrame, y: pd.Series) -> lgb.LGBMRegressor:
    m = lgb.LGBMRegressor(**PARAMS)
    m.fit(X[features.FEATURES], y)
    return m


def predict(m: lgb.LGBMRegressor, X: pd.DataFrame) -> pd.Series:
    return pd.Series(m.predict(X[features.FEATURES]), index=X.index, name="model")


def complete_days(load: pd.Series) -> list[dt.date]:
    """Local dates whose every quarter-hour has an actual value."""
    if load.empty:
        return []
    local = load.dropna().tz_convert(config.LOCAL_TZ)
    counts = local.groupby(local.index.date).size()
    return [d for d, n in counts.items() if n == len(features.target_index(d))]


def training_set(load: pd.Series, weather: pd.DataFrame, days: list[dt.date]):
    X = features.build(days, load, weather)
    y = load.reindex(X.index)
    ok = y.notna() & X["lag7"].notna()
    return X[ok], y[ok]


def forecast_tomorrow(now: pd.Timestamp | None = None, store_result: bool = True) -> pd.Series:
    """Fit on every complete day, forecast the next local day, store it (first issue wins)."""
    now = (now or pd.Timestamp.now(tz="UTC")).tz_convert("UTC")
    load, weather = features.load_history(), features.weather_history()
    target = (now.tz_convert(config.LOCAL_TZ) + pd.Timedelta(days=1)).date()
    first_day = min(complete_days(load)) + dt.timedelta(days=8)
    train_days = [d for d in complete_days(load) if first_day <= d < target - dt.timedelta(days=1)]
    X, y = training_set(load, weather, train_days)
    m = fit(X, y)
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    m.booster_.save_model(str(MODEL_PATH))

    issue = min(now, features.issue_time(target))
    Xf = features.build([target], load[load.index < now], weather, issue_override=issue)
    if Xf.empty:
        raise RuntimeError(f"cannot build features for {target}: not enough recent load data")
    fc = predict(m, Xf)
    if store_result:
        store.upsert(
            "model_forecasts",
            pd.DataFrame(
                {"ts_utc": fc.index, "zone": "HU", "series": "lgbm", "value": fc.values, "unit": "MW", "source": "pgd", "fetched_at": now}
            ),
            keep="first",
        )
    log.info("forecast for %s issued %s on %d training rows", target, issue, len(X))
    fc.index = fc.index.tz_convert(config.LOCAL_TZ)
    return fc


def forecast_if_due() -> bool:
    """Issue tomorrow's forecast once it is past 10:00 local time and none is stored yet."""
    now_local = pd.Timestamp.now(tz=config.LOCAL_TZ)
    if now_local.hour < 10:
        return False
    tomorrow = (now_local + pd.Timedelta(days=1)).normalize()
    have = store.read("model_forecasts", zones=["HU"], start=tomorrow.tz_convert("UTC"), end=(tomorrow + pd.Timedelta(days=1)).tz_convert("UTC"))
    if not have.empty:
        return False
    forecast_tomorrow()
    return True
