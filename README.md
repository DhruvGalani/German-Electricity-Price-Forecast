# German Electricity Price Forecast

Forecasts tomorrow's hourly day-ahead electricity prices for Germany every morning, before the auction, and tracks how good each forecast was.

[Deutsche Version](README.de.md)

**Live app: https://german-electricity-price-forecast.streamlit.app/ **

## What it does

- Forecasts each hour of the next day in €/MWh
- Finds the cheapest time to run a washing machine, dishwasher or car charger
- Compares every forecast with the official price and with two simple baselines: the same hour yesterday and the same hour last week

The current live error and the backtest are in the app under **Track record**.

## How it works

```
SMARD.de (prices) ─────────┐
                           ├─> pipeline.py ──> PostgreSQL (Neon) ──> app.py (Streamlit)
Open-Meteo (weather) ──────┘   twice a day, GitHub Actions
```

| File | Purpose |
|---|---|
| `sources.py` | Downloads prices and weather forecasts |
| `model.py` | Features, LightGBM model, backtest |
| `pipeline.py` | Daily job |
| `db.py` | PostgreSQL tables and queries |
| `app.py` | Streamlit app |
| `tests/` | Tests, run on every push against a real PostgreSQL |

## Keeping the test honest

The auction for day D closes at 12:00 on day D-1. The model only uses what is known before that:

- **Prices** of day D-1 and older. Day D-1 is already known, because it was set on day D-2.
- **Weather** as it was *forecast* 48 hours ahead, not as it turned out.
- **Live forecasts** must be saved before 12:00 and are never overwritten. Later ones are marked `late` and not counted.
- **Backtest:** each month is forecast by a model trained only on earlier months.

A test changes all prices of the forecast day and checks that the features stay the same.

## Design choices

- The model minimises the absolute error, because a few extreme prices would otherwise dominate the training.
- It is trained again on every run. Training takes seconds, so no model file has to be stored.
- Wind and solar matter because high renewable output pushes expensive power plants out of the market.

## Limits

- Gas prices, power plant outages and trade with neighbouring countries are not included.
- Rare price spikes are underestimated.
- The exchange price is only part of a household bill. Grid fees, taxes and supplier costs come on top.

## Run it

Needs Python 3.13 and a PostgreSQL database.

```bash
pip install -r requirements-dev.txt
export DATABASE_URL="postgresql://..."
python pipeline.py
streamlit run app.py
```

## Data

- Prices: Bundesnetzagentur | SMARD.de, CC BY 4.0
- Weather: Open-Meteo.com, CC BY 4.0, free for non-commercial use

**Author:** Dhruv Galani, TU Chemnitz
