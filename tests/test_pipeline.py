"""Runs the whole pipeline and the app against a real Postgres, with fake web responses
in the same format as SMARD and Open-Meteo."""
import os

import numpy as np
import pandas as pd
import psycopg
import pytest
from streamlit.testing.v1 import AppTest

import db
import pipeline
import sources

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
NOW = pd.Timestamp("2026-12-24 05:30", tz="UTC")
PRICES_KNOWN_UNTIL = pd.Timestamp("2026-12-24 22:00", tz="UTC")


def fake_price(ts):
    return round(90 + 25 * np.sin(ts.hour / 24 * 2 * np.pi) + 10 * np.sin(ts.dayofyear), 2)


def fake_get_json(url, params=None):
    if url.endswith("index_hour.json"):
        weeks = pd.date_range("2026-04-06", "2026-12-24", freq="7D", tz="Europe/Berlin")
        return {"timestamps": [int(w.timestamp() * 1000) for w in weeks]}
    if "smard" in url:
        start = pd.Timestamp(int(url.split("_")[-1][:-5]), unit="ms", tz="UTC")
        hours = pd.date_range(start, periods=168, freq="h")
        return {"meta_data": {"version": 1}, "series": [
            [int(h.timestamp() * 1000), fake_price(h) if h <= PRICES_KNOWN_UNTIL else None] for h in hours]}
    hours = pd.date_range(params["start_date"], params["end_date"] + " 23:00", freq="h")
    hourly = {"time": [f"{h:%Y-%m-%dT%H:%M}" for h in hours]}
    for name in params["hourly"].split(","):
        hourly[name] = [float(10 + h.hour % 7) for h in hours]
    return [{"hourly": hourly} for _ in params["latitude"].split(",")]


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(sources, "get_json", fake_get_json)
    monkeypatch.setattr(pipeline, "HISTORY_START", pd.Timestamp("2026-04-06", tz="UTC"))
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute("DROP TABLE IF EXISTS prices, weather, forecasts")
    with db.connect(URL) as connection:
        yield connection


def rows(conn, sql):
    return conn.execute(sql).fetchall()


def test_daily_runs(conn):
    pipeline.run(conn, NOW)
    first = rows(conn, "SELECT ts, forecast FROM forecasts WHERE kind = 'live' ORDER BY ts")
    assert len(first) == 24
    assert first[0][0] == pd.Timestamp("2026-12-25", tz="Europe/Berlin")
    assert rows(conn, "SELECT count(*) FROM forecasts WHERE kind = 'backtest'")[0][0] > 4000

    # The afternoon run must not replace the forecast made in the morning.
    pipeline.run(conn, NOW + pd.Timedelta(hours=9))
    assert rows(conn, "SELECT ts, forecast FROM forecasts WHERE kind = 'live' ORDER BY ts") == first
    assert rows(conn, "SELECT count(*) FROM forecasts WHERE kind = 'late'")[0][0] == 0


def test_run_after_noon_is_not_live(conn):
    pipeline.run(conn, NOW + pd.Timedelta(hours=9))
    assert rows(conn, "SELECT DISTINCT kind FROM forecasts ORDER BY kind") == [("backtest",), ("late",)]


def test_app_shows_forecast(conn, monkeypatch):
    pipeline.run(conn, NOW)
    monkeypatch.setenv("DATABASE_URL", URL)
    app = AppTest.from_file("../app.py", default_timeout=60).run()
    assert not app.exception
    assert app.subheader[0].value == "Friday, 25 December 2026"
    app.slider[0].set_value(3).run()
    assert not app.exception
    app.radio(key="lang").set_value("de").run()
    assert not app.exception
    assert app.subheader[0].value == "Freitag, 25. Dezember 2026"
    assert app.slider(key="length").value == 3
