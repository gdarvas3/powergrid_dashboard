import pandas as pd
import pytest

from pgd import backtest, store


def _rows(values, source="x"):
    return pd.DataFrame(
        {
            "ts_utc": pd.date_range("2026-12-31T23:30Z", periods=len(values), freq="15min"),
            "zone": "HU",
            "series": "actual",
            "value": values,
            "unit": "MW",
            "source": source,
            "fetched_at": pd.Timestamp("2026-12-01T00:00Z"),
        }
    )


def test_upsert_last_and_first(tmp_store):
    store.upsert("load", _rows([1.0, 2.0, 3.0, 4.0]))
    store.upsert("load", _rows([10.0, 20.0]))
    got = store.read("load")["value"].tolist()
    assert got == [10.0, 20.0, 3.0, 4.0]  # spans a year boundary: two files
    assert len(list((tmp_store / "load" / "HU").glob("*.parquet"))) == 2

    store.upsert("tso_snapshots", _rows([1.0, 2.0]), keep="first")
    store.upsert("tso_snapshots", _rows([9.0, 9.0, 9.0]), keep="first")
    assert store.read("tso_snapshots")["value"].tolist() == [1.0, 2.0, 9.0]


def test_read_filters(tmp_store):
    store.upsert("load", _rows([1.0, 2.0, 3.0, 4.0]))
    df = store.read("load", start=pd.Timestamp("2027-01-01T00:00Z"))
    assert df["value"].tolist() == [3.0, 4.0]
    assert store.read("prices").empty


def test_metrics():
    a = pd.Series([100.0, 200.0])
    m = backtest.metrics(a, pd.Series([110.0, 180.0]))
    assert m["mae"] == pytest.approx(15.0)
    assert m["mape"] == pytest.approx(10.0)
    assert m["bias"] == pytest.approx(-5.0)
    assert m["rmse"] == pytest.approx((250.0) ** 0.5)
