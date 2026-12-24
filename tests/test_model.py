import numpy as np
import pandas as pd
import pytest

import model


@pytest.fixture(scope="module")
def data():
    hours = pd.date_range("2025-09-01", "2026-03-31 21:00", freq="h", tz="UTC")
    rng = np.random.default_rng(0)
    weather = pd.DataFrame({c: rng.uniform(0, 10, len(hours)) for c in model.WEATHER}, index=hours)
    daily = 10 * np.sin(hours.hour / 24 * 2 * np.pi)
    prices = pd.Series(100 + daily - 6 * weather["wind_north"] + rng.normal(0, 2, len(hours)), index=hours)
    return prices, weather


def test_clock_changes():
    assert len(model.delivery_hours("2026-03-29")) == 23
    assert len(model.delivery_hours("2026-10-25")) == 25
    assert len(model.delivery_hours("2026-12-24")) == 24


@pytest.mark.parametrize("day", ["2025-10-26", "2026-01-15", "2026-03-29"])
def test_features_do_not_use_prices_of_the_forecast_day(data, day):
    prices, weather = data
    hours = model.delivery_hours(day)
    changed = prices.copy()
    changed[changed.index >= hours[0]] = 9999
    pd.testing.assert_frame_equal(model.build_features(prices, weather, hours),
                                  model.build_features(changed, weather, hours))


def test_price_lag_is_same_local_hour(data):
    prices, weather = data
    hours = model.delivery_hours("2026-01-15")
    x = model.build_features(prices, weather, hours)
    assert x["price_1d_ago"].iloc[7] == pytest.approx(prices[hours[7] - pd.Timedelta(days=1)])
    assert x["price_7d_ago"].iloc[7] == pytest.approx(prices[hours[7] - pd.Timedelta(days=7)])


def test_model_beats_baseline_when_wind_matters(data):
    prices, weather = data
    result = model.backtest(prices, weather, months=1)
    actual = prices.reindex(result.index)
    assert model.mean_absolute_error(actual, result["forecast"]) < \
        0.6 * model.mean_absolute_error(actual, result["yesterday"])


def test_cheapest_window():
    prices = pd.Series([5, 1, 9, 2, 2, 8.0], index=pd.date_range("2026-01-01", periods=6, freq="h"))
    start, mean = model.cheapest_window(prices, 2)
    assert (start.hour, mean) == (3, 2.0)
