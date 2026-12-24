"""Features, model and backtest for the hourly day-ahead price."""
import holidays
import numpy as np
import pandas as pd

TZ = "Europe/Berlin"
WEATHER = ["wind_north", "wind_south", "solar", "temperature"]
HOLIDAYS = holidays.Germany()


def delivery_hours(day) -> pd.DatetimeIndex:
    """All hours of one German calendar day in UTC (23 or 25 when the clocks change)."""
    day = pd.Timestamp(day).tz_localize(None).normalize()
    return pd.date_range(day.tz_localize(TZ), (day + pd.Timedelta(days=1)).tz_localize(TZ),
                         freq="h", inclusive="left").tz_convert("UTC")


def build_features(prices: pd.Series, weather: pd.DataFrame, hours: pd.DatetimeIndex) -> pd.DataFrame:
    """One row per delivery hour, using only what is known before the auction.

    The auction for day D closes at 12:00 on D-1. The prices of D-1 are already
    known then, because they were set on D-2. So price features use D-1 and older.
    """
    local = hours.tz_convert(TZ)
    day, hour = local.tz_localize(None).normalize(), local.hour

    price_local = prices.index.tz_convert(TZ)
    table = prices.groupby([price_local.tz_localize(None).normalize(), price_local.hour]).mean().unstack()
    table = table.reindex(index=pd.date_range(day.min() - pd.Timedelta(days=8), day.max()),
                          columns=range(24))

    def same_hour(days_ago):
        return table.shift(days_ago).stack(future_stack=True).reindex(
            pd.MultiIndex.from_arrays([day, hour])).to_numpy()

    def daily(series):
        return series.reindex(day).to_numpy()

    yesterday = table.shift(1)
    x = pd.DataFrame(index=hours)
    x["hour"], x["weekday"], x["day_of_year"] = hour, local.dayofweek, local.dayofyear
    x["holiday"] = [int(d in HOLIDAYS) for d in day.date]
    for days_ago in (1, 2, 7):
        x[f"price_{days_ago}d_ago"] = same_hour(days_ago)
    x["yesterday_mean"] = daily(yesterday.mean(axis=1))
    x["yesterday_min"] = daily(yesterday.min(axis=1))
    x["yesterday_max"] = daily(yesterday.max(axis=1))
    x["yesterday_last"] = daily(yesterday[23])
    x["week_mean"] = daily(table.mean(axis=1).rolling(7, min_periods=3).mean().shift(1))

    now = weather.reindex(hours)
    before = weather.reindex(hours - pd.Timedelta(days=1))
    for column in WEATHER:
        x[column] = now[column].to_numpy()
        x[f"{column}_day_mean"] = now[column].groupby(day).transform("mean").to_numpy()
        x[f"{column}_change"] = now[column].to_numpy() - before[column].to_numpy()
    return x


def fit(x: pd.DataFrame, y: pd.Series):
    from lightgbm import LGBMRegressor  # imported here because the web app does not need it

    ok = y.notna() & x["week_mean"].notna()
    model = LGBMRegressor(objective="l1", n_estimators=600, learning_rate=0.03, num_leaves=31,
                          min_child_samples=40, subsample=0.8, subsample_freq=1,
                          colsample_bytree=0.7, random_state=42, verbose=-1)
    return model.fit(x[ok], y[ok])


def predict(model, x: pd.DataFrame) -> pd.DataFrame:
    """Model forecast next to the two simple baselines."""
    return pd.DataFrame({
        "forecast": model.predict(x).round(2),
        "yesterday": x["price_1d_ago"].round(2),
        "last_week": x["price_7d_ago"].round(2),
    }, index=x.index)


def forecast_day(prices: pd.Series, weather: pd.DataFrame, day) -> pd.DataFrame:
    """Train on everything before `day` and forecast each hour of `day`."""
    target = delivery_hours(day)
    history = prices[prices.index < target[0]]
    model = fit(build_features(history, weather, history.index), history)
    return predict(model, build_features(history, weather, target))


def backtest(prices: pd.Series, weather: pd.DataFrame, months: int = 6) -> pd.DataFrame:
    """Forecast the current month and the `months` before it, month by month.

    Each month is predicted by a model that only saw earlier data.
    """
    x = build_features(prices, weather, prices.index)
    month = prices.index.tz_convert(TZ).tz_localize(None).to_period("M")
    results = []
    for period in sorted(month.unique())[-(months + 1):]:
        model = fit(x[month < period], prices[month < period])
        results.append(predict(model, x[month == period]))
    return pd.concat(results)


def cheapest_window(prices: pd.Series, length: int) -> tuple[pd.Timestamp, float]:
    """Start and average price of the cheapest run of `length` hours in a row."""
    means = prices.rolling(length).mean().dropna()
    end = means.idxmin()
    return end - pd.Timedelta(hours=length - 1), float(means.min())


def mean_absolute_error(actual, forecast) -> float:
    return float(np.nanmean(np.abs(np.asarray(actual) - np.asarray(forecast))))
