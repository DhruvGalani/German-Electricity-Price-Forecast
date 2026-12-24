"""Streamlit app: tomorrow's electricity price, the best time to use power, and the track record."""
import os

import altair as alt
import pandas as pd
import streamlit as st

import db
from model import TZ, cheapest_window, mean_absolute_error

# Colors that are readable in light and dark mode
MODEL, ACTUAL, BASELINE = "#0d9488", "#8b5cf6", "#d97706"

st.set_page_config(page_title="German Electricity Price Forecast", page_icon="⚡", layout="wide")


@st.cache_data(ttl=900, show_spinner="Loading prices")
def load_forecasts() -> pd.DataFrame:
    url = os.environ.get("DATABASE_URL") or st.secrets["DATABASE_URL"]
    with db.connect(url.strip()) as conn:
        data = db.load(conn, """
            SELECT f.ts, f.kind, f.forecast, f.yesterday, f.last_week, p.price
            FROM forecasts f LEFT JOIN prices p USING (ts)""")
    data.index = data.index.tz_convert(TZ)
    return data


def lines(data: pd.DataFrame, columns: dict, title: str, x_format: str, height=340):
    """Line chart in German local time. `columns` maps column -> (label, color)."""
    long = data[list(columns)].rename(columns={k: v[0] for k, v in columns.items()})
    long.index = long.index.tz_localize(None)
    long = long.rename_axis("time").reset_index().melt("time", var_name="line").dropna()
    long["clock"] = long["time"].dt.strftime(x_format)
    # utc on both sides keeps German clock time for visitors in any time zone
    long["time"] = long["time"].dt.tz_localize("UTC")
    return alt.Chart(long).mark_line(strokeWidth=2.5, interpolate="monotone").encode(
        x=alt.X("time:T", title=None, scale=alt.Scale(type="utc"), axis=alt.Axis(format=x_format)),
        y=alt.Y("value:Q", title=title),
        color=alt.Color("line:N", title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=[v[0] for v in columns.values()],
                                        range=[v[1] for v in columns.values()])),
        tooltip=[alt.Tooltip("clock:N", title="Time"), alt.Tooltip("line:N", title="Line"),
                 alt.Tooltip("value:Q", format=".1f", title=title)],
    ).properties(height=height)


st.title("German Electricity Price Forecast")
st.write("Every morning, a model forecasts tomorrow's hourly power prices for Germany "
         "before the exchange publishes them. This page shows the forecast and how good it was.")

data = load_forecasts()
if data.empty:
    st.info("No forecast yet. The first daily run has not finished.")
    st.stop()

day = data.index[-1].date()
current = data[data.index.date == day]
published = current["price"].notna().all()
if day < pd.Timestamp.now(tz=TZ).date():
    st.warning(f"The daily update is late. The latest forecast is for {day:%d %B %Y}.")

tab_day, tab_appliance, tab_record = st.tabs(["Hourly prices", "Best time to use power", "Track record"])

with tab_day:
    st.subheader(f"{day:%A, %d %B %Y}")
    shown, name = (current["price"], "official price") if published else (current["forecast"], "forecast")
    a, b, c = st.columns(3)
    a.metric(f"Average {name}", f"{shown.mean():.0f} €/MWh")
    b.metric(f"Cheapest hour, {shown.idxmin():%H:%M}", f"{shown.min():.0f} €/MWh")
    c.metric(f"Most expensive hour, {shown.idxmax():%H:%M}", f"{shown.max():.0f} €/MWh")
    columns = {"forecast": ("Forecast", MODEL)}
    if published:
        columns["price"] = ("Official price", ACTUAL)
    if current["yesterday"].notna().any():
        columns["yesterday"] = ("Day before", BASELINE)
    st.altair_chart(lines(current, columns, "€/MWh", "%H:%M"), width="stretch")
    st.caption("10 €/MWh = 1 cent/kWh. Exchange price without grid fees, taxes and supplier costs."
               + ("" if published else " Official prices usually come out in the early afternoon."))

with tab_appliance:
    st.write("With a dynamic tariff, it pays to run the washing machine, dishwasher or car charger "
             "in cheap hours.")
    a, b, c = st.columns(3)
    length = a.slider("Running time (hours)", 1, 6, 2)
    energy = b.number_input("Energy used (kWh)", 0.1, 100.0, 1.0, 0.5)
    first, last = c.slider("Allowed time of day", 0, 24, (6, 22), format="%d:00")
    source = current["price"] if published else current["forecast"]
    allowed = source[(source.index.hour >= first) & (source.index.hour < last)]
    if len(allowed) < length:
        st.warning("The allowed time is shorter than the running time.")
    else:
        start, best = cheapest_window(allowed, length)
        worst = -cheapest_window(-allowed, length)[1]
        end = start + pd.Timedelta(hours=length)
        a, b, c = st.columns(3)
        a.metric(f"Best time on {day:%d %B}", f"{start:%H:%M} to {end:%H:%M}")
        b.metric("Price in that time", f"{best / 10:.1f} ct/kWh")
        c.metric("Saved vs. the worst time", f"{(worst - best) / 1000 * energy:.2f} €")
        st.caption(("Based on official prices." if published else "Based on the forecast.")
                   + " Exchange price only. Without a dynamic tariff, your price is the same all day.")

with tab_record:
    done = data.dropna(subset=["price", "yesterday", "last_week"])
    live, test = done[done["kind"] == "live"], done[done["kind"] == "backtest"]

    def summary(rows):
        error = {c: mean_absolute_error(rows["price"], rows[c]) for c in ("forecast", "yesterday", "last_week")}
        a, b, c = st.columns(3)
        a.metric("Model error", f"{error['forecast']:.1f} €/MWh",
                 f"{(error['forecast'] / error['yesterday'] - 1):+.0%} vs. yesterday's price",
                 delta_color="inverse")
        b.metric("Error of 'same as yesterday'", f"{error['yesterday']:.1f} €/MWh")
        c.metric("Error of 'same as last week'", f"{error['last_week']:.1f} €/MWh")

    def daily_error(rows):
        errors = pd.DataFrame({c: (rows["price"] - rows[c]).abs() for c in ("forecast", "yesterday")})
        errors = errors.groupby(errors.index.tz_localize(None).normalize()).mean()
        errors.index = errors.index.tz_localize(TZ)
        return errors

    st.write("Error = average distance between forecast and official price. Lower is better.")
    st.subheader("Live forecasts")
    days = live.index.normalize().nunique()
    if days == 0:
        st.info("The first live result appears once a forecast made before 12:00 can be compared "
                "with the official price.")
    else:
        st.caption(f"{days} day(s). Saved before the auction closed at 12:00 and never changed afterwards.")
        summary(live)
        if days > 1:
            st.altair_chart(lines(daily_error(live), {"forecast": ("Model", MODEL),
                            "yesterday": ("Same as yesterday", BASELINE)}, "Error in €/MWh", "%d %b"),
                            width="stretch")
    if len(test):
        st.subheader("Backtest")
        st.caption(f"{test.index[0]:%d %B %Y} to {test.index[-1]:%d %B %Y}. "
                   "Each month was forecast by a model trained only on earlier data.")
        summary(test)
        st.altair_chart(lines(daily_error(test).rolling(7, min_periods=1).mean(),
                        {"forecast": ("Model", MODEL), "yesterday": ("Same as yesterday", BASELINE)},
                        "7-day average error in €/MWh", "%d %b"), width="stretch")

st.divider()
st.caption("Built by Dhruv Galani · Prices: [Bundesnetzagentur | SMARD.de](https://www.smard.de) (CC BY 4.0) · "
           "Weather: [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0)")
