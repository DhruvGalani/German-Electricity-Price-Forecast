"""Downloads prices from SMARD.de and weather forecasts from Open-Meteo."""
import pandas as pd
import requests
from requests.adapters import HTTPAdapter, Retry

SMARD_URL = "https://www.smard.de/app/chart_data/4169/DE"  # 4169 = day-ahead price DE/LU
WEATHER_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"

# Points near large wind and solar regions: (latitude, longitude)
NORTH = [(54.3, 8.9), (53.2, 8.0), (53.6, 12.5), (52.4, 13.6), (51.9, 11.6)]
SOUTH = [(51.4, 8.6), (50.2, 9.0), (48.8, 9.5), (49.0, 12.0), (48.2, 11.0)]
# "previous_day2" = predicted 48 hours before the hour itself. That is always
# before the auction (12:00 the day before), so training never sees the future.
VARIABLES = ["wind_speed_100m", "shortwave_radiation", "temperature_2m"]
SUFFIX = "_previous_day2"

session = requests.Session()
session.mount("https://", HTTPAdapter(max_retries=Retry(
    total=5, backoff_factor=2, status_forcelist=[429, 500, 502, 503, 504])))


def get_json(url: str, params: dict | None = None):
    response = session.get(url, params=params, timeout=60)
    response.raise_for_status()
    return response.json()


def fetch_prices(start: pd.Timestamp) -> pd.Series:
    """Hourly day-ahead prices in EUR/MWh from `start` on. SMARD has one file per week."""
    weeks = get_json(f"{SMARD_URL}/index_hour.json")["timestamps"]
    first = (start - pd.Timedelta(days=8)).timestamp() * 1000
    rows = []
    for week in weeks:
        if week >= first:
            rows += get_json(f"{SMARD_URL}/4169_DE_hour_{week}.json")["series"]
    prices = pd.DataFrame(rows, columns=["ts", "price"]).dropna()
    prices.index = pd.to_datetime(prices.pop("ts"), unit="ms", utc=True)
    prices = prices["price"].astype(float).sort_index()
    return prices[~prices.index.duplicated(keep="last") & (prices.index >= start)]


def fetch_weather(start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Average forecast weather for northern and southern Germany, hourly in UTC."""
    points = NORTH + SOUTH
    chunks = []
    while start <= end:
        stop = min(start + pd.Timedelta(days=180), end)
        data = get_json(WEATHER_URL, {
            "latitude": ",".join(str(p[0]) for p in points),
            "longitude": ",".join(str(p[1]) for p in points),
            "hourly": ",".join(v + SUFFIX for v in VARIABLES),
            "start_date": f"{start:%Y-%m-%d}", "end_date": f"{stop:%Y-%m-%d}",
            "timezone": "UTC",
        })
        frames = [pd.DataFrame(d["hourly"]).set_index("time").astype(float) for d in data]
        chunks.append(combine_points(frames))
        start = stop + pd.Timedelta(days=1)
    weather = pd.concat(chunks)
    weather.index = pd.to_datetime(weather.index, utc=True)
    return weather.dropna(how="all")


def combine_points(frames: list[pd.DataFrame]) -> pd.DataFrame:
    def mean(variable, selection):
        return pd.concat([f[variable + SUFFIX] for f in selection], axis=1).mean(axis=1)

    n = len(NORTH)
    return pd.DataFrame({
        "wind_north": mean("wind_speed_100m", frames[:n]),
        "wind_south": mean("wind_speed_100m", frames[n:]),
        "solar": mean("shortwave_radiation", frames),
        "temperature": mean("temperature_2m", frames),
    })
