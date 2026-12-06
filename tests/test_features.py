import datetime as dt

import numpy as np
import pandas as pd
import pytest

from pgd import features


@pytest.mark.parametrize(
    "day,n",
    [(dt.date(2026, 3, 29), 92), (dt.date(2026, 10, 25), 100), (dt.date(2026, 6, 1), 96)],
)
def test_target_index_handles_clock_changes(day, n):
    idx = features.target_index(day)
    assert len(idx) == n
    local = idx.tz_convert("Europe/Budapest")
    assert (local.date == day).all()


def test_issue_time_is_10_local_day_before():
    assert features.issue_time(dt.date(2026, 7, 2)) == pd.Timestamp("2026-07-01T08:00Z")  # CEST
    assert features.issue_time(dt.date(2026, 12, 2)) == pd.Timestamp("2026-12-01T09:00Z")  # CET


def test_day_types():
    assert features.day_type(dt.date(2024, 8, 3)) == 0  # working Saturday
    assert features.day_type(dt.date(2024, 8, 19)) == 2  # bridge day off
    assert features.is_bridge(dt.date(2024, 8, 19)) == 1
    assert features.day_type(dt.date(2026, 3, 15)) == 2  # national holiday (Sunday anyway)
    assert features.day_type(dt.date(2026, 4, 3)) == 2  # Good Friday
    assert features.day_type(dt.date(2026, 11, 28)) == 1  # ordinary Saturday
    assert features.day_type(dt.date(2026, 11, 30)) == 0


def _synthetic():
    idx = pd.date_range("2026-01-01", "2026-03-01", freq="15min", tz="UTC", inclusive="left")
    rng = np.random.default_rng(0)
    load = pd.Series(5000 + 800 * np.sin(np.arange(len(idx)) / 96 * 2 * np.pi) + rng.normal(0, 50, len(idx)), index=idx)
    widx = pd.date_range("2026-01-01", "2026-03-01", freq="15min", tz="UTC", inclusive="left")
    weather = pd.DataFrame({"temp": 2.0, "rad": 50.0, "cloud": 60.0}, index=widx)
    return load, weather


def test_no_leakage_after_issue_time():
    """Changing any load value at or after the cutoff must not change the features."""
    load, weather = _synthetic()
    day = dt.date(2026, 2, 15)
    base = features.build([day], load, weather)
    cutoff = features.issue_time(day) - features.DATA_LAG
    tampered = load.copy()
    tampered[tampered.index >= cutoff] *= 3
    after = features.build([day], tampered, weather)
    pd.testing.assert_frame_equal(base, after)


def test_lag_features_point_to_the_right_times():
    load, weather = _synthetic()
    day = dt.date(2026, 2, 15)
    f = features.build([day], load, weather)
    t = f.index[37]
    assert f.loc[t, "lag2"] == pytest.approx(load[t - pd.Timedelta(hours=48)])
    assert f.loc[t, "lag7"] == pytest.approx(load[t - pd.Timedelta(hours=168)])
    assert len(f) == 96 and f["temp"].eq(2.0).all()
