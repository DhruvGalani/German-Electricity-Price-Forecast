"""Daily job: update the data, forecast tomorrow, report the error so far.

Run: python pipeline.py  (needs the environment variable DATABASE_URL)
The first run downloads the history since 2024 and runs the backtest.
"""
import os

import pandas as pd

import db
import model
import sources

HISTORY_START = pd.Timestamp("2024-01-01", tz="UTC")


def update_data(conn, today: pd.Timestamp):
    """Download new rows. Recent days are loaded again in case they were corrected."""
    last_price, last_weather = conn.execute(
        "SELECT (SELECT max(ts) FROM prices), (SELECT max(ts) FROM weather)").fetchone()
    overlap = pd.Timedelta(days=5)
    start = pd.Timestamp(last_price) - overlap if last_price else HISTORY_START
    prices = sources.fetch_prices(start)
    db.save(conn, "prices", prices.to_frame("price"))
    start = pd.Timestamp(last_weather) - overlap if last_weather else HISTORY_START
    weather = sources.fetch_weather(start, today.tz_localize(None).tz_localize("UTC") + pd.Timedelta(days=2))
    db.save(conn, "weather", weather)
    print(f"Saved {len(prices)} prices and {len(weather)} weather rows")


def run(conn, now: pd.Timestamp):
    db.create_tables(conn)
    now = now.tz_convert(model.TZ)
    today = now.normalize()
    update_data(conn, today)
    prices = db.load(conn, "SELECT ts, price FROM prices")["price"]
    weather = db.load(conn, "SELECT * FROM weather")

    if not conn.execute("SELECT 1 FROM forecasts WHERE kind = 'backtest' LIMIT 1").fetchone():
        known = prices[prices.index < model.delivery_hours(today)[0]]
        db.save(conn, "forecasts", model.backtest(known, weather).assign(kind="backtest"), overwrite=False)
        print("Backtest saved")

    tomorrow = (today.tz_localize(None) + pd.Timedelta(days=1))
    if weather.reindex(model.delivery_hours(tomorrow))["wind_north"].isna().all():
        raise SystemExit("No weather forecast for tomorrow, so no price forecast was made.")
    # Only forecasts made before the auction closes at 12:00 count as live.
    kind = "live" if now.hour < 12 else "late"
    result = model.forecast_day(prices, weather, tomorrow)
    db.save(conn, "forecasts", result.assign(kind=kind), overwrite=False)
    print(f"Forecast for {tomorrow:%Y-%m-%d} ({kind}), average {result['forecast'].mean():.1f} EUR/MWh")

    print(pd.DataFrame(conn.execute("""
        SELECT kind, count(*), round(avg(abs(price - forecast))::numeric, 2),
               round(avg(abs(price - yesterday))::numeric, 2),
               round(avg(abs(price - last_week))::numeric, 2)
        FROM forecasts JOIN prices USING (ts)
        WHERE yesterday IS NOT NULL AND last_week IS NOT NULL GROUP BY kind ORDER BY kind
        """).fetchall(), columns=["kind", "hours", "MAE model", "MAE yesterday", "MAE last week"]
    ).to_string(index=False))


if __name__ == "__main__":
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL is missing. Add it under Settings > Secrets and variables > Actions.")
    with db.connect(url.strip()) as connection:
        run(connection, pd.Timestamp.now(tz="UTC"))
